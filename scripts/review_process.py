#!/usr/bin/env python3
"""
review_process.py - обработка jira-raw для sprint-review.

Вход:
  --jira-raw PATH         путь к raw-результату jira_search (jql sprint=X)
  --sprint-number N       опционально: выбрать спринт из поля спринта по номеру в названии
                          (если не указан - берётся ACTIVE)
  --out PATH              по умолчанию /tmp/sprint_data.json

Выход: JSON со схемой sprint_data (issues + aggregates) для review_render.py.

Все вычисления времени - через рабочие часы (jira_time.work_seconds_between).
Sub-task'и фильтруются, pre-done (закрытые до старта спринта) - помечаются.
"""
import argparse
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import config  # noqa: E402
from jira_time import (
    TZ,
    WORK_DAY_SEC,
    count_workdays,
    parse_dt,
    parse_jira_time,
    parse_transitions,
    returns_count,
    time_in_each_status,
    work_seconds_between,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(PROJECT_ROOT, "output", "sprint-review")

DONE_STATUSES = config.done_statuses()
MOBILE_DONE = config.done_statuses(mobile=True)
DEV_STATUSES = config.statuses("dev")
CR_STATUSES = config.statuses("code_review")
RTT_STATUSES = config.statuses("ready_to_test")
TEST_STATUSES = config.statuses("test")
RTP_STATUSES = config.statuses("ready_to_prod")
IDLE_STATUSES = config.statuses("idle")
CANCELLED = config.jira()["statuses"]["cancelled"]

ACTIVE_STATUSES = DEV_STATUSES | CR_STATUSES | RTT_STATUSES | TEST_STATUSES | RTP_STATUSES

# Поле-классификатор задачи (jira.fields.category). Goal-directed work vs всё остальное.
GOAL_LABEL = config.jira()["goal_label"]
GOAL_KR_CATEGORY = config.jira()["categories"]["goal_kr"]
NA_CATEGORY = config.jira()["categories"]["not_set"]

BOTTLENECK_SEC = 2 * WORK_DAY_SEC


def is_done_status(status, stack):
    if config.is_mobile(stack):
        return status in MOBILE_DONE
    return status in DONE_STATUSES


def parse_sprint_string(s):
    """Парс строки поля спринта (jira.fields.sprint)."""
    info = {"id": None, "name": None, "start_date": None, "end_date": None,
            "state": None, "goal_text": ""}
    m = re.search(r"id=(\d+),", s)
    if m: info["id"] = m.group(1)
    m = re.search(r"name=(.*?),(?:incompleteIssuesDestinationId|sequence|startDate|state|rapidViewId)", s)
    if m: info["name"] = m.group(1)
    m = re.search(r"startDate=([\dT:\-\.Z]+|<null>)", s)
    if m and m.group(1) != "<null>": info["start_date"] = m.group(1)
    m = re.search(r"endDate=([\dT:\-\.Z]+|<null>)", s)
    if m and m.group(1) != "<null>": info["end_date"] = m.group(1)
    m = re.search(r"state=(\w+)", s)
    if m: info["state"] = m.group(1)
    m = re.search(r"goal=(.*?),id=", s, re.DOTALL)
    if m: info["goal_text"] = m.group(1)
    return info


def load_jira_raw(path):
    with open(path) as f:
        data = json.load(f)
    inner = data
    if isinstance(data, dict) and "result" in data and isinstance(data["result"], str):
        inner = json.loads(data["result"])
    if "issues" in inner:
        return inner["issues"]
    return inner if isinstance(inner, list) else []


def find_sprint(issues, sprint_number=None):
    """Из поля спринта первого подходящего issue выбрать целевой спринт."""
    seen = []
    for it in issues:
        sprints = (it.get(config.field("sprint")) or {}).get("value") or []
        for s in sprints:
            info = parse_sprint_string(s)
            seen.append(info)
            if sprint_number is not None:
                # Номер спринта - первое число в названии («Sprint 33: 13.04-24.04» → 33).
                # Поиск подстроки по всему имени матчился на даты (24 ловило «24.04»).
                m = re.search(r"\d+", info["name"] or "")
                if m and int(m.group()) == sprint_number:
                    return info
            else:
                if info["state"] == "ACTIVE":
                    return info
        if seen:
            break
    return None


def status_as_of(transitions, current_status, at_dt):
    """Статус задачи на момент at_dt по changelog.

    Для CLOSED-спринтов ревью может генерироваться сильно позже закрытия -
    текущий статус уже уехал вперёд (задача доделана в следующем спринте).
    Без отката статуса такие задачи ложно считаются done в старом спринте.
    """
    st = None
    for t in transitions:
        ts = parse_dt(t["at"])
        if not ts:
            continue
        if ts <= at_dt:
            st = t["to"]
        else:
            if st is None:
                st = t["from"]  # ни одного перехода до at_dt - статус до первого
            break
    return st or current_status


def first_done_at(transitions, stack):
    done_set = MOBILE_DONE if config.is_mobile(stack) else DONE_STATUSES
    for t in transitions:
        if t["to"] in done_set:
            return parse_dt(t["at"])
    return None


def first_dev_at(transitions):
    for t in transitions:
        if t["to"] in DEV_STATUSES:
            return parse_dt(t["at"])
    return None


def cycle_time_sec(transitions, stack):
    dev = first_dev_at(transitions)
    done = first_done_at(transitions, stack)
    if dev and done and done > dev:
        return work_seconds_between(dev, done)
    return 0


def issuelinks_blocked_by(it, sprint_end_dt):
    """Возвращает блокеры (links типа "Blocks" inward) + added/removed_at из changelog."""
    blocks_by_key = {}
    for l in it.get("issuelinks") or []:
        ltype = (l.get("type") or {}).get("name")
        inward = l.get("inward_issue")
        if ltype == "Blocks" and inward and inward.get("key"):
            blocks_by_key[inward["key"]] = {
                "key": inward["key"], "added_at": None, "removed_at": None,
                "blocker_status": (inward.get("fields", {}).get("status") or {}).get("name"),
            }
    for c in it.get("changelogs") or []:
        c_at = c.get("created")
        for item in c.get("items") or []:
            if item.get("field") != "Link":
                continue
            ts_to = item.get("to_string") or ""
            ts_from = item.get("from_string") or ""
            for ts, is_add in [(ts_to, True), (ts_from, False)]:
                m = config.ticket_re().search(ts)
                if not m:
                    continue
                if "block" not in ts.lower():
                    continue
                key = m.group(1)
                b = blocks_by_key.get(key) or {"key": key, "added_at": None, "removed_at": None,
                                               "blocker_status": None}
                if is_add and not b["added_at"]:
                    b["added_at"] = c_at
                elif not is_add and not b["removed_at"]:
                    b["removed_at"] = c_at
                blocks_by_key[key] = b
    return list(blocks_by_key.values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jira-raw", required=True)
    ap.add_argument("--sprint-number", type=int, default=None)
    ap.add_argument("--out", default="/tmp/sprint_data.json")
    args = ap.parse_args()

    raw = load_jira_raw(args.jira_raw)
    if not raw:
        print(f"ERROR: no issues in {args.jira_raw}", file=sys.stderr)
        sys.exit(1)

    sprint = find_sprint(raw, args.sprint_number)
    if not sprint or not sprint.get("start_date") or not sprint.get("end_date"):
        print(f"ERROR: target sprint not found (number={args.sprint_number})", file=sys.stderr)
        sys.exit(1)

    sprint_start = date.fromisoformat(sprint["start_date"][:10])
    sprint_end = date.fromisoformat(sprint["end_date"][:10])
    sprint_start_dt = datetime.combine(sprint_start, datetime.min.time(), tzinfo=TZ)
    sprint_end_dt = datetime.combine(sprint_end, datetime.max.time(), tzinfo=TZ)
    inflow_after_dt = sprint_start_dt + timedelta(days=1)
    total_work_days = count_workdays(sprint_start, sprint_end)

    sprint_number = None
    if sprint["name"]:
        m = re.search(r"\d+", sprint["name"])
        if m:
            sprint_number = int(m.group())

    # Для закрытого спринта все статусные метрики - на момент конца спринта,
    # а не «сейчас» (см. status_as_of).
    as_of_end = sprint.get("state") == "CLOSED"
    if as_of_end:
        print(f"Sprint CLOSED - статусы откатываются на конец спринта ({sprint_end.isoformat()})")

    # Sub-task filter
    issues = []
    sub_count = 0
    for i in raw:
        it = i.get("issue_type") or {}
        if it.get("name") == "Sub-task" or it.get("subtask"):
            sub_count += 1
            continue
        issues.append(i)

    out_issues = []
    active_full_by_key = {}
    for it in issues:
        key = it["key"]
        summary = it.get("summary", "")
        status = (it.get("status") or {}).get("name")
        assignee_obj = it.get("assignee")
        if isinstance(assignee_obj, dict):
            assignee = assignee_obj.get("name") or assignee_obj.get("display_name")
        else:
            assignee = assignee_obj

        stack_field = it.get(config.field("stack")) or {}
        stack_val = stack_field.get("value") if isinstance(stack_field, dict) else stack_field
        if isinstance(stack_val, dict):
            stack_val = stack_val.get("value")
        stack = stack_val or "— не задано"

        cat_field = it.get(config.field("category")) or {}
        cat_val = cat_field.get("value") if isinstance(cat_field, dict) else cat_field
        if isinstance(cat_val, dict):
            cat_val = cat_val.get("value")
        category = cat_val or NA_CATEGORY
        is_ktlo = category not in (GOAL_KR_CATEGORY, NA_CATEGORY)

        tt = it.get("timetracking") or {}
        estimate_sec = parse_jira_time(tt.get("original_estimate"))
        time_spent_sec = parse_jira_time(tt.get("time_spent"))

        labels = it.get("labels") or []
        is_goal = GOAL_LABEL in labels

        transitions = parse_transitions(it)
        if as_of_end:
            status = status_as_of(transitions, status, sprint_end_dt)
        first_done = first_done_at(transitions, stack)
        is_pre_done = bool(first_done and first_done.date() < sprint_start)
        is_done_now = is_done_status(status, stack)
        is_cancelled = status == CANCELLED
        is_idle = status in IDLE_STATUSES and not is_done_now
        is_in_progress = (status in ACTIVE_STATUSES) and not is_done_now and not is_cancelled

        created_dt = parse_dt(it.get("created"))
        is_inflow = bool(created_dt and created_dt >= inflow_after_dt)

        tis = time_in_each_status(transitions, sprint_end_dt, sprint_start_dt)
        tis_full = time_in_each_status(transitions, sprint_end_dt)
        active_full_by_key[key] = (
            tis_full.get("DEV", 0)
            + sum(tis_full.get(s, 0) for s in CR_STATUSES)
            + sum(tis_full.get(s, 0) for s in TEST_STATUSES)
        )
        cycle_sec = cycle_time_sec(transitions, stack)

        # Раньше брались из кастомных полей плагина Time in Status;
        # на проектах без плагина считаем по changelog.
        time_in_dev = sum(tis_full.get(s, 0) for s in DEV_STATUSES)
        returns = returns_count(transitions, DEV_STATUSES)

        blocked_by = issuelinks_blocked_by(it, sprint_end_dt)
        blocked_sec = 0
        for b in blocked_by:
            a = parse_dt(b.get("added_at"))
            r = parse_dt(b.get("removed_at")) or sprint_end_dt
            if a and r > a:
                blocked_sec += work_seconds_between(a, r)

        out_issues.append({
            "key": key, "summary": summary, "status": status,
            "assignee": assignee, "stack": stack,
            "is_pre_done": is_pre_done, "is_inflow": is_inflow, "is_outflow": False,
            "is_goal": is_goal, "is_cancelled": is_cancelled, "is_done": is_done_now,
            "is_in_progress": is_in_progress, "is_idle": is_idle,
            "estimate_sec": estimate_sec, "time_spent_sec": time_spent_sec,
            "time_in_dev_sec": int(time_in_dev),
            "category": category, "is_ktlo": is_ktlo, "returns": int(returns),
            "transitions": transitions,
            "time_in_status_sec": dict(tis),
            "cycle_time_sec": cycle_sec,
            "issuelinks_blocked_by": blocked_by,
            "blocked_work_sec": blocked_sec,
            "first_done_at": first_done.isoformat() if first_done else None,
            "created_at": it.get("created"),
            "labels": labels,
        })

    active = [i for i in out_issues if not i["is_pre_done"]]
    done = [i for i in active if i["is_done"]]
    cancelled = [i for i in active if i["is_cancelled"]]
    inflow = [i for i in active if i["is_inflow"]]
    in_progress = [i for i in active if i["is_in_progress"]]
    idle = [i for i in active if i["is_idle"]]

    velocity = len(done) / total_work_days if total_work_days else 0

    cat_counter = defaultdict(lambda: {"count": 0, "hours": 0.0, "done": 0})
    for i in active:
        c = cat_counter[i["category"]]
        c["count"] += 1
        c["hours"] += i["estimate_sec"] / 3600
        if i["is_done"]:
            c["done"] += 1
    total_hours = sum(c["hours"] for c in cat_counter.values()) or 1
    categories = sorted([
        {
            "name": k, "count": v["count"], "hours": round(v["hours"], 1),
            "pct_count": round(v["count"] / max(len(active), 1) * 100, 1),
            "pct_hours": round(v["hours"] / total_hours * 100, 1),
            "done": v["done"],
            "done_pct": round(v["done"] / max(v["count"], 1) * 100, 1),
        }
        for k, v in cat_counter.items()
    ], key=lambda x: (-x["count"], -x["hours"]))

    def cat_pct(name, field):
        return next((c[field] for c in categories if c["name"] == name), 0)

    by_stack_d = defaultdict(lambda: {"count": 0, "done": 0, "rework": 0, "cycles": []})
    for i in active:
        st = i["stack"]
        by_stack_d[st]["count"] += 1
        if i["is_done"]:
            by_stack_d[st]["done"] += 1
        if i["returns"] > 0:
            by_stack_d[st]["rework"] += 1
        if i["is_done"] and i["cycle_time_sec"] > 0:
            by_stack_d[st]["cycles"].append(i["cycle_time_sec"])
    by_stack = [
        {"stack": k, "count": v["count"], "done": v["done"], "rework": v["rework"],
         "median_cycle_sec": int(statistics.median(v["cycles"])) if v["cycles"] else 0}
        for k, v in sorted(by_stack_d.items(), key=lambda x: -x[1]["count"])
    ]

    by_assignee_d = defaultdict(lambda: {"taken": 0, "done": 0, "in_progress": 0,
                                          "rework": 0, "estimates": []})
    for i in active:
        a = i["assignee"] or "— не назначено"
        by_assignee_d[a]["taken"] += 1
        if i["is_done"]:
            by_assignee_d[a]["done"] += 1
        if i["is_in_progress"]:
            by_assignee_d[a]["in_progress"] += 1
        if i["returns"] > 0:
            by_assignee_d[a]["rework"] += 1
        if i["estimate_sec"] > 0:
            by_assignee_d[a]["estimates"].append(i["estimate_sec"])
    by_assignee = [
        {"name": k, "taken": v["taken"], "done": v["done"],
         "in_progress": v["in_progress"], "rework": v["rework"],
         "avg_estimate_sec": int(statistics.mean(v["estimates"])) if v["estimates"] else 0}
        for k, v in sorted(by_assignee_d.items(), key=lambda x: -x[1]["taken"])
    ]

    cycles_done = sorted([i["cycle_time_sec"] for i in done if i["cycle_time_sec"] > 0])
    def pct(arr, p):
        if not arr: return 0
        return arr[min(len(arr) - 1, int(len(arr) * p))]
    ct_block = {
        "median": int(statistics.median(cycles_done)) if cycles_done else 0,
        "p75": int(pct(cycles_done, 0.75)),
        "p90": int(pct(cycles_done, 0.90)),
    }

    fe_vals = []
    for i in done:
        c = i["cycle_time_sec"]
        if c <= 0:
            continue
        # cycle_time_sec - полный DEV→Done, поэтому и активное время берём
        # по полной истории (не клипнутое к окну спринта).
        fe_vals.append(active_full_by_key.get(i["key"], 0) / c * 100)
    flow_eff_pct = round(statistics.median(fe_vals), 1) if fe_vals else 0

    half_workdays = max(1, total_work_days // 2)
    half_date = sprint_start
    walked = 0
    while walked < half_workdays:
        half_date += timedelta(days=1)
        if half_date.weekday() < 5:
            walked += 1
    first_half_done = sum(
        1 for i in done
        if i["first_done_at"] and date.fromisoformat(i["first_done_at"][:10]) <= half_date
    )
    second_half_done = len(done) - first_half_done

    status_dist = dict(Counter(i["status"] for i in active))
    rework_count = sum(1 for i in active if i["returns"] > 0)
    goal_issues = [i for i in active if i["is_goal"]]
    goal_total = len(goal_issues)
    goal_done = sum(1 for i in goal_issues if i["is_done"])
    if goal_total == 0:
        goal_verdict = "no_goal"
    elif goal_done == goal_total:
        goal_verdict = "achieved"
    elif goal_done == 0:
        goal_verdict = "failed"
    else:
        goal_verdict = "partial"

    # Prev sprint metrics
    prev_metrics = None
    if sprint_number:
        prev_json = os.path.join(OUT_DIR, f"sprint{sprint_number - 1}.json")
        if os.path.exists(prev_json):
            try:
                with open(prev_json) as f:
                    prev_data = json.load(f)
                prev_metrics = prev_data.get("aggregates") or prev_data
            except Exception as e:
                print(f"WARNING: failed to load prev metrics: {e}", file=sys.stderr)

    aggregates = {
        "active_count": len(active),
        "done_count": len(done),
        "in_progress_count": len(in_progress),
        "idle_count": len(idle),
        "cancelled_count": len(cancelled),
        "inflow_count": len(inflow),
        "outflow_count": 0,
        "velocity_per_day": round(velocity, 2),
        "ktlo_pct_hours": round(sum(
            c["pct_hours"] for c in categories
            if c["name"] not in (GOAL_KR_CATEGORY, NA_CATEGORY)), 1),
        "goal_kr_pct_hours": cat_pct(GOAL_KR_CATEGORY, "pct_hours"),
        "na_pct_count": cat_pct(NA_CATEGORY, "pct_count"),
        "rework_count": rework_count,
        "cycle_time": ct_block,
        "flow_efficiency_pct": flow_eff_pct,
        "burndown": {"first_half_done": first_half_done,
                     "second_half_done": second_half_done,
                     "half_date": half_date.isoformat()},
        "status_distribution": status_dist,
        "categories": categories,
        "by_stack": by_stack,
        "by_assignee": by_assignee,
        "completion_pct": round(len(done) / max(len(active), 1) * 100, 1),
        "inflow_pct": round(len(inflow) / max(len(active), 1) * 100, 1),
        "total_hours_estimate": round(total_hours, 1),
        "done_hours_estimate": round(sum(i["estimate_sec"] / 3600 for i in done), 1),
    }

    result = {
        "sprint": {
            "id": sprint["id"], "name": sprint["name"], "number": sprint_number,
            "start_date": sprint["start_date"][:10],
            "end_date": sprint["end_date"][:10],
            "goal_text": sprint.get("goal_text", "").strip(),
            "total_work_days": total_work_days,
        },
        "goal_verdict": goal_verdict,
        "goal_total": goal_total,
        "goal_done": goal_done,
        "prev_sprint_metrics": prev_metrics,
        "issues": out_issues,
        "aggregates": aggregates,
        "stats": {
            "total_loaded": len(raw),
            "sub_tasks_filtered": sub_count,
            "pre_done_filtered": sum(1 for i in out_issues if i["is_pre_done"]),
        },
    }

    with open(args.out, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)

    print(f"Sprint {sprint['name']} (id={sprint['id']}, N={sprint_number})")
    print(f"Range: {sprint['start_date'][:10]} → {sprint['end_date'][:10]} ({total_work_days} work days)")
    print(f"Loaded {len(raw)}; sub-tasks filtered: {sub_count}; pre-done: {sum(1 for i in out_issues if i['is_pre_done'])}")
    print(f"Active: {len(active)}, Done: {len(done)} ({aggregates['completion_pct']}%), "
          f"In progress: {len(in_progress)}, Idle: {len(idle)}, Cancelled: {len(cancelled)}")
    print(f"Inflow: {len(inflow)} ({aggregates['inflow_pct']}%)")
    print(f"Goals: {goal_done}/{goal_total} ({goal_verdict})")
    print(f"Velocity: {velocity:.2f}/day; Cycle median: {ct_block['median']/3600:.1f}h; "
          f"Flow efficiency: {flow_eff_pct}%")
    print(f"KTLO hours: {aggregates['ktlo_pct_hours']}%; Goal KR hours: {aggregates['goal_kr_pct_hours']}%")
    print(f"Rework: {rework_count}; Categories: {len(categories)}")
    if prev_metrics:
        print("Prev sprint metrics: loaded")
    else:
        print("Prev sprint metrics: not available (no .json file)")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
