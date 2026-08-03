#!/usr/bin/env python3
"""
retro_process.py - подготовка данных для sprint-retro.

Вход:
  --review-data PATH    sprint{N}.json от sprint-review (обязательно)
  --start-scope PATH    опционально: явный путь к daily_digest snapshot стартового дня
                        (по умолчанию ищет output/daily_digest/report{start_date}.json)
  --out PATH            по умолчанию /tmp/retro_data.json

Если sprint{N}.json не найден - выход с инструкцией запустить /sprint-review.

Выход: JSON со start-commit метриками + готовыми списками positives/concerns
(по порогам из review_render.py) для retro_render.py.
"""
import argparse
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from review_render import (  # noqa: E402
    BOTTLENECK_HOURS,
    EFF_GOOD_PCT,
    EFF_LOW_PCT,
    INFLOW_HIGH_PCT,
    KTLO_HIGH_PCT,
    RUSH_END_PCT,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def compute_metrics(review, start_scope):
    issues = review["issues"]
    active = [i for i in issues if not i["is_pre_done"]]
    aggregates = review["aggregates"]

    # Start scope: либо точный из daily_digest snapshot, либо приближённый
    # через inflow-detection (issue.created < sprint.start + 1d).
    snapshot = None
    if start_scope:
        # daily_digest snapshot хранит стартовый список под "issues";
        # "issues_snapshot" - имя из старой схемы (оставлено для совместимости).
        snapshot = start_scope.get("issues_snapshot") or start_scope.get("issues")
    pre_done_keys = {i["key"] for i in issues if i["is_pre_done"]}
    if snapshot:
        # pre-done не участвуют в метриках (как и в active)
        start_keys = {s["key"] for s in snapshot} - pre_done_keys
        source = "daily_digest_snapshot"
    else:
        start_keys = {i["key"] for i in active if not i["is_inflow"]}
        source = "inflow_detection"

    start_issues = [i for i in active if i["key"] in start_keys]
    # Outflow: были в стартовом снапшоте, но из JQL sprint=N уже не возвращаются
    # (убраны из спринта). Из знаменателя стартового коммита не выпадают -
    # иначе completion_pct завышается.
    outflow_keys = sorted(start_keys - {i["key"] for i in issues})
    start_done = sum(1 for i in start_issues if i["is_done"])
    start_cancelled = sum(1 for i in start_issues if i["is_cancelled"])
    start_commit = len(start_keys)

    inflow_issues = [i for i in active if i["key"] not in start_keys]
    inflow_done = sum(1 for i in inflow_issues if i["is_done"])
    inflow_cancelled = sum(1 for i in inflow_issues if i["is_cancelled"])
    inflow_open = len(inflow_issues) - inflow_done - inflow_cancelled

    total_work_days = review["sprint"]["total_work_days"]
    velocity_start = round(start_done / max(total_work_days, 1), 2)
    velocity_all = aggregates["velocity_per_day"]

    completion_pct = round(start_done / max(start_commit, 1) * 100, 1)
    no_cancel_denom = start_commit - start_cancelled
    completion_no_cancel_pct = (
        round(start_done / no_cancel_denom * 100, 1) if no_cancel_denom > 0 else 0
    )
    inflow_pct = round(len(inflow_issues) / max(start_commit, 1) * 100, 1)

    unfinished_start = [i for i in start_issues if not i["is_done"] and not i["is_cancelled"]]
    unfinished_inflow = [i for i in inflow_issues if not i["is_done"] and not i["is_cancelled"]]

    bd = aggregates["burndown"]
    bd_total = bd["first_half_done"] + bd["second_half_done"]
    second_half_pct = round(bd["second_half_done"] / max(bd_total, 1) * 100, 1) if bd_total else 0

    return {
        "source": source,
        "goal_verdict": review["goal_verdict"],
        "goal_done": review["goal_done"],
        "goal_total": review["goal_total"],
        "start_commit": start_commit,
        "start_done": start_done,
        "start_cancelled": start_cancelled,
        "completion_pct": completion_pct,
        "completion_no_cancel_pct": completion_no_cancel_pct,
        "velocity_per_day_start": velocity_start,
        "velocity_per_day_all": velocity_all,
        "inflow_count": len(inflow_issues),
        "inflow_pct": inflow_pct,
        "outflow_count": len(outflow_keys),
        "outflow_keys": outflow_keys,
        "inflow_done": inflow_done,
        "inflow_cancelled": inflow_cancelled,
        "inflow_open": inflow_open,
        "cycle_time_median_sec": aggregates["cycle_time"]["median"],
        "flow_efficiency_pct": aggregates["flow_efficiency_pct"],
        "rework_count": aggregates["rework_count"],
        "ktlo_pct_hours": aggregates["ktlo_pct_hours"],
        "second_half_pct": second_half_pct,
        "unfinished_start_keys": [i["key"] for i in unfinished_start],
        "unfinished_inflow_keys": [i["key"] for i in unfinished_inflow],
    }


def compute_positives(m, review):
    out = []
    a = review["aggregates"]

    if m["goal_verdict"] == "achieved":
        out.append({"text": f"Sprint Goal достигнута - все {m['goal_total']} goal-задач закрыты"})

    if m["rework_count"] == 0 and m["start_commit"] >= 5:
        out.append({"text": "Без rework - ни одна задача не возвращалась"})
    elif m["rework_count"] <= 2 and m["start_commit"] >= 10:
        out.append({"text": f"Низкий rework - {m['rework_count']} задач с возвратами"})

    if m["flow_efficiency_pct"] >= EFF_GOOD_PCT:
        out.append({"text": f"Отличный Flow Efficiency - {m['flow_efficiency_pct']}% "
                            "(задачи активно обрабатывались)"})

    if 0 < m["second_half_pct"] <= 60:
        out.append({"text": f"Равномерный burndown - {m['second_half_pct']}% закрытий во второй половине"})

    if m["inflow_count"] == 0:
        out.append({"text": "Нулевой inflow - scope зафиксирован с начала спринта"})
    elif m["inflow_pct"] <= INFLOW_HIGH_PCT:
        out.append({"text": f"Контролируемый inflow - {m['inflow_pct']}% "
                            f"(ниже порога {INFLOW_HIGH_PCT}%)"})

    if 0 < m["ktlo_pct_hours"] <= KTLO_HIGH_PCT:
        out.append({"text": f"Здоровая доля KTLO - {m['ktlo_pct_hours']}% часов (в норме)"})

    prev = review.get("prev_sprint_metrics") or {}
    prev_ct = (prev.get("cycle_time") or {}).get("median") or 0
    cur_ct = a["cycle_time"]["median"]
    if prev_ct > 0 and 0 < cur_ct < prev_ct * 0.8:
        out.append({"text": f"Cycle time улучшился vs предыдущего спринта "
                            f"({prev_ct // 3600}ч → {cur_ct // 3600}ч)"})

    return out


def compute_concerns(m, review):
    out = []
    issues = review["issues"]

    if m["goal_verdict"] == "failed":
        unfin = [i for i in issues if i["is_goal"] and not i["is_done"] and not i["is_pre_done"]]
        out.append({
            "text": f"Sprint Goal не достигнута - {len(unfin)} goal-задач открыты",
            "examples": [i["key"] for i in unfin[:3]],
            "level": "red",
        })
    elif m["goal_verdict"] == "partial":
        unfin = [i for i in issues if i["is_goal"] and not i["is_done"] and not i["is_pre_done"]]
        out.append({
            "text": f"Sprint Goal достигнута частично - {m['goal_total'] - m['goal_done']} "
                    f"из {m['goal_total']} goal-задач не закрыты",
            "examples": [i["key"] for i in unfin[:3]],
            "level": "yellow",
        })

    if m["second_half_pct"] > RUSH_END_PCT:
        out.append({
            "text": f"Rush в конце - {m['second_half_pct']}% закрытий во второй половине "
                    f"(порог {RUSH_END_PCT}%)",
            "level": "yellow",
        })

    if m["inflow_pct"] > INFLOW_HIGH_PCT:
        out.append({
            "text": f"Высокий inflow - {m['inflow_pct']}% задач добавлено после старта "
                    f"(порог {INFLOW_HIGH_PCT}%)",
            "level": "yellow",
        })

    bottleneck_sec = BOTTLENECK_HOURS * 3600
    for status in config.status_list("code_review", "ready_to_test", "test"):
        vals = [
            i["time_in_status_sec"].get(status, 0) for i in issues
            if not i["is_pre_done"] and i["is_done"]
            and i["time_in_status_sec"].get(status, 0) > 0
        ]
        if not vals:
            continue
        med = statistics.median(vals)
        if med > bottleneck_sec:
            out.append({
                "text": f"Bottleneck {status} - медиана {med / 3600:.1f}ч "
                        f"(порог {BOTTLENECK_HOURS}ч)",
                "level": "yellow",
            })

    if m["rework_count"] > 0:
        rework_keys = [i["key"] for i in issues
                       if not i["is_pre_done"] and i["returns"] > 0][:3]
        out.append({
            "text": f"{m['rework_count']} задач с rework",
            "examples": rework_keys,
            "level": "yellow",
        })

    unfin_count = len(m["unfinished_start_keys"]) + len(m["unfinished_inflow_keys"])
    if unfin_count > 0:
        out.append({
            "text": f"{unfin_count} незакрытых задач перенесено в следующий спринт",
            "level": "yellow",
        })

    fe = m["flow_efficiency_pct"]
    if 0 < fe < EFF_LOW_PCT:
        out.append({
            "text": f"Flow Efficiency {fe}% - задачи большую часть времени ждали "
                    f"(порог {EFF_LOW_PCT}%)",
            "level": "red",
        })

    if m["ktlo_pct_hours"] > KTLO_HIGH_PCT:
        out.append({
            "text": f"KTLO {m['ktlo_pct_hours']}% часов - выше нормы {KTLO_HIGH_PCT}%",
            "level": "yellow",
        })

    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--review-data", required=True,
                    help="Путь к output/sprint-review/sprint{N}.json")
    ap.add_argument("--start-scope", default=None,
                    help="Опционально: явный путь к daily_digest snapshot стартового дня")
    ap.add_argument("--out", default="/tmp/retro_data.json")
    args = ap.parse_args()

    if not os.path.exists(args.review_data):
        print(f"ERROR: {args.review_data} not found.", file=sys.stderr)
        print("Запусти сначала /sprint-review N для нужного спринта.", file=sys.stderr)
        sys.exit(1)

    with open(args.review_data) as f:
        review = json.load(f)

    sprint = review["sprint"]
    start_date = sprint.get("start_date")

    if args.start_scope:
        start_scope_path = args.start_scope
    elif start_date:
        start_scope_path = os.path.join(
            PROJECT_ROOT, "output", "daily_digest", f"report{start_date}.json"
        )
    else:
        start_scope_path = None

    start_scope = None
    if start_scope_path and os.path.exists(start_scope_path):
        try:
            with open(start_scope_path) as f:
                start_scope = json.load(f)
        except Exception as e:
            print(f"WARNING: failed to read {start_scope_path}: {e}", file=sys.stderr)

    metrics = compute_metrics(review, start_scope)
    positives = compute_positives(metrics, review)
    concerns = compute_concerns(metrics, review)

    result = {
        "sprint": sprint,
        "metrics": metrics,
        "positives": positives,
        "concerns": concerns,
        "review_data_path": args.review_data,
        "start_scope_path": start_scope_path if start_scope else None,
    }

    with open(args.out, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)

    print(f"Sprint {sprint['name']} (N={sprint.get('number')})")
    print(f"Start scope source: {metrics['source']}"
          + ("" if start_scope else "  (no daily_digest snapshot found)"))
    print(f"Start commit: {metrics['start_done']}/{metrics['start_commit']} "
          f"({metrics['completion_pct']}%, без cancelled: {metrics['completion_no_cancel_pct']}%)")
    print(f"Velocity: {metrics['velocity_per_day_start']:.2f}/day (start) "
          f"vs {metrics['velocity_per_day_all']:.2f}/day (all)")
    print(f"Inflow: {metrics['inflow_count']} ({metrics['inflow_pct']}%) - "
          f"done {metrics['inflow_done']}, cancelled {metrics['inflow_cancelled']}, "
          f"open {metrics['inflow_open']}")
    if metrics["outflow_count"]:
        print(f"Outflow: {metrics['outflow_count']} {metrics['outflow_keys']} "
              "(в знаменателе стартового коммита)")
    print(f"Unfinished: start={len(metrics['unfinished_start_keys'])}, "
          f"inflow={len(metrics['unfinished_inflow_keys'])}")
    print(f"Positives: {len(positives)}, Concerns: {len(concerns)}")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
