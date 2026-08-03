#!/usr/bin/env python3
"""
trends_render.py - рендер velocity-trends отчёта из /tmp/trends_data.json.

Вход:
  --data PATH      trends_data.json от trends_process.py
  --out PATH       путь к .md (default output/velocity-trends/trends-YYYY-MM-DD.md)

Все секции 1-8 рендерятся детерминированно (включая insights - они уже готовы
в trends_data.json от trends_process.py).
"""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from jira_time import TZ  # noqa: E402
from review_render import INFLOW_HIGH_PCT, fmt_hours  # noqa: E402
from trends_process import trend_arrow  # noqa: E402

VERDICT_ICON = {"achieved": "✅", "partial": "🟡", "failed": "🔴", "no_goal": "⚪"}
LEVEL_ICON = {"yellow": "⚠️", "red": "🔴", "good": "✅"}


def fmt_pct(v):
    return f"{v}%" if v is not None else "—"


def fmt_int(v):
    return str(v) if v is not None else "—"


def fmt_period(s):
    sd, ed = s.get("start_date"), s.get("end_date")
    if not sd or not ed:
        return "—"
    return f"{sd[5:]}-{ed[5:]}"


def section_1(data):
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    n = len(data.get("sprints") or [])
    return (
        f"# Velocity Trends - {config.jira()['project_key']}\n"
        f"Сгенерировано: {today} | Спринтов в базе: {n}\n"
    )


def section_2(data):
    sprints = data["sprints"]
    arrows = data.get("trends_arrows") or {}
    headers = ["Метрика"] + [f"S{s['number']}" for s in sprints] + ["Тренд"]

    out = ["### 2. Сводная таблица", "", "| " + " | ".join(headers) + " |",
           "|" + "---|" * len(headers)]

    def row(label, vals_fn, arrow_key=None):
        cells = [label] + [vals_fn(s) for s in sprints]
        cells.append(arrows.get(arrow_key, "") if arrow_key else "")
        out.append("| " + " | ".join(str(c) for c in cells) + " |")

    def inflow_cell(s):
        v = s.get("inflow_pct")
        if v is None:
            return "—"
        return f"{v}%" + (" ⚠️" if v > INFLOW_HIGH_PCT else "")

    def velocity_cell(s):
        v = s.get("velocity_per_day")
        return f"{v:.2f}" if v is not None else "—"

    def velocity_hours_cell(s):
        v = s.get("velocity_hours_per_day")
        return f"{v:.1f}" if v is not None else "—"

    def done_cell(s):
        d = s.get("done_count")
        p = s.get("completion_pct")
        if d is None and p is None:
            return "—"
        return f"{d} ({fmt_pct(p)})"

    row("Период", fmt_period)
    row("Рабочих дней", lambda s: fmt_int(s.get("total_work_days")))
    row("Активных задач", lambda s: fmt_int(s.get("active_count")))
    row("Завершено", done_cell, "completion_pct")
    row("Sprint Goal", lambda s: VERDICT_ICON.get(s.get("goal_verdict"), "⚪"))
    row("Velocity", velocity_cell, "velocity_per_day")
    def rollover_cell(s):
        v = s.get("rollover_pct")
        if v is None:
            return "—"
        return f"{v}%" + (" ⚠️" if v >= 25 else "")

    row("Velocity (ч/день)", velocity_hours_cell, "velocity_hours_per_day")
    row("Inflow", inflow_cell, "inflow_pct")
    row("Rollover", rollover_cell, "rollover_pct")
    row("Median Cycle", lambda s: fmt_hours(s.get("cycle_time_median_sec") or 0),
        "cycle_time_median_sec")
    row("P90 Cycle", lambda s: fmt_hours(s.get("cycle_time_p90_sec") or 0),
        "cycle_time_p90_sec")
    def est_cell(s):
        v = s.get("estimation_ratio")
        return f"×{v}" if v is not None else "—"

    row("Факт/оценка", est_cell, "estimation_ratio")
    row("Rework", lambda s: fmt_int(s.get("rework_count")), "rework_count")
    row("KTLO", lambda s: fmt_pct(s.get("ktlo_pct_hours")), "ktlo_pct_hours")
    row("Flow Efficiency", lambda s: fmt_pct(s.get("flow_efficiency_pct")),
        "flow_efficiency_pct")

    return "\n".join(out) + "\n"


def section_3(data):
    sprints = data["sprints"]
    out = ["### 3. Velocity & Predictability", "", "**Velocity по спринтам:**", ""]
    for s in sprints:
        v = s.get("velocity_per_day")
        vh = s.get("velocity_hours_per_day")
        vh_str = f", {vh} ч/день" if vh is not None else ""
        out.append(f"- Sprint {s['number']}: {v if v is not None else '—'} зад/день{vh_str}")
    out.append("")
    avg = data.get("avg_velocity_last3")
    avg_h = data.get("avg_velocity_hours_last3")
    if avg is not None:
        avg_h_str = f" ({avg_h} ч/день)" if avg_h is not None else ""
        out.append(f"**Средняя velocity (последние 3 спринта): {avg} зад/день{avg_h_str}**")
        out.append("")
    out.append("**Predictability (% завершения):**")
    out.append("")
    for s in sprints:
        c = s.get("completion_pct")
        out.append(f"- Sprint {s['number']}: {fmt_pct(c)}")
    return "\n".join(out) + "\n"


# Группировка категорий по префиксу: в старых снапшотах встречаются
# варианты строк («Рутина (обновление библиотек и т п)», «— не задано»)
INFLOW_CAT_GROUPS = [
    (config.jira()["categories"]["goal_kr"], "КР"),
    ("Доработка", "Доработка"),
    ("Рутина", "Рутина"),
    ("Техническое", "Техдолг"),
    ("Поддержка", "Поддержка"),
]


def cat_group(c):
    for prefix, short in INFLOW_CAT_GROUPS:
        if c.startswith(prefix):
            return short
    return "н/з"


def section_4(data):
    sprints = data["sprints"]
    out = ["### 4. Inflow trend", ""]
    for s in sprints:
        v = s.get("inflow_pct")
        n = s.get("inflow_count")
        flag = " ⚠️" if v is not None and v > INFLOW_HIGH_PCT else ""
        out.append(f"- Sprint {s['number']}: {fmt_pct(v)} ({fmt_int(n)} задач){flag}")

    out.append("")
    out.append("**Состав inflow по категориям:**")
    out.append("")
    grouped = {}
    for s in sprints:
        g = {}
        for c, n in (s.get("inflow_categories") or {}).items():
            key = cat_group(c)
            g[key] = g.get(key, 0) + n
        grouped[s["number"]] = g
    order = [short for _, short in INFLOW_CAT_GROUPS] + ["н/з"]
    cols = [c for c in order if any(c in g for g in grouped.values())]
    headers = ["Спринт"] + cols
    out.append("| " + " | ".join(headers) + " |")
    out.append("|" + "---|" * len(headers))
    for s in sprints:
        g = grouped[s["number"]]
        if not g:
            continue
        cells = [f"S{s['number']}"] + [str(g.get(c, "")) for c in cols]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def section_5(data):
    sprints = data["sprints"]
    out = ["### 5. Переходящие задачи (rollover)", "",
           "Доля задач спринта, уже встречавшихся в предыдущих спринтах базы. "
           "Для первого спринта базы не определено.", ""]
    for s in sprints:
        pct = s.get("rollover_pct")
        n = s.get("rollover_count")
        if pct is None:
            out.append(f"- Sprint {s['number']}: —")
        else:
            flag = " ⚠️" if pct >= 25 else ""
            out.append(f"- Sprint {s['number']}: {pct}% ({n} задач){flag}")

    zombies = data.get("zombies") or []
    if zombies:
        out.append("")
        out.append("**Зомби-задачи (3+ спринтов):**")
        out.append("")
        for z in zombies[:10]:
            sp = z["sprints"]
            out.append(f"- {z['key']} - {len(sp)} спринтов "
                       f"(S{sp[0]}-S{sp[-1]})")
        if len(zombies) > 10:
            out.append(f"- _...и ещё {len(zombies) - 10}_")
    return "\n".join(out) + "\n"


def section_6(data):
    trajs = data.get("goal_trajectories") or []
    sprints = data.get("sprints") or []
    last_base = sprints[-1]["number"] if sprints else None
    out = ["### 6. Траектория цели спринта (по дайджестам)", "",
           "По daily-digest снапшотам: в какие дни спринта цель была в статусе "
           "behind и когда вышла. Покрытие только за дни с дайджестами.", ""]
    if not trajs:
        out.append("_Нет daily-digest JSON с данными о целях._")
        return "\n".join(out) + "\n"
    for t in trajs:
        n = t["number"]
        total = t.get("total_days") or "?"
        obs = t["observed_days"]
        active = " (активный, вне базы)" if last_base and n > last_base else ""
        cover = f"наблюдения: дни {obs[0]}-{obs[-1]} из {total}"
        if not t["behind_days"]:
            out.append(f"- Sprint {n}{active}: в behind не был ({cover})")
        elif not t["exited"]:
            out.append(f"- Sprint {n}{active}: 🔴 не вышел из behind "
                       f"(behind на день {t['behind_days'][-1]}; {cover})")
        else:
            half = (t.get("total_days") or 10) / 2
            late = " ⚠️ поздно" if t["exit_day"] > half else ""
            out.append(f"- Sprint {n}{active}: вышел из behind на день "
                       f"{t['exit_day']} из {total}{late} ({cover})")
    return "\n".join(out) + "\n"


def section_7(data):
    sprints = data["sprints"]
    swt = data.get("status_wait_trends") or {}
    out = ["### 7. Время по этапам (медиана по задачам спринта)", ""]
    if not swt:
        out.append("_Нет данных time_in_status_sec в снапшотах._")
        return "\n".join(out) + "\n"
    headers = ["Этап"] + [f"S{s['number']}" for s in sprints] + ["Тренд"]
    out.append("| " + " | ".join(headers) + " |")
    out.append("|" + "---|" * len(headers))
    for st, t in swt.items():
        cells = [st]
        for v in t.get("values") or []:
            cells.append(fmt_hours(v) if v is not None else "—")
        cells.append(t.get("arrow") or "")
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def section_8(data):
    out = ["### 8. По исполнителям (агрегат за все спринты)", "",
           "Каждая задача учитывается один раз - в последнем спринте, где она "
           "была в скоупе (переходящие задачи не задваиваются).", ""]
    stats = data.get("assignee_stats") or {}
    multi = [(k, v) for k, v in stats.items() if v.get("sprints", 0) >= 2]
    if not multi:
        out.append("_Нет исполнителей с участием в 2+ спринтах._")
        return "\n".join(out) + "\n"
    out.append("| Исполнитель | Спринтов | Взял | Закрыл | Rework | Сигнал |")
    out.append("|---|---:|---:|---:|---:|---|")
    for name, v in sorted(multi, key=lambda kv: -kv[1]["rework"]):
        # сигнал: rework >= 3 за <= 5 спринтов = высокая концентрация
        flag = "⚠️" if v["rework"] >= 3 and v["sprints"] <= 5 else ""
        out.append(f"| {name} | {v['sprints']} | {v['taken']} | {v['done']} | "
                   f"{v['rework']} | {flag} |")
    return "\n".join(out) + "\n"


def section_9(data):
    sprints = data["sprints"]
    out = ["### 9. Точность оценок (факт в DEV / оценка)", "",
           "По закрытым задачам с заполненной оценкой и временем в DEV. "
           "×1.0 - попадание в оценку, ×2.0 - факт вдвое больше оценки. "
           "В скобках - число задач в расчёте. Каждая задача учитывается "
           "один раз - в последнем спринте появления.", ""]

    names = set()
    for s in sprints:
        names |= set((s.get("estimation_by_assignee") or {}).keys())
    # только исполнители с данными в 2+ спринтах
    def sprints_with_data(name):
        return sum(1 for s in sprints
                   if name in (s.get("estimation_by_assignee") or {}))
    multi = sorted([n for n in names if sprints_with_data(n) >= 2])
    if not multi:
        out.append("_Нет данных по оценкам (estimate_sec / time_in_dev_sec)._")
        return "\n".join(out) + "\n"

    headers = ["Исполнитель"] + [f"S{s['number']}" for s in sprints] + ["Тренд"]
    out.append("| " + " | ".join(headers) + " |")
    out.append("|" + "---|" * len(headers))

    def ratio_row(label, get_entry):
        cells = [label]
        ratios = []
        for s in sprints:
            e = get_entry(s)
            if e is None:
                cells.append("—")
                ratios.append(None)
            elif isinstance(e, dict):
                cells.append(f"×{e['ratio']} ({e['n']})")
                ratios.append(e["ratio"])
            else:
                cells.append(f"×{e}")
                ratios.append(e)
        cells.append(trend_arrow(ratios))
        out.append("| " + " | ".join(cells) + " |")

    ratio_row("**Команда**", lambda s: s.get("estimation_ratio"))
    for name in multi:
        ratio_row(name, lambda s, n=name: (s.get("estimation_by_assignee") or {}).get(n))
    return "\n".join(out) + "\n"


def section_10(data):
    sprints = data["sprints"]
    out = ["### 10. Rework trend", ""]
    for s in sprints:
        n = s.get("rework_count")
        out.append(f"- Sprint {s['number']}: {fmt_int(n)} задач с возвратами")
    return "\n".join(out) + "\n"


def section_11(data):
    avg_v = data.get("avg_velocity_last3")
    avg_vh = data.get("avg_velocity_hours_last3")
    avg_d = data.get("avg_work_days")
    cap = data.get("capacity_recommendation")
    cap_h = data.get("capacity_hours_recommendation")
    out = ["### 11. 💡 Рекомендация на следующий спринт", ""]
    if not cap or not avg_v or not avg_d:
        out.append("_Недостаточно данных для расчёта (нужны velocity и рабочие дни)._")
        return "\n".join(out) + "\n"
    if cap_h:
        out.append(f"**Рекомендуемый объём:** ~{cap_h} часов оценки (~{cap} задач)")
        out.append("")
        out.append(f"Расчёт: {avg_vh} ч/день × {avg_d} рабочих дней = {cap_h} часов; "
                   f"в задачах: {avg_v} зад/день × {avg_d} = {cap}")
        out.append("")
        out.append("_Часы надёжнее задач: рост числа задач при том же объёме часов - "
                   "признак измельчания, а не ускорения._")
    else:
        out.append(f"**Рекомендуемый объём:** ~{cap} задач")
        out.append("")
        out.append(f"Расчёт: средняя velocity {avg_v} зад/день × {avg_d} рабочих дней = {cap} задач")

    sprints = data["sprints"]
    last3 = [s.get("inflow_pct") or 0 for s in sprints[-3:]]
    if last3:
        avg_inflow = sum(last3) / len(last3)
        if avg_inflow > INFLOW_HIGH_PCT:
            buffer = (f"~{round(cap_h * 0.15)} часов" if cap_h
                      else f"~{round(cap * 0.15)} задач")
            out.append("")
            out.append(f"⚠️ Inflow в последних спринтах в среднем {avg_inflow:.0f}% "
                       f"(>{INFLOW_HIGH_PCT}%). Стоит зарезервировать {buffer} (~15%) "
                       "на неожиданное.")
    return "\n".join(out) + "\n"


def section_12(data):
    out = ["### 12. 🔍 Ключевые наблюдения", ""]
    insights = data.get("insights") or []
    if not insights:
        out.append("_Существенных трендовых сигналов нет._")
    else:
        for i in insights:
            icon = LEVEL_ICON.get(i.get("level"), "•")
            out.append(f"- {icon} {i['text']}")
    return "\n".join(out) + "\n"


def footer(data):
    sprints = data.get("sprints") or []
    today = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
    if sprints:
        rng = f"Sprint {sprints[0]['number']} - Sprint {sprints[-1]['number']}"
    else:
        rng = "—"
    return f"*Сгенерировано: {today} МСК | Спринтов в базе: {len(sprints)} ({rng})*\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/trends_data.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    with open(args.data) as f:
        data = json.load(f)

    if args.out:
        out_md = args.out
    else:
        today = datetime.now(TZ).strftime("%Y-%m-%d")
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out_dir = os.path.join(project_root, "output", "velocity-trends")
        os.makedirs(out_dir, exist_ok=True)
        out_md = os.path.join(out_dir, f"trends-{today}.md")

    sections = [
        section_1(data),
        section_2(data),
        section_3(data),
        section_4(data),
        section_5(data),
        section_6(data),
        section_7(data),
        section_8(data),
        section_9(data),
        section_10(data),
        section_11(data),
        section_12(data),
    ]
    body = "\n---\n\n".join(s.rstrip() + "\n" for s in sections)
    body += "\n---\n\n" + footer(data)

    with open(out_md, "w") as f:
        f.write(body)

    print(f"Wrote {out_md} ({len(body)} bytes)")
    print(f"Insights: {len(data.get('insights') or [])}")
    cap = data.get("capacity_recommendation")
    cap_h = data.get("capacity_hours_recommendation")
    if cap:
        extra = f" (~{cap_h} часов)" if cap_h else ""
        print(f"Capacity recommendation: ~{cap} задач{extra}")


if __name__ == "__main__":
    main()
