#!/usr/bin/env python3
"""
review_render.py - рендер sprint-review отчёта из /tmp/sprint_data.json.

Вход:
  --data PATH        sprint_data.json от review_process.py (default /tmp/sprint_data.json)
  --out PATH         путь к .md (default output/sprint-review/sprint{N}.md)

Выход:
  output/sprint-review/sprint{N}.md   - человекочитаемый отчёт
  output/sprint-review/sprint{N}.json - копия sprint_data.json (для vs N-1 в следующем спринте)

Секции 1-16 рендерятся детерминированно из sprint_data.json.
Секция 17 (Scrum Master Summary) - шаблон с маркерами для главного агента;
он читает только эту секцию и дописывает 3-5 предложений нарратива.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402

# Пороги отчёта (источник правды; SKILL.md не повторяет)
KTLO_HIGH_PCT = 20
GOAL_KR_LOW_PCT = 30
NA_HIGH_PCT = 20
INFLOW_HIGH_PCT = 20
RUSH_END_PCT = 65
EFF_LOW_PCT = 15
EFF_GOOD_PCT = 40
BOTTLENECK_HOURS = 18  # 2 рабочих дня
ESTIMATE_TOL_PCT = 20
ESTIMATE_OUTLIER_PCT = 50


def link(issue):
    summary = issue.get("summary") or ""
    if len(summary) > 60:
        summary = summary[:57].rstrip() + "..."
    return f"[{issue['key']}: {summary}]({config.browse_url(issue['key'])})"


def link_key(key, issues_by_key):
    issue = issues_by_key.get(key)
    if issue:
        return link(issue)
    return f"[{key}]({config.browse_url(key)})"


def fmt_hours(sec):
    if not sec or sec <= 0:
        return "—"
    h = sec / 3600
    if h < 24:
        return f"{h:.1f}ч"
    d = int(h // 9)
    rest = h - d * 9
    if rest < 0.5:
        return f"{d}д"
    return f"{d}д {rest:.0f}ч"


def fmt_pp(curr, prev):
    if prev is None:
        return ""
    diff = curr - prev
    if abs(diff) < 0.1:
        return "= 0 пп"
    sign = "+" if diff > 0 else ""
    return f"{sign}{diff:.1f} пп"


def fmt_n(curr, prev):
    if prev is None:
        return ""
    diff = curr - prev
    if diff == 0:
        return "= 0"
    sign = "+" if diff > 0 else ""
    if isinstance(diff, float):
        return f"{sign}{diff:.1f}"
    return f"{sign}{diff}"


def get_prev(prev, *path, default=None):
    cur = prev
    for p in path:
        if cur is None:
            return default
        if isinstance(cur, dict):
            cur = cur.get(p)
        else:
            return default
    return cur if cur is not None else default


def section_1(sprint):
    return (
        f"# Sprint Review - {sprint['name']}\n"
        f"{sprint['start_date']} - {sprint['end_date']}\n"
    )


def section_2(data, issues_by_key):
    sprint = data["sprint"]
    goal_text = sprint.get("goal_text") or ""
    goal_issues = [i for i in data["issues"]
                   if not i["is_pre_done"] and i["is_goal"]]
    goal_total = len(goal_issues)
    goal_done = sum(1 for i in goal_issues if i["is_done"])

    lines = ["## Sprint Goal"]
    if not goal_text.strip():
        lines.append("_Цель спринта не была сформулирована._")
        return "\n".join(lines) + "\n"
    for line in goal_text.strip().splitlines():
        lines.append(f"> {line}")
    lines.append("")

    if goal_total == 0:
        lines.append("_Задач с label `goal` не найдено - вердикт по цели невозможен._")
    elif goal_done == goal_total:
        lines.append(f"✅ ДОСТИГНУТА - все {goal_total} goal-задач завершены")
    elif goal_done == 0:
        unfinished = [i for i in goal_issues if not i["is_done"]]
        examples = ", ".join(f"{link(i)} в статусе {i['status']}" for i in unfinished[:2])
        lines.append(f"🔴 НЕ ДОСТИГНУТА - {goal_total - goal_done} из {goal_total} goal-задач не закрыты ({examples})")
    else:
        pct = round(goal_done / goal_total * 100)
        lines.append(f"🟡 ЧАСТИЧНО - {goal_done} из {goal_total} goal-задач завершены ({pct}%)")
    return "\n".join(lines) + "\n"


def section_3(data, prev):
    a = data["aggregates"]
    rows = [
        ("Всего активных задач", a["active_count"], fmt_n(a["active_count"], get_prev(prev, "active_count"))),
        ("Завершено", f"{a['done_count']} ({a['completion_pct']}%)",
         fmt_pp(a["completion_pct"], get_prev(prev, "completion_pct"))),
        ("В работе", a["in_progress_count"], ""),
        ("Не начато", a["idle_count"], ""),
        ("Отменено", a["cancelled_count"], ""),
        ("Inflow (добавлено после старта)",
         f"{a['inflow_count']} ({a['inflow_pct']}%)" + (" ⚠️" if a["inflow_pct"] > INFLOW_HIGH_PCT else ""),
         fmt_pp(a["inflow_pct"], get_prev(prev, "inflow_pct"))),
        ("Outflow (убрано из спринта)", a["outflow_count"], ""),
        ("Velocity (задач/раб. день)", f"{a['velocity_per_day']:.2f}",
         fmt_n(a["velocity_per_day"], get_prev(prev, "velocity_per_day"))),
        ("KTLO %", f"{a['ktlo_pct_hours']}%" + (" ⚠️" if a["ktlo_pct_hours"] > KTLO_HIGH_PCT else ""),
         fmt_pp(a["ktlo_pct_hours"], get_prev(prev, "ktlo_pct_hours"))),
        ("Rework (задач с возвратами)", a["rework_count"],
         fmt_n(a["rework_count"], get_prev(prev, "rework_count"))),
        ("Median cycle time", fmt_hours(a["cycle_time"]["median"]), ""),
    ]
    out = ["### 3. Общая сводка", "", "| Метрика | Спринт | vs N-1 |", "|---|---|---|"]
    for label, val, diff in rows:
        out.append(f"| {label} | {val} | {diff} |")

    out.append("")
    out.append(f"**Разбивка по категориям** (`{config.field('category')}`):")
    out.append("")
    out.append("| Категория | Кол-во | % задач | Часы | % часов | Завершено |")
    out.append("|---|---:|---:|---:|---:|---:|")
    for c in a["categories"]:
        out.append(
            f"| {c['name']} | {c['count']} | {c['pct_count']}% | {c['hours']}ч | "
            f"{c['pct_hours']}% | {c['done']} ({c['done_pct']}%) |"
        )
    flags = []
    if a["ktlo_pct_hours"] > KTLO_HIGH_PCT:
        flags.append(f"⚠️ KTLO > {KTLO_HIGH_PCT}% по часам - не-goal работа съедает спринт")
    if a["goal_kr_pct_hours"] < GOAL_KR_LOW_PCT and a["goal_kr_pct_hours"] > 0:
        flags.append(f"⚠️ Цель KR < {GOAL_KR_LOW_PCT}% по часам - спринт «размазан»")
    if a["na_pct_count"] > NA_HIGH_PCT:
        flags.append(f"⚠️ «— не задано» > {NA_HIGH_PCT}% задач - категоризация не заполняется")
    if flags:
        out.append("")
        for f in flags:
            out.append(f"- {f}")
    return "\n".join(out) + "\n"


def section_4(data):
    a = data["aggregates"]
    total = a["active_count"] - a["cancelled_count"]
    out = ["### 4. Распределение по статусам", "", "| Статус | Кол-во | % от активных |", "|---|---:|---:|"]
    for status, n in sorted(a["status_distribution"].items(), key=lambda x: -x[1]):
        pct = round(n / max(total, 1) * 100, 1)
        out.append(f"| {status} | {n} | {pct}% |")
    return "\n".join(out) + "\n"


def section_5(data, prev):
    a = data["aggregates"]
    sprint = data["sprint"]
    total_h = a["total_hours_estimate"]
    done_h = a["done_hours_estimate"]
    completion_h = round(done_h / max(total_h, 1) * 100, 1) if total_h else 0

    # Velocity по стартовому коммиту: исключаем inflow
    start_done = sum(1 for i in data["issues"]
                     if not i["is_pre_done"] and not i["is_inflow"] and i["is_done"])
    start_total = sum(1 for i in data["issues"]
                      if not i["is_pre_done"] and not i["is_inflow"])
    vel_start = round(start_done / max(sprint["total_work_days"], 1), 2)

    bd = a["burndown"]
    bd_total = bd["first_half_done"] + bd["second_half_done"]
    first_pct = round(bd["first_half_done"] / max(bd_total, 1) * 100)
    second_pct = round(bd["second_half_done"] / max(bd_total, 1) * 100)

    out = [
        "### 5. Velocity и burndown shape",
        "",
        f"- Запланировано часов: **{total_h}ч** (по estimate активных задач)",
        f"- Завершено часов: **{done_h}ч** ({completion_h}% от запланированного)",
        f"- Velocity (всё, включая inflow): **{a['velocity_per_day']:.2f}** задач/раб. день",
        f"- Velocity (по стартовому коммиту): **{vel_start:.2f}** задач/раб. день",
        "",
        "**Burndown shape:**",
        "",
        f"- Первая половина спринта: {bd['first_half_done']} задач ({first_pct}%)",
        f"- Вторая половина спринта: {bd['second_half_done']} задач ({second_pct}%)",
    ]
    if second_pct > RUSH_END_PCT and bd_total > 0:
        out.append("")
        out.append(f"⚠️ Паттерн «rush в конце» - >{RUSH_END_PCT}% задач закрылось во второй половине. "
                   "Риск: одна задержка срывает цель. Рекомендация: дробить задачи крупнее 1 дня.")
    return "\n".join(out) + "\n"


def section_6(data):
    inflow = [i for i in data["issues"] if not i["is_pre_done"] and i["is_inflow"]]
    out = ["### 6. Scope change"]
    if not inflow:
        out.append("")
        out.append("_Задач добавленных после старта спринта не было._")
        return "\n".join(out) + "\n"
    total_h = sum(i["estimate_sec"] / 3600 for i in inflow)
    out.append("")
    out.append(f"Добавлено после старта: **{len(inflow)}** задач, суммарно **{total_h:.1f}ч** estimate.")
    out.append("")
    out.append("| Задача | Status | Estimate | Goal? |")
    out.append("|---|---|---:|:---:|")
    for i in inflow:
        out.append(f"| {link(i)} | {i['status']} | {fmt_hours(i['estimate_sec'])} | "
                   f"{'✅' if i['is_goal'] else '—'} |")
    return "\n".join(out) + "\n"


def section_7(data):
    """Flow / bottlenecks + flow efficiency.

    Медиана времени в каждом статусе по завершённым задачам.
    """
    a = data["aggregates"]
    done = [i for i in data["issues"] if not i["is_pre_done"] and i["is_done"]]
    statuses = config.status_list("dev", "code_review", "ready_to_test", "test", "ready_to_prod")
    by_status = {}
    for s in statuses:
        vals = [i["time_in_status_sec"].get(s, 0) for i in done
                if i["time_in_status_sec"].get(s, 0) > 0]
        if vals:
            import statistics
            by_status[s] = int(statistics.median(vals))

    out = ["### 7. Flow / Bottlenecks", "", "| Статус | Медиана | Флаг |", "|---|---:|:---:|"]
    threshold_sec = BOTTLENECK_HOURS * 3600
    bottlenecks = []
    for s, med in by_status.items():
        flag = "🔴" if med > threshold_sec else ""
        out.append(f"| {s} | {fmt_hours(med)} | {flag} |")
        if med > threshold_sec:
            bottlenecks.append(s)

    if bottlenecks:
        out.append("")
        out.append("**Аутлайеры:**")
        for s in bottlenecks:
            outliers = sorted(
                [i for i in done if i["time_in_status_sec"].get(s, 0) > threshold_sec],
                key=lambda x: -x["time_in_status_sec"][s]
            )[:5]
            if outliers:
                items = ", ".join(f"{link(i)} ({fmt_hours(i['time_in_status_sec'][s])})"
                                  for i in outliers)
                out.append(f"- **{s}**: {items}")

    out.append("")
    out.append(f"**Flow Efficiency: {a['flow_efficiency_pct']}%**")
    fe = a["flow_efficiency_pct"]
    if fe >= EFF_GOOD_PCT:
        out.append("- ✅ Отличный поток, мало очередей")
    elif fe >= EFF_LOW_PCT:
        out.append("- 🟡 В норме")
    elif fe > 0:
        out.append("- ⚠️ Задачи большую часть времени ждут, не обрабатываются. Ищи очереди в статусах выше.")
    return "\n".join(out) + "\n"


def section_8(data, issues_by_key):
    blocked = [i for i in data["issues"]
               if not i["is_pre_done"] and i["issuelinks_blocked_by"]]
    out = ["### 8. Блокеры"]
    if not blocked:
        out.append("")
        out.append("_Заблокированных задач в спринте не было._")
        return "\n".join(out) + "\n"
    total_sec = sum(i["blocked_work_sec"] for i in blocked)
    goal_blocked = sum(1 for i in blocked if i["is_goal"])
    out.append("")
    out.append(f"Задач с блокерами: **{len(blocked)}** (из них goal: {goal_blocked})  ")
    out.append(f"Суммарное время блокировки: **{fmt_hours(total_sec)}** (рабочих)")
    out.append("")
    out.append("| Задача | Блокер | Время блокировки | Goal? |")
    out.append("|---|---|---:|:---:|")
    for i in blocked:
        for b in i["issuelinks_blocked_by"]:
            blocker_l = link_key(b["key"], issues_by_key)
            out.append(f"| {link(i)} | {blocker_l} | {fmt_hours(i['blocked_work_sec'])} | "
                       f"{'✅' if i['is_goal'] else '—'} |")
    return "\n".join(out) + "\n"


def section_9(data):
    a = data["aggregates"]["cycle_time"]
    out = [
        "### 9. Cycle Time",
        "",
        "По задачам, прошедшим через DEV → Done (рабочие часы).",
        "",
        f"- Медиана: **{fmt_hours(a['median'])}**",
        f"- P75: **{fmt_hours(a['p75'])}**",
        f"- P90: **{fmt_hours(a['p90'])}**",
    ]
    return "\n".join(out) + "\n"


def section_10(data):
    """Точность оценок."""
    issues = [i for i in data["issues"]
              if not i["is_pre_done"] and i["estimate_sec"] > 0]
    tight = 0
    over = 0
    under = 0
    outliers = []
    for i in issues:
        actual = i["time_in_dev_sec"] or i["time_spent_sec"]
        if actual <= 0:
            continue
        delta_pct = (actual - i["estimate_sec"]) / i["estimate_sec"] * 100
        if abs(delta_pct) <= ESTIMATE_TOL_PCT:
            tight += 1
        elif delta_pct > 0:
            under += 1  # факт > оценки = занижено
        else:
            over += 1
        if abs(delta_pct) > ESTIMATE_OUTLIER_PCT:
            outliers.append((i, delta_pct, actual))

    out = ["### 10. Точность оценок", ""]
    total_compared = tight + over + under
    if total_compared == 0:
        out.append("_Недостаточно данных для сравнения (нужен estimate + время в DEV)._")
        return "\n".join(out) + "\n"
    out.append(f"Сравнено задач: **{total_compared}**  ")
    out.append(f"- Точно (±{ESTIMATE_TOL_PCT}%): {tight}")
    out.append(f"- Занижено (факт > оценки): {under}")
    out.append(f"- Завышено: {over}")
    out.append("")
    out.append(
        "> ⚠️ Фактическое время считается по changelog (рабочие часы в DEV за всю историю задачи). "
        "Для задач, начатых до спринта, может быть сильно завышено - помечай отдельно от реалистичных перерасходов."
    )
    if outliers:
        out.append("")
        out.append(f"**Аутлайеры (отклонение > {ESTIMATE_OUTLIER_PCT}%):**")
        out.append("")
        out.append("| Задача | Оценка | Факт | Отклонение |")
        out.append("|---|---:|---:|---:|")
        for i, delta, actual in sorted(outliers, key=lambda x: -abs(x[1]))[:15]:
            sign = "+" if delta > 0 else ""
            out.append(f"| {link(i)} | {fmt_hours(i['estimate_sec'])} | {fmt_hours(actual)} | {sign}{delta:.0f}% |")
    return "\n".join(out) + "\n"


def section_11(data):
    rework = [i for i in data["issues"]
              if not i["is_pre_done"] and i["returns"] > 0]
    out = ["### 11. Качество (Rework)"]
    if not rework:
        out.append("")
        out.append("_Возвратов не было._")
        return "\n".join(out) + "\n"
    out.append("")
    out.append(f"Задач с возвратами: **{len(rework)}**")
    out.append("")
    out.append("| Задача | Возвратов | Status | Исполнитель |")
    out.append("|---|---:|---|---|")
    for i in sorted(rework, key=lambda x: -x["returns"]):
        out.append(f"| {link(i)} | {i['returns']} | {i['status']} | {i['assignee'] or '—'} |")
    return "\n".join(out) + "\n"


def section_12(data, prev):
    out = ["### 12. Разбивка по платформам", "", "| Stack | Кол-во | Завершено | Rework | Медиана cycle |",
           "|---|---:|---:|---:|---:|"]
    for s in data["aggregates"]["by_stack"]:
        out.append(f"| {s['stack']} | {s['count']} | {s['done']} | {s['rework']} | "
                   f"{fmt_hours(s['median_cycle_sec'])} |")
    return "\n".join(out) + "\n"


def section_13(data):
    out = ["### 13. Разбивка по исполнителям", "",
           "| Исполнитель | Взял | Завершил | В работе | Rework | Avg estimate |",
           "|---|---:|---:|---:|---:|---:|"]
    for a in data["aggregates"]["by_assignee"]:
        out.append(f"| {a['name']} | {a['taken']} | {a['done']} | {a['in_progress']} | "
                   f"{a['rework']} | {fmt_hours(a['avg_estimate_sec'])} |")
    return "\n".join(out) + "\n"


def section_14(data):
    from datetime import datetime as _dt
    from datetime import timedelta as _td
    goal_issues = [i for i in data["issues"]
                   if not i["is_pre_done"] and i["is_goal"]]
    out = ["### 14. Goal-задачи"]
    if not goal_issues:
        out.append("")
        out.append("_Задач с label `goal` нет._")
        return "\n".join(out) + "\n"
    out.append("")
    out.append("| Задача | Status | Cycle | Rework | Флаги |")
    out.append("|---|---|---:|---:|---|")
    end_date = data["sprint"]["end_date"]
    late_threshold = None
    if end_date:
        late_threshold = _dt.fromisoformat(end_date) - _td(days=3)
    for i in goal_issues:
        flags = []
        if i["returns"] > 0:
            flags.append("🔁")
        # late start: первый переход в DEV позже чем за 3 дня до конца
        first_dev = None
        for t in i["transitions"]:
            if t["to"] == "DEV":
                first_dev = t["at"]
                break
        if first_dev and late_threshold:
            try:
                fd = _dt.fromisoformat(first_dev.replace("Z", "+00:00"))
                if fd.replace(tzinfo=None) > late_threshold:
                    flags.append("🔴 Поздний старт")
            except Exception:
                pass
        out.append(
            f"| {link(i)} | {i['status']} | {fmt_hours(i['cycle_time_sec'])} | "
            f"{i['returns']} | {' '.join(flags) or '—'} |"
        )
    return "\n".join(out) + "\n"


def section_15(data):
    ktlo = [i for i in data["issues"]
            if not i["is_pre_done"] and i.get("is_ktlo")]
    a = data["aggregates"]
    out = ["### 15. KTLO-анализ", ""]
    if not ktlo:
        out.append("_KTLO-задач не было._")
        return "\n".join(out) + "\n"
    flag = " ⚠️" if a["ktlo_pct_hours"] > KTLO_HIGH_PCT else ""
    out.append(f"Задач: **{len(ktlo)}** ({a['ktlo_pct_hours']}% по часам){flag}")
    out.append("")
    out.append("| Задача | Категория | Estimate | Status |")
    out.append("|---|---|---:|---|")
    for i in sorted(ktlo, key=lambda x: -x["estimate_sec"]):
        out.append(f"| {link(i)} | {i['category']} | {fmt_hours(i['estimate_sec'])} | {i['status']} |")
    return "\n".join(out) + "\n"


def section_16(data):
    """Незакрытые задачи + рекомендация SM."""
    DONE_LIKE = config.done_statuses() | {config.jira()["statuses"]["cancelled"]}
    issues = [i for i in data["issues"]
              if not i["is_pre_done"]
              and i["status"] not in DONE_LIKE
              and not i["is_done"]]
    out = ["### 16. Незакрытые задачи"]
    if not issues:
        out.append("")
        out.append("_Все задачи спринта закрыты._")
        return "\n".join(out) + "\n"
    out.append("")
    out.append("| Задача | Status | Исполнитель | Estimate | Рекомендация |")
    out.append("|---|---|---|---:|---|")

    IDLE = config.statuses("idle")
    for i in sorted(issues, key=lambda x: (not x["is_goal"], x["status"])):
        actual = i["time_in_dev_sec"] or i["time_spent_sec"]
        over_100 = (i["estimate_sec"] > 0 and actual > 0
                    and (actual - i["estimate_sec"]) / i["estimate_sec"] > 1.0)
        if over_100:
            rec = "→ Переоценить (перерасход >100%)"
        elif i["status"] in IDLE:
            if i["is_goal"]:
                rec = "→ Перенести как приоритет"
            elif i["is_inflow"]:
                rec = "→ Рассмотреть выброс (inflow, не goal)"
            else:
                rec = "→ Вынести: не начата, не goal"
        else:
            rec = "→ Перенести: в активной работе"
        out.append(
            f"| {link(i)} | {i['status']} | {i['assignee'] or '—'} | "
            f"{fmt_hours(i['estimate_sec'])} | {rec} |"
        )
    return "\n".join(out) + "\n"


def section_17_template(data):
    """Шаблон с маркерами - главный агент дописывает нарратив."""
    a = data["aggregates"]
    verdict_map = {
        "achieved": "✅ Sprint Goal достигнут",
        "partial": "🟡 Sprint Goal достигнут частично",
        "failed": "🔴 Sprint Goal провален",
        "no_goal": "⚪ Цель не размечена",
    }
    verdict = verdict_map.get(data.get("goal_verdict", "no_goal"), "⚪")

    flags = []
    if a["ktlo_pct_hours"] > KTLO_HIGH_PCT:
        flags.append(f"KTLO {a['ktlo_pct_hours']}% часов")
    if a["inflow_pct"] > INFLOW_HIGH_PCT:
        flags.append(f"inflow {a['inflow_pct']}%")
    if a["rework_count"] > 0:
        flags.append(f"rework на {a['rework_count']} задачах")
    if a["flow_efficiency_pct"] and a["flow_efficiency_pct"] < EFF_LOW_PCT:
        flags.append(f"flow efficiency {a['flow_efficiency_pct']}%")

    bd = a["burndown"]
    bd_total = bd["first_half_done"] + bd["second_half_done"]
    second_pct = round(bd["second_half_done"] / max(bd_total, 1) * 100)
    if second_pct > RUSH_END_PCT and bd_total > 0:
        flags.append(f"{second_pct}% закрытий во второй половине")

    out = [
        "### 17. Scrum Master Summary",
        "",
        f"**Итог:** {verdict}. Завершено {a['done_count']}/{a['active_count']} задач "
        f"({a['completion_pct']}%), velocity {a['velocity_per_day']:.2f}/день.",
        "",
        f"**Сигналы:** {('; '.join(flags)) if flags else 'без существенных отклонений.'}",
        "",
        "**Нарратив SM:** <!-- AGENT_NARRATIVE_HERE -->",
        "",
        "<!-- ^^^ Главный агент: замени этот маркер на 3-5 предложений: что пошло хорошо, "
        "главный риск/проблема, рекомендация на следующий спринт. Опирайся на цифры выше "
        "и данные секций 1-16. Маркер AGENT_NARRATIVE_HERE убери. -->",
    ]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/sprint_data.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    with open(args.data) as f:
        data = json.load(f)

    sprint = data["sprint"]
    prev = data.get("prev_sprint_metrics")
    issues_by_key = {i["key"]: i for i in data["issues"]}

    if args.out:
        out_md = args.out
    else:
        n = sprint.get("number") or "X"
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out_dir = os.path.join(project_root, "output", "sprint-review")
        os.makedirs(out_dir, exist_ok=True)
        out_md = os.path.join(out_dir, f"sprint{n}.md")
    out_json = out_md.replace(".md", ".json")

    sections = [
        section_1(sprint),
        section_2(data, issues_by_key),
        section_3(data, prev),
        section_4(data),
        section_5(data, prev),
        section_6(data),
        section_7(data),
        section_8(data, issues_by_key),
        section_9(data),
        section_10(data),
        section_11(data),
        section_12(data, prev),
        section_13(data),
        section_14(data),
        section_15(data),
        section_16(data),
        section_17_template(data),
    ]

    body = "\n---\n\n".join(s.rstrip() + "\n" for s in sections)

    with open(out_md, "w") as f:
        f.write(body)
    with open(out_json, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)

    a = data["aggregates"]
    print(f"Wrote {out_md} ({len(body)} bytes)")
    print(f"Wrote {out_json}")
    print(f"Sprint {sprint['name']}: goal {data['goal_done']}/{data['goal_total']} ({data['goal_verdict']}), "
          f"done {a['done_count']}/{a['active_count']} ({a['completion_pct']}%), "
          f"velocity {a['velocity_per_day']:.2f}/day")
    print("Section 17 contains marker AGENT_NARRATIVE_HERE - main agent should replace it.")


if __name__ == "__main__":
    main()
