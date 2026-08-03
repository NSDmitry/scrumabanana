#!/usr/bin/env python3
"""
retro_render.py - рендер retro-отчёта из /tmp/retro_data.json.

Вход:
  --data PATH        retro_data.json от retro_process.py (default /tmp/retro_data.json)
  --out PATH         путь к .md (default output/sprint-retro/retro{N}.md)

Секции 1-5 + 9 рендерятся детерминированно.
Секции 6 (паттерны), 7 (предложения), 8 (вопросы) содержат маркеры
<!-- AGENT_*_HERE --> - главный агент заполняет их по ретро-нарративу.
"""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from jira_time import TZ  # noqa: E402
from review_render import (  # noqa: E402
    EFF_GOOD_PCT,
    EFF_LOW_PCT,
    INFLOW_HIGH_PCT,
    KTLO_HIGH_PCT,
    fmt_hours,
)

VERDICT_ICON = {
    "achieved": "✅",
    "partial": "🟡",
    "failed": "🔴",
    "no_goal": "⚪",
}


def link_key(key):
    return f"[{key}]({config.browse_url(key)})"


def section_1(sprint):
    return (
        f"# Ретроспектива - {sprint['name']}\n"
        f"{sprint['start_date']} - {sprint['end_date']}\n"
    )


def section_2(data):
    m = data["metrics"]
    v = VERDICT_ICON.get(m["goal_verdict"], "⚪")
    return (
        "## Итог спринта\n\n"
        f"Sprint Goal: {v} | "
        f"Завершено (от стартового коммита): {m['start_done']}/{m['start_commit']} "
        f"({m['completion_pct']}%) | "
        f"Velocity: {m['velocity_per_day_start']:.2f} зад/день | "
        f"Незакрытых из стартовых: {len(m['unfinished_start_keys'])}\n"
    )


def section_3(data):
    m = data["metrics"]
    inflow_signal = "✅" if m["inflow_pct"] <= INFLOW_HIGH_PCT else "⚠️"
    fe = m["flow_efficiency_pct"]
    if fe >= EFF_GOOD_PCT:
        fe_signal = "✅"
    elif fe >= EFF_LOW_PCT:
        fe_signal = "⚠️"
    elif fe > 0:
        fe_signal = "🔴"
    else:
        fe_signal = "—"
    rework_signal = "✅" if m["rework_count"] == 0 else "⚠️"
    ktlo_signal = "✅" if m["ktlo_pct_hours"] <= KTLO_HIGH_PCT else "⚠️"

    rows = [
        ("Завершено (от стартового коммита)",
         f"{m['start_done']}/{m['start_commit']} ({m['completion_pct']}%)", "—"),
        ("Без Cancelled",
         f"{m['start_done']}/{max(m['start_commit'] - m['start_cancelled'], 0)} "
         f"({m['completion_no_cancel_pct']}%)", "—"),
        ("Sprint Goal", VERDICT_ICON.get(m["goal_verdict"], "⚪"), "—"),
        ("Velocity (по стартовому коммиту)", f"{m['velocity_per_day_start']:.2f} зад/день", "—"),
        ("Velocity (всё вкл. inflow)", f"{m['velocity_per_day_all']:.2f} зад/день", "—"),
        ("Inflow", f"{m['inflow_count']} ({m['inflow_pct']}%)", inflow_signal),
        ("Inflow закрыто", f"{m['inflow_done']}/{m['inflow_count']}", "—"),
        ("Outflow (убрано после старта)", m.get("outflow_count", 0), "—"),
        ("Median Cycle Time", fmt_hours(m["cycle_time_median_sec"]), "—"),
        ("Flow Efficiency", f"{fe}%", fe_signal),
        ("Rework", f"{m['rework_count']} задач", rework_signal),
        ("KTLO", f"{m['ktlo_pct_hours']}%", ktlo_signal),
        ("Незакрытые из стартового коммита", len(m["unfinished_start_keys"]), "—"),
        ("Незакрытые из inflow", len(m["unfinished_inflow_keys"]), "—"),
    ]
    out = ["### 3. Ключевые метрики", "", "| Метрика | Значение | Сигнал |", "|---|---|---|"]
    for label, val, sig in rows:
        out.append(f"| {label} | {val} | {sig} |")
    if m.get("source") == "inflow_detection":
        out.append("")
        out.append("> ⚠️ Стартовый скоуп определён по inflow-detection (нет daily_digest "
                   "snapshot на дату старта). Trust-метрика приближённая.")
    return "\n".join(out) + "\n"


def section_4(data):
    out = ["### 4. ✅ Что пошло хорошо", ""]
    positives = data.get("positives") or []
    if not positives:
        out.append("_Достаточных позитивных сигналов в данных нет._")
    else:
        for p in positives:
            out.append(f"- ✅ {p['text']}")
    return "\n".join(out) + "\n"


def section_5(data):
    out = ["### 5. ⚠️ Что пошло не так", ""]
    concerns = data.get("concerns") or []
    if not concerns:
        out.append("_Существенных проблем по порогам не обнаружено._")
    else:
        for c in concerns:
            icon = "🔴" if c.get("level") == "red" else "⚠️"
            line = f"- {icon} {c['text']}"
            ex = c.get("examples") or []
            if ex:
                line += " (" + ", ".join(link_key(k) for k in ex) + ")"
            out.append(line)
    return "\n".join(out) + "\n"


def section_6_template():
    return (
        "### 6. 🔍 Системные паттерны\n"
        "\n"
        "<!-- AGENT_PATTERNS_HERE -->\n"
        "\n"
        "<!-- Главный агент: на основе секций 3-5 и /tmp/retro_data.json + sprint{N}.json\n"
        "     от sprint-review выяви 2-4 паттерна. Каждый по формату:\n"
        "\n"
        "**Паттерн: [название]**\n"
        "Наблюдение: [факт с цифрами и примерами задач]\n"
        "Возможная причина: [гипотеза]\n"
        "Вопрос команде: [конкретный вопрос для обсуждения]\n"
        "\n"
        "     Только реально прослеживающиеся в данных паттерны - не выдумывай.\n"
        "     Маркер AGENT_PATTERNS_HERE убери. -->\n"
    )


def section_7_template():
    return (
        "### 7. 💡 Предложения на следующий спринт\n"
        "\n"
        "<!-- AGENT_PROPOSALS_HERE -->\n"
        "\n"
        "<!-- Главный агент: 3-5 конкретных действий, каждое вытекает из паттернов выше.\n"
        "     Формат: «→ [Что сделать] - [какую проблему решает / ожидаемый эффект]».\n"
        "     Маркер AGENT_PROPOSALS_HERE убери. -->\n"
    )


def section_8_template():
    return (
        "### 8. ❓ Вопросы для обсуждения\n"
        "\n"
        "<!-- AGENT_QUESTIONS_HERE -->\n"
        "\n"
        "<!-- Главный агент: конкретные вопросы по паттернам этого спринта (не шаблоны).\n"
        "     Формат - маркированный список «• Вопрос?».\n"
        "     Маркер AGENT_QUESTIONS_HERE убери. -->\n"
    )


def section_9():
    return (
        "### 9. 📝 Action Items\n"
        "\n"
        "| # | Действие | Ответственный | Срок |\n"
        "|---|---|---|---|\n"
        "| 1 | | | |\n"
        "| 2 | | | |\n"
        "| 3 | | | |\n"
        "\n"
        "*Заполняется командой на ретроспективе.*\n"
    )


def footer(sprint):
    now = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
    return f"*Сгенерировано: {now} МСК | Sprint: {sprint['name']}*\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/retro_data.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    with open(args.data) as f:
        data = json.load(f)

    sprint = data["sprint"]

    if args.out:
        out_md = args.out
    else:
        n = sprint.get("number") or "X"
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out_dir = os.path.join(project_root, "output", "sprint-retro")
        os.makedirs(out_dir, exist_ok=True)
        out_md = os.path.join(out_dir, f"retro{n}.md")

    sections = [
        section_1(sprint),
        section_2(data),
        section_3(data),
        section_4(data),
        section_5(data),
        section_6_template(),
        section_7_template(),
        section_8_template(),
        section_9(),
    ]
    body = "\n---\n\n".join(s.rstrip() + "\n" for s in sections)
    body += "\n---\n\n" + footer(sprint)

    with open(out_md, "w") as f:
        f.write(body)

    print(f"Wrote {out_md} ({len(body)} bytes)")
    print(f"Positives: {len(data.get('positives') or [])}, "
          f"Concerns: {len(data.get('concerns') or [])}")
    print("Sections 6-8 contain markers AGENT_*_HERE - main agent should fill them.")


if __name__ == "__main__":
    main()
