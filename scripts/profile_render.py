#!/usr/bin/env python3
"""
profile_render.py - рендер профиля разработчика из /tmp/profile_<user>.json.

Вход:
  --data PATH      profile_<user>.json от profile_process.py
  --gitlab PATH    (опц.) profile_gitlab_<user>.json от GitLab review-субагента
  --out PATH       путь к .md (default output/dev-profile/<user>-YYYY-MM-DD.md)

Секции 1-9 детерминированны. Секция 10 (talking points для 1:1) содержит маркер
<!-- AGENT_TALKING_POINTS_HERE --> - её заполняет главный агент.

time_to_first_review считается здесь (рабочие секунды между created_at и
first_review_at) - субагент возвращает только сырые timestamps.
"""
import argparse
import json
import os
import statistics
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from jira_time import TZ, parse_dt, work_seconds_between  # noqa: E402
from review_render import fmt_hours as _fmt_hours  # noqa: E402
from profile_process import plural  # noqa: E402

LEVEL_ICON = {"yellow": "⚠️", "red": "🔴", "good": "✅", "info": "ℹ️"}
NA_LABELS = {config.jira()["categories"]["not_set"], "не задано", None, ""}


def fmt_hours(sec):
    # короткий дефис вместо длинного тире из review_render (глобальное правило пунктуации)
    return _fmt_hours(sec).replace("—", "-")


def fmt(v, suffix=""):
    return f"{v}{suffix}" if v is not None else "-"


def median_or_none(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def header_row(sprints, label="Метрика", trail=None):
    headers = [label] + [f"S{s['number']}" for s in sprints] + ([trail] if trail else [])
    return ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]


def section_1(data):
    u = data["user"]
    sprints = data["sprints"]
    rng = f"S{sprints[0]['number']}-S{sprints[-1]['number']}"
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    out = [f"# Профиль разработчика: {u['display_name']}",
           f"**Стек:** {fmt(u.get('stack'))} | **Jira:** {u['jira_username']} | "
           f"**GitLab:** {fmt(u.get('gitlab_username'))} | "
           f"**Спринты:** {rng} ({len(sprints)}) | **Сгенерировано:** {today}", ""]
    git_n = sum(1 for s in sprints if s.get("git"))
    out.append(f"Источники: спринтов с Jira-метриками - {len(sprints)}, "
               f"с git-активностью из дайджестов - {git_n}.")
    return "\n".join(out) + "\n"


def section_2(data):
    sprints = data["sprints"]
    arrows = data.get("trends_arrows") or {}
    out = ["### 2. Сводная таблица"] + [""] + header_row(sprints, trail="Тренд")

    def row(label, fn, arrow_key=None):
        cells = [label] + [fn(s) for s in sprints]
        cells.append(arrows.get(arrow_key, "") if arrow_key else "")
        out.append("| " + " | ".join(str(c) for c in cells) + " |")

    row("Взято / закрыто", lambda s: f"{fmt(s['delivery'].get('taken'))} / {fmt(s['delivery'].get('done'))}", "done")
    row("Доля от done команды", lambda s: fmt(s["delivery"].get("done_share_pct"), "%"))
    row("Закрыто часов (оценка)", lambda s: fmt_hours(s["delivery"].get("done_hours_sec") or 0))
    row("Goal-задачи (взято/закрыто)", lambda s: f"{s['delivery'].get('goal_taken', 0)} / {s['delivery'].get('goal_done', 0)}")
    row("Rework rate", lambda s: fmt(s["quality"].get("rework_rate_pct"), "%"), "rework_rate_pct")
    row("Rework rate команды", lambda s: fmt(s["quality"].get("team_rework_rate_pct"), "%"))
    row("Cycle median", lambda s: fmt_hours(s["quality"].get("cycle_median_sec") or 0), "cycle_median_sec")
    row("Cycle median команды", lambda s: fmt_hours(s["quality"].get("team_cycle_median_sec") or 0))
    row("Факт/оценка (медиана)", lambda s: fmt(s["estimation"].get("ratio_median")), "ratio_median")
    row("KTLO % часов", lambda s: fmt(s["delivery"].get("ktlo_pct_hours"), "%"), "ktlo_pct_hours")
    row("After-hours % дней", lambda s: fmt((s.get("git") or {}).get("after_hours_pct"), "%"), "after_hours_pct")
    return "\n".join(out) + "\n"


def section_3(data):
    sprints = data["sprints"]
    cats = []
    for s in sprints:
        for c in (s["delivery"].get("category_hours_sec") or {}):
            if c not in cats:
                cats.append(c)
    out = ["### 3. Микс работы (часы по категориям)", ""] + header_row(sprints, "Категория")
    for c in cats:
        label = "не задано" if c in NA_LABELS else c
        cells = [label] + [fmt_hours((s["delivery"].get("category_hours_sec") or {}).get(c) or 0)
                           for s in sprints]
        out.append("| " + " | ".join(cells) + " |")
    out.append("")
    out.append("Goal KR % по спринтам: " + ", ".join(
        f"S{s['number']}: {fmt(s['delivery'].get('goal_kr_pct_hours'), '%')}" for s in sprints))
    return "\n".join(out) + "\n"


def section_4(data):
    sprints = data["sprints"]
    out = ["### 4. Возвраты и их источники", ""] + header_row(sprints, "Возвраты")
    rows = [
        ("Задач с возвратами", lambda s: fmt(s["quality"].get("rework_count"))),
        ("Возвратов из QA (Test/Ready to Test)", lambda s: fmt(s["quality"].get("qa_returns"))),
        ("Возвратов из Code Review", lambda s: fmt(s["quality"].get("review_returns"))),
        ("Прочих откатов статуса", lambda s: fmt(s["quality"].get("other_returns"))),
        ("Возвраты на goal-задачах", lambda s: fmt(s["quality"].get("goal_rework_count"))),
    ]
    for label, fn in rows:
        out.append("| " + " | ".join([label] + [str(fn(s)) for s in sprints]) + " |")
    out.append("")
    out.append("_Возврат из QA - сырое ушло в тест; возврат из ревью - штатная итерация. "
               "Разные источники - разные разговоры._")
    return "\n".join(out) + "\n"


def section_5(data):
    sprints = data["sprints"]
    out = ["### 5. Калибровка оценок", ""] + header_row(sprints, "Оценки")
    rows = [
        ("Факт/оценка (медиана)", lambda s: fmt(s["estimation"].get("ratio_median"))),
        ("Команда (медиана)", lambda s: fmt(s["estimation"].get("team_ratio_median"))),
        ("Промахи вне ±20%", lambda s: fmt(s["estimation"].get("miss_pct"), "%")),
        ("Задач без оценки", lambda s: fmt(s["estimation"].get("no_estimate_pct"), "%")),
    ]
    for label, fn in rows:
        out.append("| " + " | ".join([label] + [str(fn(s)) for s in sprints]) + " |")
    out.append("")
    out.append("**Точность по размеру задачи (медиана факт/оценка, агрегат за все спринты):**")
    out.append("")
    agg = {"small": [], "medium": [], "large": []}
    for s in sprints:
        for k, v in (s["estimation"].get("buckets") or {}).items():
            if v.get("ratio_median") is not None:
                agg[k] += [v["ratio_median"]] * max(v.get("n", 1), 1)
    labels = {"small": "до 1 дня (≤8ч)", "medium": "1-2 дня (8-16ч)", "large": "больше 2 дней (>16ч)"}
    for k in ("small", "medium", "large"):
        m = median_or_none(agg[k])
        n = len(agg[k])
        out.append(f"- {labels[k]}: {fmt(round(m, 2) if m else None)} "
                   f"({n} {plural(n, 'задача', 'задачи', 'задач')})")
    return "\n".join(out) + "\n"


def section_6(data):
    s = data["sprints"][-1]
    out = [f"### 6. Flow (последний спринт - S{s['number']})", ""]
    meds = s["flow"].get("status_median_sec") or {}
    out.append("**Медианное время задачи по статусам:**")
    out.append("")
    for st in config.jira()["statuses"]["pipeline"]:
        out.append(f"- {st}: {fmt_hours(meds.get(st) or 0)}")
    out.append("")
    f = s["flow"]
    out.append(f"- Параллельный WIP: max {fmt(f.get('wip_max'))}, в среднем {fmt(f.get('wip_avg'))} "
               "(аппроксимация по переходам статусов)")
    bc = f.get("blocked_count") or 0
    out.append(f"- Блокировки: {bc} {plural(bc, 'задача', 'задачи', 'задач')}, "
               f"{fmt_hours(f.get('blocked_sec_total') or 0)} рабочего времени")
    out.append(f"- Задач без движения (idle): {fmt(f.get('idle_count'))}")
    out.append(f"- Закрыто в последние 2 дня спринта: {fmt(f.get('rush_pct'), '%')}")
    return "\n".join(out) + "\n"


def section_7(data):
    sprints = [s for s in data["sprints"] if s.get("git")]
    out = ["### 7. Git-активность (из дайджестов)", ""]
    if not sprints:
        out.append("_Нет дайджестов, пересекающихся с загруженными спринтами._")
        return "\n".join(out) + "\n"
    out += header_row(sprints, "Git")
    rows = [
        ("Дней с дайджестом", lambda s: fmt(s["git"].get("digest_days"))),
        ("Дней с коммитами", lambda s: f"{fmt(s['git'].get('days_with_commits'))} ({fmt(s['git'].get('coverage_pct'), '%')})"),
        ("Коммитов всего", lambda s: fmt(s["git"].get("commits_total"))),
        ("MR-событий", lambda s: fmt(s["git"].get("mr_events_total"))),
        ("Дней с after-hours коммитами", lambda s: f"{fmt(s['git'].get('after_hours_days'))} ({fmt(s['git'].get('after_hours_pct'), '%')})"),
        ("Тикетов вне спринта", lambda s: fmt(len(s["git"].get("off_sprint_tickets") or []))),
    ]
    for label, fn in rows:
        out.append("| " + " | ".join([label] + [str(fn(s)) for s in sprints]) + " |")
    off = sorted({t for s in sprints for t in s["git"].get("off_sprint_tickets") or []})
    if off:
        out.append("")
        out.append("Тикеты вне скоупа спринтов: " + ", ".join(off))
    return "\n".join(out) + "\n"


def render_gitlab(gl):
    out = ["### 8. Ревью-вклад (живой GitLab)", ""]
    if gl is None:
        out.append("_Секция пропущена: запуск без ревью-части (--no-review) или GitLab-токен недоступен._")
        return "\n".join(out) + "\n"
    if gl.get("error"):
        out.append(f"_Сбор не удался: {gl['error']}_")
        return "\n".join(out) + "\n"
    w = gl.get("window") or {}
    out.append(f"Окно: {fmt(w.get('start_utc'))} - {fmt(w.get('end_utc'))} (UTC)")
    out.append("")

    authored = gl.get("mrs_authored") or []
    ttfr, sizes = [], []
    for mr in authored:
        c, fr = parse_dt(mr.get("created_at")), parse_dt(mr.get("first_review_at"))
        if c and fr:
            ttfr.append(work_seconds_between(c, fr))
        if mr.get("changes_count") is not None:
            try:
                sizes.append(int(str(mr["changes_count"]).rstrip("+")))
            except ValueError:
                pass
    reviews = gl.get("reviews_given") or []
    approvals = sum(1 for r in reviews if r.get("approved"))
    notes = sum(r.get("notes_by_me") or 0 for r in reviews)

    out.append(f"- Своих MR за окно: **{len(authored)}**, медианный размер: "
               f"{fmt(round(median_or_none(sizes)) if sizes else None)} файлов")
    out.append(f"- Time-to-first-review своих MR (медиана, рабочее время): "
               f"{fmt_hours(median_or_none(ttfr) or 0) if ttfr else '-'}")
    out.append(f"- Выдано апрувов: **{approvals}**, комментариев в чужих MR: {notes}")

    pairs = {}
    for r in reviews:
        if r.get("approved") and r.get("author"):
            pairs[r["author"]] = pairs.get(r["author"], 0) + 1
    if pairs:
        top = sorted(pairs.items(), key=lambda kv: -kv[1])
        out.append("- Кого ревьюит чаще всего: " +
                   ", ".join(f"{a} ({n})" for a, n in top[:4]))
    if gl.get("errors"):
        out.append("")
        out.append(f"_Частичные ошибки сбора: {len(gl['errors'])} (данные могут быть неполными)._")
    return "\n".join(out) + "\n"


def section_9(data):
    out = ["### 9. 🔍 Флаги", ""]
    flags = data.get("flags") or []
    if not flags:
        out.append("_Существенных сигналов нет - метрики в пределах командной нормы._")
    else:
        for fl in flags:
            out.append(f"- {LEVEL_ICON.get(fl.get('level'), '•')} {fl['text']}")
    return "\n".join(out) + "\n"


def section_10():
    return ("### 10. 💬 Talking points для 1:1\n"
            "\n"
            "<!-- AGENT_TALKING_POINTS_HERE -->\n")


def footer():
    today = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
    return ("*Материал для поддерживающего 1:1, а не рейтинг. Сравнение - с медианой команды. "
            "Approved-MR-не-смержен не считается против разработчика (MR-workflow: ждём QA). "
            f"Сгенерировано: {today} МСК.*\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--gitlab", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    with open(args.data) as f:
        data = json.load(f)
    gl = None
    if args.gitlab and os.path.exists(args.gitlab):
        try:
            with open(args.gitlab) as f:
                gl = json.load(f)
        except json.JSONDecodeError:
            gl = {"error": "битый JSON от субагента"}

    if args.out:
        out_md = args.out
    else:
        today = datetime.now(TZ).strftime("%Y-%m-%d")
        out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "output", "dev-profile")
        os.makedirs(out_dir, exist_ok=True)
        out_md = os.path.join(out_dir, f"{data['user']['jira_username']}-{today}.md")

    sections = [
        section_1(data), section_2(data), section_3(data), section_4(data),
        section_5(data), section_6(data), section_7(data), render_gitlab(gl),
        section_9(data), section_10(),
    ]
    body = "\n---\n\n".join(s.rstrip() + "\n" for s in sections) + "\n---\n\n" + footer()

    with open(out_md, "w") as f:
        f.write(body)
    print(f"Wrote {out_md} ({len(body)} bytes)")
    print(f"Flags: {len(data.get('flags') or [])}")
    print(f"GitLab review section: {'yes' if gl and not gl.get('error') else 'no'}")


if __name__ == "__main__":
    main()
