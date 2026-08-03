#!/usr/bin/env python3
"""
trends_process.py - агрегация sprint{N}.json в /tmp/trends_data.json.

Сканирует output/sprint-review/sprint*.json, читает aggregates, строит тренды,
агрегат по исполнителям, capacity recommendation, готовые insights.
НИКАКОГО markdown-парсинга - только структурированный JSON.

Вход:
  --dir PATH     по умолчанию output/sprint-review
  --out PATH     по умолчанию /tmp/trends_data.json

Если ни одного sprint*.json нет - выход с инструкцией запустить /sprint-review.
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from review_render import INFLOW_HIGH_PCT, KTLO_HIGH_PCT, fmt_hours  # noqa: E402

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Этапы пайплайна, по которым считаем медианное время ожидания
PIPELINE_STATUSES = config.jira()["statuses"]["pipeline"]


def status_wait_medians(issues):
    """Медиана времени в каждом пайплайн-статусе по незакэнселенным задачам.

    Pre-done (закрытые до старта спринта) исключаются - их время в статусах
    относится к прошлым спринтам.
    """
    waits = defaultdict(list)
    for i in issues:
        if i.get("is_cancelled") or i.get("is_pre_done"):
            continue
        for st, sec in (i.get("time_in_status_sec") or {}).items():
            if st in PIPELINE_STATUSES and sec and sec > 0:
                waits[st].append(sec)
    return {st: int(statistics.median(v)) for st, v in waits.items()}


def estimation_accuracy(issues):
    """Факт/оценка по закрытым задачам с оценкой и временем в DEV.

    Возвращает (team_ratio, {assignee: {"ratio": x, "n": k}}).
    Ratio = sum(time_in_dev) / sum(estimate) - суммы устойчивее средних по задачам.
    Ожидает задачи, уже атрибутированные одному спринту (без дублей
    переходящих задач между снапшотами).
    """
    per = defaultdict(lambda: {"est": 0, "dev": 0, "n": 0})
    for i in issues:
        if not i.get("is_done"):
            continue
        est = i.get("estimate_sec") or 0
        dev = i.get("time_in_dev_sec") or 0
        if est <= 0 or dev <= 0:
            continue
        name = i.get("assignee") or "—"
        per[name]["est"] += est
        per[name]["dev"] += dev
        per[name]["n"] += 1
    team_est = sum(v["est"] for v in per.values())
    team_dev = sum(v["dev"] for v in per.values())
    team_ratio = round(team_dev / team_est, 2) if team_est else None
    by_assignee = {
        name: {"ratio": round(v["dev"] / v["est"], 2), "n": v["n"]}
        for name, v in per.items()
    }
    return team_ratio, by_assignee


def trend_arrow(values, threshold_pct=10):
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return "→"
    delta = vals[-1] - vals[-2]
    avg = statistics.mean(vals) if vals else 0
    threshold = abs(avg) * threshold_pct / 100 if avg else 0.3
    if delta > threshold:
        return "↑"
    if delta < -threshold:
        return "↓"
    return "→"


def goal_trajectories(digest_dir):
    """Траектория цели по дайджестам: для каждого спринта - в какие дни цель
    была в behind и когда вышла. Дайджест-перегенерации того же дня
    перезаписываются более поздними файлами (сортировка по дате в имени).
    """
    by_sprint = {}
    for path in sorted(glob.glob(os.path.join(digest_dir, "report*.json"))):
        try:
            with open(path) as f:
                d = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        m = re.search(r"(\d+)\s*:", d.get("sprint_name") or "")
        day = d.get("sprint_day")
        goals = d.get("goals") or []
        if not m or day is None or not goals:
            continue
        num = int(m.group(1))
        rec = by_sprint.setdefault(num, {"days": {}, "total_days": None})
        rec["days"][day] = any(g.get("status") == "behind" for g in goals)
        rec["total_days"] = d.get("sprint_total_days") or rec["total_days"]

    result = []
    for num in sorted(by_sprint):
        days = by_sprint[num]["days"]
        observed = sorted(days)
        behind = [d for d in observed if days[d]]
        if not behind:
            exited, exit_day = True, None  # в behind не был
        elif behind[-1] == observed[-1]:
            exited, exit_day = False, None  # behind на последнем наблюдении
        else:
            exited = True
            exit_day = next(d for d in observed if d > behind[-1])
        result.append({
            "number": num,
            "observed_days": observed,
            "behind_days": behind,
            "exited": exited,
            "exit_day": exit_day,
            "total_days": by_sprint[num]["total_days"],
        })
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(PROJECT_ROOT, "output", "sprint-review"))
    ap.add_argument("--digest-dir",
                    default=os.path.join(PROJECT_ROOT, "output", "daily_digest"))
    ap.add_argument("--out", default="/tmp/trends_data.json")
    args = ap.parse_args()

    paths = glob.glob(os.path.join(args.dir, "sprint*.json"))
    def num_of(p):
        m = re.search(r"sprint(\d+)", os.path.basename(p))
        return int(m.group(1)) if m else 0
    paths = sorted(paths, key=num_of)
    if not paths:
        print(f"ERROR: no sprint*.json in {args.dir}.", file=sys.stderr)
        print("Запусти /sprint-review N хотя бы для одного спринта.", file=sys.stderr)
        sys.exit(1)

    sprints = []
    for path in paths:
        with open(path) as f:
            data = json.load(f)
        sprint = data.get("sprint") or {}
        a = data.get("aggregates") or {}
        work_days = sprint.get("total_work_days")
        done_hours = a.get("done_hours_estimate")
        velocity_hours = (
            round(done_hours / work_days, 1) if done_hours and work_days else None
        )
        issues = data.get("issues") or []
        inflow_cats = Counter(
            (i.get("category") or "не заполнено")
            for i in issues if i.get("is_inflow")
        )
        raw_issues = [{
            "key": i["key"],
            "assignee": i.get("assignee") or "—",
            "is_done": bool(i.get("is_done")),
            "returns": i.get("returns") or 0,
            "estimate_sec": i.get("estimate_sec") or 0,
            "time_in_dev_sec": i.get("time_in_dev_sec") or 0,
        } for i in issues]
        sprints.append({
            "number": sprint.get("number"),
            "name": sprint.get("name"),
            "start_date": sprint.get("start_date"),
            "end_date": sprint.get("end_date"),
            "total_work_days": sprint.get("total_work_days"),
            "active_count": a.get("active_count"),
            "done_count": a.get("done_count"),
            "completion_pct": a.get("completion_pct"),
            "inflow_count": a.get("inflow_count"),
            "inflow_pct": a.get("inflow_pct"),
            "velocity_per_day": a.get("velocity_per_day"),
            "total_hours_estimate": a.get("total_hours_estimate"),
            "done_hours_estimate": done_hours,
            "velocity_hours_per_day": velocity_hours,
            "cycle_time_median_sec": (a.get("cycle_time") or {}).get("median"),
            "cycle_time_p75_sec": (a.get("cycle_time") or {}).get("p75"),
            "cycle_time_p90_sec": (a.get("cycle_time") or {}).get("p90"),
            "status_wait_median_sec": status_wait_medians(data.get("issues") or []),
            "inflow_categories": dict(inflow_cats),
            "_issues": raw_issues,
            "rework_count": a.get("rework_count"),
            "ktlo_pct_hours": a.get("ktlo_pct_hours"),
            "goal_kr_pct_hours": a.get("goal_kr_pct_hours"),
            "flow_efficiency_pct": a.get("flow_efficiency_pct"),
            "goal_verdict": data.get("goal_verdict"),
            "goal_total": data.get("goal_total"),
            "goal_done": data.get("goal_done"),
            "path": os.path.basename(path),
        })

    if len(sprints) == 1:
        print("WARNING: тренды по 1 спринту ненадёжны. Рекомендуется 3+.", file=sys.stderr)

    # Атрибуция: переходящая задача попадает в несколько снапшотов; считаем её
    # один раз - в последнем спринте появления (закрытая до старта спринта
    # задача в следующий снапшот не попадает, см. pre-done фильтр review).
    key_sprint_idx = defaultdict(list)
    for idx, s in enumerate(sprints):
        for it in s["_issues"]:
            key_sprint_idx[it["key"]].append(idx)
    key_last_idx = {k: v[-1] for k, v in key_sprint_idx.items()}

    # Rollover: доля задач спринта, уже встречавшихся в прошлых спринтах
    seen_keys = set()
    for idx, s in enumerate(sprints):
        keys = [it["key"] for it in s["_issues"]]
        if idx == 0 or not keys:
            # у первого спринта базы нет предыстории - rollover не определён
            s["rollover_count"] = None
            s["rollover_pct"] = None
        else:
            rolled = [k for k in keys if k in seen_keys]
            s["rollover_count"] = len(rolled)
            s["rollover_pct"] = round(len(rolled) / len(keys) * 100, 1)
        seen_keys |= set(keys)
    zombies = sorted(
        ({"key": k, "sprints": [sprints[i]["number"] for i in v]}
         for k, v in key_sprint_idx.items() if len(v) >= 3),
        key=lambda z: -len(z["sprints"]),
    )

    # Точность оценок: только задачи, атрибутированные этому спринту
    for idx, s in enumerate(sprints):
        attributed = [it for it in s["_issues"] if key_last_idx[it["key"]] == idx]
        est_ratio, est_by_assignee = estimation_accuracy(attributed)
        s["estimation_ratio"] = est_ratio
        s["estimation_by_assignee"] = est_by_assignee

    # Агрегат по исполнителям: каждая задача один раз (в спринте атрибуции);
    # «спринтов» - в скольких спринтах исполнитель вообще участвовал
    assignee_stats = defaultdict(lambda: {"sprints": 0, "taken": 0, "done": 0, "rework": 0})
    for idx, s in enumerate(sprints):
        present = set()
        for it in s["_issues"]:
            name = it["assignee"]
            present.add(name)
            if key_last_idx[it["key"]] != idx:
                continue
            assignee_stats[name]["taken"] += 1
            if it["is_done"]:
                assignee_stats[name]["done"] += 1
            if it["returns"] > 0:
                assignee_stats[name]["rework"] += 1
        for name in present:
            assignee_stats[name]["sprints"] += 1

    for s in sprints:
        s.pop("_issues")

    trajectories = goal_trajectories(args.digest_dir)

    metric_keys = [
        "velocity_per_day", "velocity_hours_per_day", "completion_pct",
        "inflow_pct", "rework_count",
        "ktlo_pct_hours", "goal_kr_pct_hours", "flow_efficiency_pct",
        "cycle_time_median_sec", "cycle_time_p90_sec", "estimation_ratio",
        "rollover_pct",
    ]
    trends_values = {k: [s[k] for s in sprints] for k in metric_keys}
    trends_arrows = {k: trend_arrow(v) for k, v in trends_values.items()}

    status_wait_trends = {}
    for st in PIPELINE_STATUSES:
        vals = [s["status_wait_median_sec"].get(st) for s in sprints]
        status_wait_trends[st] = {"values": vals, "arrow": trend_arrow(vals)}

    last3_vel = [v for v in trends_values["velocity_per_day"][-3:] if v is not None]
    avg_velocity = round(sum(last3_vel) / len(last3_vel), 2) if last3_vel else None

    last3_vh = [v for v in trends_values["velocity_hours_per_day"][-3:] if v is not None]
    avg_velocity_hours = round(sum(last3_vh) / len(last3_vh), 1) if last3_vh else None

    wd_vals = [s["total_work_days"] for s in sprints if s.get("total_work_days")]
    avg_work_days = round(sum(wd_vals) / len(wd_vals)) if wd_vals else None

    capacity_rec = round(avg_velocity * avg_work_days) if avg_velocity and avg_work_days else None
    capacity_hours_rec = (
        round(avg_velocity_hours * avg_work_days)
        if avg_velocity_hours and avg_work_days else None
    )

    insights = []

    # Inflow >20% multiple sprints
    high_inflow = [s for s in sprints[-3:] if (s.get("inflow_pct") or 0) > INFLOW_HIGH_PCT]
    if len(high_inflow) >= 2:
        insights.append({
            "text": f"Inflow >{INFLOW_HIGH_PCT}% в {len(high_inflow)} из последних 3 спринтов - "
                    "системная проблема с планированием",
            "level": "yellow",
        })

    # Inflow trend shift
    if len(sprints) >= 2:
        a = sprints[-1].get("inflow_pct")
        b = sprints[-2].get("inflow_pct")
        if a is not None and b is not None:
            d = a - b
            if abs(d) >= 10:
                direction = "снижается" if d < 0 else "растёт"
                level = "good" if d < 0 else "yellow"
                insights.append({
                    "text": f"Inflow {b}% → {a}% - {direction} ({abs(d):.0f} пп)",
                    "level": level,
                })

    # Completion vs velocity dynamic
    if len(sprints) >= 2:
        v1 = sprints[-1].get("velocity_per_day")
        v0 = sprints[-2].get("velocity_per_day")
        c1 = sprints[-1].get("completion_pct")
        c0 = sprints[-2].get("completion_pct")
        if None not in (v1, v0, c1, c0):
            v_delta = v1 - v0
            c_delta = c1 - c0
            if abs(v_delta) < 0.1 and c_delta < -10:
                insights.append({
                    "text": "Completion падает при стабильной velocity - растёт inflow или rework",
                    "level": "yellow",
                })
            elif v_delta > 0.1 and c_delta < -10:
                insights.append({
                    "text": "Velocity растёт, но completion падает - scope растёт быстрее команды",
                    "level": "yellow",
                })

    # Velocity in tasks rises while velocity in hours stalls - tasks getting smaller
    if len(sprints) >= 2:
        v1t, v0t = sprints[-1].get("velocity_per_day"), sprints[-2].get("velocity_per_day")
        v1h, v0h = (sprints[-1].get("velocity_hours_per_day"),
                    sprints[-2].get("velocity_hours_per_day"))
        if None not in (v1t, v0t, v1h, v0h) and v0t > 0 and v0h > 0:
            t_growth = (v1t - v0t) / v0t
            h_growth = (v1h - v0h) / v0h
            if t_growth > 0.10 and h_growth < 0.05:
                insights.append({
                    "text": f"Velocity в задачах выросла ({v0t:.2f} → {v1t:.2f}), "
                            f"а в часах нет ({v0h:.1f} → {v1h:.1f} ч/день) - "
                            "задачи измельчали, рост скорости иллюзорный",
                    "level": "yellow",
                })

    # Median cycle improves but p90 tail does not
    if len(sprints) >= 2:
        m1, m0 = (sprints[-1].get("cycle_time_median_sec"),
                  sprints[-2].get("cycle_time_median_sec"))
        p1, p0 = (sprints[-1].get("cycle_time_p90_sec"),
                  sprints[-2].get("cycle_time_p90_sec"))
        if None not in (m1, m0, p1, p0) and m0 > 0 and p0 > 0:
            m_drop = (m0 - m1) / m0
            p_drop = (p0 - p1) / p0
            if m_drop >= 0.2 and p_drop < 0.1:
                insights.append({
                    "text": f"Median cycle упал на {m_drop * 100:.0f}% "
                            f"({fmt_hours(m0)} → {fmt_hours(m1)}), а p90 лишь на "
                            f"{p_drop * 100:.0f}% ({fmt_hours(p0)} → {fmt_hours(p1)}) - "
                            "хвост долгих задач не ускорился",
                    "level": "yellow",
                })

    # Pipeline status queue rising 3 sprints in a row
    if len(sprints) >= 3:
        for st in PIPELINE_STATUSES:
            vals = [s["status_wait_median_sec"].get(st) for s in sprints[-3:]]
            if all(v is not None for v in vals) and vals[0] < vals[1] < vals[2]:
                insights.append({
                    "text": f"Очередь в '{st}' растёт 3 спринта подряд: "
                            f"{fmt_hours(vals[0])} → {fmt_hours(vals[1])} → "
                            f"{fmt_hours(vals[2])}",
                    "level": "yellow",
                })

    # High rollover in latest sprint
    last = sprints[-1]
    if (last.get("rollover_pct") or 0) >= 25:
        insights.append({
            "text": f"{last['rollover_pct']}% скоупа S{last['number']} "
                    f"({last['rollover_count']} задач) - переходящие задачи "
                    "из прошлых спринтов",
            "level": "yellow",
        })

    # Inflow dominated by goal-KR category - decomposition problem, not interruptions
    cats = last.get("inflow_categories") or {}
    total_inflow_cat = sum(cats.values())
    goal_kr = config.jira()["categories"]["goal_kr"]
    goal_inflow = cats.get(goal_kr, 0)
    if total_inflow_cat >= 5 and goal_inflow / total_inflow_cat > 0.5:
        insights.append({
            "text": f"Inflow S{last['number']} на {goal_inflow / total_inflow_cat * 100:.0f}% "
                    f"из «{goal_kr}» ({goal_inflow} из {total_inflow_cat}) - "
                    "цель доразбивается на ходу, проблема декомпозиции, а не прерываний",
            "level": "yellow",
        })

    # Goal exits 'behind' late (second half of sprint) in 2+ of last 3 tracked sprints
    base_numbers = {s["number"] for s in sprints}
    tracked = [t for t in trajectories if t["number"] in base_numbers][-3:]
    late = []
    for t in tracked:
        half = (t.get("total_days") or 10) / 2
        if not t["exited"] or (t["exit_day"] is not None and t["exit_day"] > half):
            late.append(t["number"])
    if len(tracked) >= 2 and len(late) >= 2:
        insights.append({
            "text": f"Цель выходит из behind во второй половине спринта (или не выходит) "
                    f"в {len(late)} из {len(tracked)} отслеженных спринтов: "
                    f"{', '.join('S' + str(n) for n in late)}",
            "level": "yellow",
        })

    # Active sprint (beyond snapshot base) currently behind
    for t in trajectories:
        if t["number"] > sprints[-1]["number"] and t["behind_days"] \
                and t["behind_days"][-1] == t["observed_days"][-1]:
            insights.append({
                "text": f"Активный S{t['number']}: цель в behind на день "
                        f"{t['observed_days'][-1]} из {t.get('total_days') or '?'}",
                "level": "red",
            })

    # Systematic underestimation by assignee over last 3 sprints
    if len(sprints) >= 3:
        names = set()
        for s in sprints[-3:]:
            names |= set((s.get("estimation_by_assignee") or {}).keys())
        for name in sorted(names):
            vals = [(s.get("estimation_by_assignee") or {}).get(name)
                    for s in sprints[-3:]]
            if all(v and v["n"] >= 2 and v["ratio"] >= 1.5 for v in vals):
                ratios = ", ".join(f"×{v['ratio']}" for v in vals)
                insights.append({
                    "text": f"{name} стабильно недооценивает 3 спринта подряд: "
                            f"факт/оценка {ratios}",
                    "level": "yellow",
                })

    # Rework rising over 3 sprints
    if len(sprints) >= 3:
        recent = [s.get("rework_count") or 0 for s in sprints[-3:]]
        if all(r > 0 for r in recent) and recent[-1] > recent[0]:
            insights.append({
                "text": f"Rework растёт: {recent[0]} → {recent[-1]} за 3 спринта",
                "level": "yellow",
            })

    # Rework concentration by assignee
    multi_sprint = {k: v for k, v in assignee_stats.items() if v["sprints"] >= 2}
    total_rw = sum(v["rework"] for v in multi_sprint.values())
    if total_rw > 0 and multi_sprint:
        top_name, top_v = max(multi_sprint.items(), key=lambda kv: kv[1]["rework"])
        if top_v["rework"] / total_rw > 0.5:
            insights.append({
                "text": f"{top_name} концентрирует {top_v['rework']}/{total_rw} "
                        f"({top_v['rework'] / total_rw * 100:.0f}%) rework за "
                        f"{top_v['sprints']} спринтов",
                "level": "yellow",
            })

    # KTLO >20% multiple sprints
    high_ktlo = [s for s in sprints[-3:] if (s.get("ktlo_pct_hours") or 0) > KTLO_HIGH_PCT]
    if len(high_ktlo) >= 2:
        insights.append({
            "text": f"KTLO >{KTLO_HIGH_PCT}% в {len(high_ktlo)} из последних 3 спринтов",
            "level": "yellow",
        })

    # Velocity downturn
    if len(sprints) >= 3 and trends_arrows.get("velocity_per_day") == "↓":
        v_vals = [v for v in trends_values["velocity_per_day"][-3:] if v is not None]
        if len(v_vals) >= 2 and v_vals[-1] < v_vals[0] * 0.8:
            insights.append({
                "text": f"Velocity снижается: {v_vals[0]:.2f} → {v_vals[-1]:.2f} зад/день",
                "level": "yellow",
            })

    # Goals reliability
    last3 = sprints[-3:]
    achieved = sum(1 for s in last3 if s.get("goal_verdict") == "achieved")
    failed = sum(1 for s in last3 if s.get("goal_verdict") == "failed")
    if len(last3) >= 3 and achieved == len(last3):
        insights.append({
            "text": f"Sprint Goal достигнут все {len(last3)} последних спринта подряд",
            "level": "good",
        })
    elif len(last3) >= 2 and failed >= 2:
        insights.append({
            "text": f"Sprint Goal провален в {failed} из {len(last3)} последних спринтов",
            "level": "red",
        })

    result = {
        "sprints": sprints,
        "trends_values": trends_values,
        "trends_arrows": trends_arrows,
        "status_wait_trends": status_wait_trends,
        "zombies": zombies,
        "goal_trajectories": trajectories,
        "avg_velocity_last3": avg_velocity,
        "avg_velocity_hours_last3": avg_velocity_hours,
        "avg_work_days": avg_work_days,
        "capacity_recommendation": capacity_rec,
        "capacity_hours_recommendation": capacity_hours_rec,
        "assignee_stats": {k: dict(v) for k, v in assignee_stats.items()},
        "insights": insights,
    }

    with open(args.out, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)

    rng = f"{sprints[0]['number']}-{sprints[-1]['number']}" if sprints else "—"
    print(f"Loaded {len(sprints)} sprint(s): {rng}")
    print(f"Avg velocity (last 3): {avg_velocity} зад/день, {avg_velocity_hours} ч/день")
    print(f"Avg work days: {avg_work_days}")
    print(f"Capacity recommendation: ~{capacity_hours_rec} часов (~{capacity_rec} задач)")
    print(f"Insights: {len(insights)}")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
