#!/usr/bin/env python3
"""
profile_process.py - профиль разработчика из накопленных sprint{N}.json + daily_digest/*.json.

Сканирует output/sprint-review/sprint*.json (Jira-метрики по спринтам) и
output/daily_digest/report*.json (git-активность по дням), фильтрует по одному
разработчику, считает метрики групп A-E и готовые флаги. Группа F (ревью-вклад)
собирается отдельным GitLab-субагентом - этот скрипт только печатает окно и
параметры для его промпта.

Вход:
  --user NAME       jira_username / gitlab_username / часть display_name
  --last N          только последние N спринтов (default - все)
  --sprints-dir     default output/sprint-review
  --digest-dir      default output/daily_digest
  --mapping         default config/project.json
  --out PATH        default /tmp/profile_<jira_username>.json

Headline-счётчики (taken/done/rework/avg_estimate) берутся из aggregates.by_assignee
(single source of truth - review_process.py); детализация - из per-issue данных,
поэтому возможны расхождения на 1-2 задачи на фильтрах outflow.
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys
from datetime import date, datetime, time as dtime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from jira_time import TZ, WORK_END_HOUR, WORK_START_HOUR, parse_dt, previous_workday  # noqa: E402
from review_render import ESTIMATE_TOL_PCT  # noqa: E402
from trends_process import trend_arrow  # noqa: E402

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STATUS_RANK = config.jira()["status_rank"]
ACTIVE_STATUSES = config.statuses("active")
CR_STATUSES = config.statuses("code_review")
QA_STATUSES = config.statuses("test") | config.statuses("ready_to_test")
PIPELINE_STATUSES = config.jira()["statuses"]["pipeline"]
GOAL_CATEGORY = config.jira()["categories"]["goal_kr"]

# Пороги флагов (личные, не дублируют командные из review_render)
RATIO_UNDERESTIMATE = 1.2     # медиана факт/оценка выше - систематически занижает
RATIO_OVERESTIMATE = 0.8      # ниже - перестраховывается
AFTER_HOURS_PCT_HIGH = 30     # % дней с поздними коммитами
KTLO_PERSONAL_HIGH_PCT = 50   # % часов вне Цели (KR) у одного человека
NO_ESTIMATE_HIGH_PCT = 30
REWORK_VS_TEAM_FACTOR = 1.5
CYCLE_VS_TEAM_FACTOR = 1.5


def median_or_none(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def plural(n, one, few, many):
    """1 задача / 2 задачи / 5 задач."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


def resolve_user(query, mapping):
    q = query.lower().strip()
    for dev in mapping.get("team") or []:
        candidates = [dev.get("jira_username", ""), dev.get("gitlab_username", "")]
        candidates += (dev.get("display_name") or "").split()
        if any(q == c.lower() for c in candidates):
            return dev
    # частичное совпадение по display_name
    for dev in mapping.get("team") or []:
        if q in (dev.get("display_name") or "").lower():
            return dev
    return None


def sprint_window(sprint):
    sd, ed = sprint.get("start_date"), sprint.get("end_date")
    start = datetime.combine(date.fromisoformat(sd), dtime(WORK_START_HOUR, 0), tzinfo=TZ) if sd else None
    end = datetime.combine(date.fromisoformat(ed), dtime(WORK_END_HOUR, 0), tzinfo=TZ) if ed else None
    return start, end


def classify_returns(transitions):
    """Переход на более ранний статус = возврат. Источник - откуда вернули."""
    qa = review = other = 0
    for t in transitions or []:
        rf = STATUS_RANK.get(t.get("from"))
        rt = STATUS_RANK.get(t.get("to"))
        if rf is None or rt is None or rt >= rf:
            continue
        if t.get("from") in QA_STATUSES:
            qa += 1
        elif t.get("from") in CR_STATUSES:
            review += 1
        else:
            other += 1
    return qa, review, other


def wip_stats(user_issues, start, end):
    """Макс и средняя одновременность задач в активных статусах (DEV/Code Review).
    Аппроксимация по transitions, клип к окну спринта."""
    if not start or not end:
        return None, None
    periods = []
    for i in user_issues:
        trs = sorted(i.get("transitions") or [], key=lambda t: t.get("at") or "")
        cur = trs[0].get("from") if trs else i.get("status")
        cursor = start
        for t in trs:
            at = parse_dt(t.get("at"))
            if at is None:
                continue
            if cur in ACTIVE_STATUSES and at > cursor:
                periods.append((max(cursor, start), min(at, end)))
            cur, cursor = t.get("to"), at
        if cur in ACTIVE_STATUSES and end > cursor:
            periods.append((max(cursor, start), end))
    periods = [(s, e) for s, e in periods if e > s]
    if not periods:
        return 0, 0.0
    events = []
    for s, e in periods:
        events += [(s, 1), (e, -1)]
    events.sort(key=lambda x: (x[0], -x[1]))
    cur = mx = 0
    prev = None
    weighted = active_total = 0.0
    for ts, d in events:
        if prev is not None and ts > prev and cur > 0:
            span = (ts - prev).total_seconds()
            weighted += cur * span
            active_total += span
        cur += d
        mx = max(mx, cur)
        prev = ts
    avg = round(weighted / active_total, 1) if active_total else 0.0
    return mx, avg


def estimation_stats(done_issues):
    ratios, buckets = [], {"small": [], "medium": [], "large": []}
    for i in done_issues:
        est, tid = i.get("estimate_sec") or 0, i.get("time_in_dev_sec") or 0
        if est <= 0 or tid <= 0:
            continue
        r = tid / est
        ratios.append(r)
        key = "small" if est <= 8 * 3600 else ("medium" if est <= 16 * 3600 else "large")
        buckets[key].append(r)
    miss = [r for r in ratios if abs(r - 1) * 100 > ESTIMATE_TOL_PCT]
    return {
        "n": len(ratios),
        "ratio_median": round(median_or_none(ratios), 2) if ratios else None,
        "miss_pct": round(len(miss) / len(ratios) * 100) if ratios else None,
        "buckets": {k: {"n": len(v), "ratio_median": round(median_or_none(v), 2) if v else None}
                    for k, v in buckets.items()},
    }


def git_for_sprint(digests, names, jira_user, sd, ed):
    days = [d for d in digests if sd and ed and sd <= d["date"] <= ed]
    if not days:
        return None
    res = {"digest_days": len(days), "days_with_commits": 0, "after_hours_days": 0,
           "commits_total": 0, "mr_events_total": 0, "off_sprint_tickets": set()}
    for d in days:
        ga = d.get("git_activity") or {}
        ba = (ga.get("by_author") or {}).get(jira_user) or {}
        c = ba.get("commits_count") or 0
        res["commits_total"] += c
        res["mr_events_total"] += ba.get("mr_events_count") or 0
        if c > 0:
            res["days_with_commits"] += 1
        day_keys = {i.get("key") for i in d.get("issues") or []}
        for t in ba.get("tickets") or []:
            if t not in day_keys:
                res["off_sprint_tickets"].add(t)
        if any((a.get("author") or "") in names for a in ga.get("after_hours") or []):
            res["after_hours_days"] += 1
    n = res["digest_days"]
    res["coverage_pct"] = round(res["days_with_commits"] / n * 100) if n else None
    res["after_hours_pct"] = round(res["after_hours_days"] / n * 100) if n else None
    res["off_sprint_tickets"] = sorted(res["off_sprint_tickets"])
    return res


def build_flags(sprints):
    """Флаги по правилу '2+ из последних 3 спринтов' (кроме информационных)."""
    flags = []
    last3 = sprints[-3:]

    def count_if(fn):
        return sum(1 for s in last3 if fn(s))

    n = count_if(lambda s: (s["quality"].get("rework_rate_pct") or 0) >
                 (s["quality"].get("team_rework_rate_pct") or 0) * REWORK_VS_TEAM_FACTOR
                 and (s["quality"].get("team_rework_rate_pct") or 0) > 0)
    if n >= 2:
        flags.append({"level": "yellow", "text":
                      f"Rework rate выше командного в {REWORK_VS_TEAM_FACTOR}x+ в {n} из последних {len(last3)} спринтов - "
                      "посмотреть секцию возвратов: QA или ревью"})

    n = count_if(lambda s: (s["estimation"].get("ratio_median") or 0) > RATIO_UNDERESTIMATE)
    if n >= 2:
        flags.append({"level": "yellow", "text":
                      f"Медиана факт/оценка > {RATIO_UNDERESTIMATE} в {n} из {len(last3)} спринтов - системно занижает оценки"})
    n = count_if(lambda s: s["estimation"].get("ratio_median") is not None
                 and s["estimation"]["ratio_median"] < RATIO_OVERESTIMATE)
    if n >= 2:
        flags.append({"level": "info", "text":
                      f"Медиана факт/оценка < {RATIO_OVERESTIMATE} в {n} из {len(last3)} спринтов - оценки с запасом"})

    git_sprints = [s for s in last3 if s.get("git")]
    n = sum(1 for s in git_sprints if (s["git"].get("after_hours_pct") or 0) > AFTER_HOURS_PCT_HIGH)
    if n >= 2:
        flags.append({"level": "red", "text":
                      f"Коммиты вне рабочих часов более чем в {AFTER_HOURS_PCT_HIGH}% дней в {n} спринтах подряд - "
                      "сигнал переработки, поднять на 1:1"})

    n = count_if(lambda s: (s["delivery"].get("ktlo_pct_hours") or 0) > KTLO_PERSONAL_HIGH_PCT)
    if n >= 2:
        flags.append({"level": "yellow", "text":
                      f"Более {KTLO_PERSONAL_HIGH_PCT}% часов вне Цели (KR) в {n} из {len(last3)} спринтов - "
                      "мало целевой работы, тема для разговора про рост"})

    n = count_if(lambda s: (s["quality"].get("cycle_median_sec") or 0) >
                 (s["quality"].get("team_cycle_median_sec") or 0) * CYCLE_VS_TEAM_FACTOR
                 and (s["quality"].get("team_cycle_median_sec") or 0) > 0)
    if n >= 2:
        flags.append({"level": "yellow", "text":
                      f"Cycle time выше командной медианы в {CYCLE_VS_TEAM_FACTOR}x+ в {n} из {len(last3)} спринтов - "
                      "проверить разбивку по статусам (секция Flow)"})

    n = count_if(lambda s: (s["estimation"].get("no_estimate_pct") or 0) > NO_ESTIMATE_HIGH_PCT)
    if n >= 2:
        flags.append({"level": "yellow", "text":
                      f"Более {NO_ESTIMATE_HIGH_PCT}% взятых задач без оценки в {n} из {len(last3)} спринтов"})

    n = sum(1 for s in git_sprints if len(s["git"].get("off_sprint_tickets") or []) >= 2)
    if n >= 2:
        flags.append({"level": "yellow", "text":
                      f"2+ тикета вне скоупа спринта в git-активности {n} спринта подряд - системная работа мимо плана"})

    if len(last3) >= 2 and all((s["delivery"].get("goal_taken") or 0) > 0 and
                               s["delivery"]["goal_done"] == s["delivery"]["goal_taken"] for s in last3):
        flags.append({"level": "good", "text":
                      f"Все взятые goal-задачи довезены до конца {len(last3)} спринта подряд"})

    last = sprints[-1]
    idle = last["flow"].get("idle_count") or 0
    if idle >= 2:
        flags.append({"level": "info", "text":
                      f"{idle} {plural(idle, 'задача взята', 'задачи взяты', 'задач взято')} "
                      "без движения в последнем спринте"})
    return flags


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", required=True)
    ap.add_argument("--last", type=int, default=None)
    ap.add_argument("--sprints-dir", default=os.path.join(PROJECT_ROOT, "output", "sprint-review"))
    ap.add_argument("--digest-dir", default=os.path.join(PROJECT_ROOT, "output", "daily_digest"))
    ap.add_argument("--mapping", default=config.DEFAULT_PATH)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    with open(args.mapping) as f:
        mapping = json.load(f)
    dev = resolve_user(args.user, mapping)
    jira_user = dev["jira_username"] if dev else args.user
    names = {jira_user}
    if dev:
        names.add(dev.get("gitlab_username") or "")
    if not dev:
        print(f"WARNING: '{args.user}' не найден в {os.path.basename(args.mapping)} - "
              "git/ревью-метрики будут недоступны, считаю только Jira.", file=sys.stderr)

    paths = glob.glob(os.path.join(args.sprints_dir, "sprint*.json"))
    paths = sorted(paths, key=lambda p: int(re.search(r"sprint(\d+)", os.path.basename(p)).group(1)))
    if args.last:
        paths = paths[-args.last:]
    if not paths:
        print(f"ERROR: нет sprint*.json в {args.sprints_dir}. Запусти /sprint-review N.", file=sys.stderr)
        sys.exit(1)

    digests = []
    for p in sorted(glob.glob(os.path.join(args.digest_dir, "report*.json"))):
        try:
            with open(p) as f:
                d = json.load(f)
            if d.get("date"):
                digests.append({"date": d["date"], "git_activity": d.get("git_activity"),
                                "issues": d.get("issues")})
        except (json.JSONDecodeError, OSError):
            continue

    sprints_out = []
    for path in paths:
        with open(path) as f:
            data = json.load(f)
        sp = data.get("sprint") or {}
        agg = data.get("aggregates") or {}
        issues = data.get("issues") or []
        start, end = sprint_window(sp)

        mine = [i for i in issues if i.get("assignee") == jira_user and not i.get("is_pre_done")]
        done = [i for i in mine if i.get("is_done")]
        by_a = next((a for a in agg.get("by_assignee") or [] if a.get("name") == jira_user), {})

        # A. Поставка
        cat_hours = {}
        for i in mine:
            cat = i.get("category") or "не задано"
            cat_hours[cat] = cat_hours.get(cat, 0) + (i.get("estimate_sec") or 0)
        total_h = sum(cat_hours.values())
        goal_h = cat_hours.get(GOAL_CATEGORY, 0)
        delivery = {
            "taken": by_a.get("taken", len(mine)),
            "done": by_a.get("done", len(done)),
            "in_progress": by_a.get("in_progress"),
            "avg_estimate_sec": by_a.get("avg_estimate_sec"),
            "done_hours_sec": sum(i.get("estimate_sec") or 0 for i in done),
            "team_done_count": agg.get("done_count"),
            "done_share_pct": round(by_a.get("done", len(done)) / agg["done_count"] * 100)
                              if agg.get("done_count") else None,
            "goal_taken": sum(1 for i in mine if i.get("is_goal")),
            "goal_done": sum(1 for i in done if i.get("is_goal")),
            "inflow_done": sum(1 for i in done if i.get("is_inflow")),
            "category_hours_sec": cat_hours,
            "goal_kr_pct_hours": round(goal_h / total_h * 100) if total_h else None,
            "ktlo_pct_hours": round((total_h - goal_h) / total_h * 100) if total_h else None,
        }

        # B. Качество
        qa_r = rev_r = oth_r = 0
        for i in mine:
            a, b, c = classify_returns(i.get("transitions"))
            qa_r, rev_r, oth_r = qa_r + a, rev_r + b, oth_r + c
        rework = by_a.get("rework", sum(1 for i in mine if (i.get("returns") or 0) > 0))
        d_cnt = by_a.get("done", len(done))
        team_done, team_rw = agg.get("done_count") or 0, agg.get("rework_count") or 0
        quality = {
            "rework_count": rework,
            "rework_rate_pct": round(rework / d_cnt * 100) if d_cnt else None,
            "team_rework_rate_pct": round(team_rw / team_done * 100) if team_done else None,
            "qa_returns": qa_r, "review_returns": rev_r, "other_returns": oth_r,
            "goal_rework_count": sum(1 for i in mine if i.get("is_goal") and (i.get("returns") or 0) > 0),
            "cycle_median_sec": median_or_none([i.get("cycle_time_sec") for i in done
                                                if i.get("cycle_time_sec")]),
            "team_cycle_median_sec": (agg.get("cycle_time") or {}).get("median"),
        }

        # C. Оценки
        estimation = estimation_stats(done)
        estimation["no_estimate_pct"] = round(
            sum(1 for i in mine if not i.get("estimate_sec")) / len(mine) * 100) if mine else None
        team_ratios = [(i.get("time_in_dev_sec") or 0) / i["estimate_sec"] for i in issues
                       if i.get("is_done") and (i.get("estimate_sec") or 0) > 0
                       and (i.get("time_in_dev_sec") or 0) > 0]
        tm = median_or_none(team_ratios)
        estimation["team_ratio_median"] = round(tm, 2) if tm else None

        # D. Flow
        status_meds = {}
        for st in PIPELINE_STATUSES:
            vals = [(i.get("time_in_status_sec") or {}).get(st) for i in done]
            m = median_or_none([v for v in vals if v])
            status_meds[st] = round(m) if m else None
        wip_max, wip_avg = wip_stats(mine, start, end)
        last2 = set()
        if sp.get("end_date"):
            ed = date.fromisoformat(sp["end_date"])
            last2 = {ed, previous_workday(ed)}
        done_dated = [i for i in done if parse_dt(i.get("first_done_at"))]
        rush = sum(1 for i in done_dated
                   if parse_dt(i["first_done_at"]).astimezone(TZ).date() in last2)
        flow = {
            "status_median_sec": status_meds,
            "wip_max": wip_max, "wip_avg": wip_avg,
            "blocked_count": sum(1 for i in mine if (i.get("blocked_work_sec") or 0) > 0),
            "blocked_sec_total": sum(i.get("blocked_work_sec") or 0 for i in mine),
            "idle_count": sum(1 for i in mine if i.get("is_idle")),
            "rush_pct": round(rush / len(done_dated) * 100) if done_dated else None,
        }

        # E. Git из дайджестов
        git = git_for_sprint(digests, names, jira_user, sp.get("start_date"), sp.get("end_date"))

        sprints_out.append({
            "number": sp.get("number"), "name": sp.get("name"),
            "start_date": sp.get("start_date"), "end_date": sp.get("end_date"),
            "total_work_days": sp.get("total_work_days"),
            "delivery": delivery, "quality": quality, "estimation": estimation,
            "flow": flow, "git": git,
        })

    if all(s["delivery"]["taken"] == 0 for s in sprints_out):
        print(f"ERROR: у '{jira_user}' нет задач ни в одном из загруженных спринтов.", file=sys.stderr)
        sys.exit(1)

    trend_keys = {
        "taken": lambda s: s["delivery"].get("taken"),
        "done": lambda s: s["delivery"].get("done"),
        "rework_rate_pct": lambda s: s["quality"].get("rework_rate_pct"),
        "ratio_median": lambda s: s["estimation"].get("ratio_median"),
        "ktlo_pct_hours": lambda s: s["delivery"].get("ktlo_pct_hours"),
        "cycle_median_sec": lambda s: s["quality"].get("cycle_median_sec"),
        "after_hours_pct": lambda s: (s.get("git") or {}).get("after_hours_pct"),
        "coverage_pct": lambda s: (s.get("git") or {}).get("coverage_pct"),
    }
    arrows = {k: trend_arrow([fn(s) for s in sprints_out]) for k, fn in trend_keys.items()}
    flags = build_flags(sprints_out)

    review_from = sprints_out[-3:][0].get("start_date")
    review_window = {
        "start_utc": f"{review_from}T07:00:00Z" if review_from else None,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    out_path = args.out or f"/tmp/profile_{jira_user}.json"
    result = {
        "user": {
            "jira_username": jira_user,
            "gitlab_username": (dev or {}).get("gitlab_username"),
            "gitlab_user_id": (dev or {}).get("gitlab_user_id"),
            "display_name": (dev or {}).get("display_name", jira_user),
            "stack": (dev or {}).get("stack"),
            "primary_projects": (dev or {}).get("primary_projects") or [],
            "in_mapping": dev is not None,
        },
        "sprints": sprints_out,
        "trends_arrows": arrows,
        "flags": flags,
        "review_window": review_window,
        "team_gitlab_usernames": [d["gitlab_username"] for d in mapping.get("team") or []
                                  if d.get("gitlab_username")],
    }
    with open(out_path, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)

    u = result["user"]
    nums = [s["number"] for s in sprints_out]
    print(f"User: {jira_user} ({u['display_name']}, {u['stack']}) "
          f"gitlab={u['gitlab_username']} id={u['gitlab_user_id']} "
          f"projects={json.dumps(u['primary_projects'])}")
    print(f"Sprints: {nums[0]}-{nums[-1]} ({len(nums)} loaded)")
    print(f"Digest days matched: {sum((s.get('git') or {}).get('digest_days', 0) for s in sprints_out)}")
    print(f"Review window UTC: {review_window['start_utc']} -> {review_window['end_utc']}")
    print(f"Team gitlab usernames: {json.dumps(result['team_gitlab_usernames'])}")
    print(f"Flags: {len(flags)}")
    if len(nums) < 3:
        print(f"WARNING: только {len(nums)} спринт(а) в базе - тренды ненадёжны. "
              "Рекомендуется бэкфилл: /sprint-review N для старых спринтов.", file=sys.stderr)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
