"""
jira_time.py - общие хелперы по времени для Jira-скриптов.

parse_jira_time:        "1d 3h" → секунды (1d=8h, 1w=5d, по Jira-конвенции)
parse_dt:               ISO-8601 → aware datetime (Z → +00:00)
is_work_hour:           попадает ли datetime в рабочее окно (пн-пт, часы из конфига)
work_seconds_between:   секунды рабочего времени между двумя datetime
count_workdays:         пн-пт включительно между двумя date
previous_workday:       пн → пятница, иначе → вчера
parse_transitions:      статусные переходы из changelog issue
time_in_each_status:    секунды рабочего времени в каждом статусе по переходам
returns_count:          количество возвратов в DEV (входы после первого)

Рабочее окно и таймзона берутся из config/project.json → work_hours.
"""
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402

_WH = config.load()["work_hours"]

TZ = timezone(timedelta(hours=_WH["utc_offset_hours"]))
WORK_START_HOUR = _WH["start_hour"]
WORK_END_HOUR = _WH["end_hour"]
WORK_DAY_HOURS = WORK_END_HOUR - WORK_START_HOUR
WORK_DAY_SEC = WORK_DAY_HOURS * 3600

JIRA_DAY_HOURS = 8
JIRA_WEEK_DAYS = 5

_UNIT_SEC = {
    "w": JIRA_WEEK_DAYS * JIRA_DAY_HOURS * 3600,
    "d": JIRA_DAY_HOURS * 3600,
    "h": 3600,
    "m": 60,
}


def parse_jira_time(s):
    """'1d 3h' → 39600 сек (8h+3h). Возвращает 0 для пустой/None."""
    if not s:
        return 0
    total = 0
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(w|d|h|m)", s):
        total += float(m.group(1)) * _UNIT_SEC[m.group(2)]
    return int(total)


def parse_dt(s):
    if not s:
        return None
    if isinstance(s, datetime):
        return s
    s = s.replace("Z", "+00:00") if isinstance(s, str) else s
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


def is_work_hour(dt):
    """пн-пт в рабочем окне из конфига."""
    if not dt:
        return False
    local = dt.astimezone(TZ) if dt.tzinfo else dt.replace(tzinfo=TZ)
    if local.weekday() >= 5:
        return False
    return WORK_START_HOUR <= local.hour < WORK_END_HOUR


def work_seconds_between(start, end):
    """Секунды рабочего времени между двумя datetime (пн-пт, окно из конфига)."""
    if not start or not end or end <= start:
        return 0
    s = start.astimezone(TZ) if start.tzinfo else start.replace(tzinfo=TZ)
    e = end.astimezone(TZ) if end.tzinfo else end.replace(tzinfo=TZ)
    total = 0
    cur_date = s.date()
    while cur_date <= e.date():
        if cur_date.weekday() < 5:
            day_start = datetime.combine(cur_date, time(WORK_START_HOUR, 0), tzinfo=TZ)
            day_end = datetime.combine(cur_date, time(WORK_END_HOUR, 0), tzinfo=TZ)
            seg_s = max(s, day_start)
            seg_e = min(e, day_end)
            if seg_e > seg_s:
                total += int((seg_e - seg_s).total_seconds())
        cur_date += timedelta(days=1)
    return total


def count_workdays(start, end):
    """Пн-пт включительно от start до end. 0 если end < start."""
    if not start or not end or end < start:
        return 0
    n = 0
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            n += 1
        cur += timedelta(days=1)
    return n


def previous_workday(d):
    """Пн → пятница, иначе → вчера."""
    if d.weekday() == 0:
        return d - timedelta(days=3)
    return d - timedelta(days=1)


def parse_transitions(it):
    """Статусные переходы из changelog issue (ключ 'changelogs' в MCP-ответе),
    отсортированы по времени."""
    out = []
    for c in it.get("changelogs") or []:
        for item in c.get("items") or []:
            if item.get("field") == "status":
                out.append({
                    "from": item.get("from_string"),
                    "to": item.get("to_string"),
                    "at": c.get("created"),
                    "by": (c.get("author") or {}).get("name"),
                })
    return sorted(out, key=lambda x: x["at"] or "")


def time_in_each_status(transitions, end_dt, clip_start_dt=None):
    """Секунды рабочего времени в каждом статусе по переходам changelog.

    С clip_start_dt сегменты обрезаются к окну [clip_start_dt, end_dt] - у
    переходящих (rollover) задач время, проведённое в статусах в прошлых
    спринтах, не попадает в отчёт текущего. Без clip_start_dt считается
    полная история (нужно для flow efficiency, согласованной с полным
    cycle time).

    ponytail: сегмент created→первый переход не учитывается; добавить отсчёт
    от created, если задачи начнут создавать сразу в DEV.
    """
    by_status = defaultdict(int)
    if not transitions:
        return by_status
    for i in range(1, len(transitions)):
        prev = parse_dt(transitions[i - 1]["at"])
        cur = parse_dt(transitions[i]["at"])
        if prev and cur:
            status_during = transitions[i]["from"]
            if status_during:
                if clip_start_dt:
                    prev = max(prev, clip_start_dt)
                    cur = min(cur, end_dt)
                by_status[status_during] += work_seconds_between(prev, cur)
    last = transitions[-1]
    last_at = parse_dt(last["at"])
    last_status = last["to"]
    if last_at and last_at < end_dt and last_status:
        if clip_start_dt:
            last_at = max(last_at, clip_start_dt)
        by_status[last_status] += work_seconds_between(last_at, end_dt)
    return by_status


def returns_count(transitions, dev_statuses=None):
    """Количество возвратов задачи в DEV: входы в DEV после первого.

    dev_statuses по умолчанию - jira.statuses.dev из конфига."""
    dev_statuses = config.statuses("dev") if dev_statuses is None else dev_statuses
    entries = sum(
        1 for t in transitions
        if t["to"] in dev_statuses and t["from"] not in dev_statuses
    )
    return max(0, entries - 1)


if __name__ == "__main__":
    # Окно теста пинится к 10-19 UTC+3, чтобы самопроверка не зависела от
    # work_hours в config/project.json.
    TZ = timezone(timedelta(hours=3))
    WORK_START_HOUR, WORK_END_HOUR = 10, 19

    # Самопроверка changelog-метрик: DEV→CR→DEV→CR→Test→Готово.
    _issue = {"changelogs": [
        {"created": f"2026-06-0{d}T{h}:00:00+03:00",
         "author": {"name": "dev"},
         "items": [{"field": "status", "from_string": f, "to_string": t}]}
        for d, h, f, t in [
            (1, 10, "Backlog", "DEV"),
            (1, 15, "DEV", "Code Review"),
            (2, 11, "Code Review", "DEV"),      # возврат
            (2, 14, "DEV", "Code Review"),
            (3, 12, "Code Review", "Test"),
            (3, 16, "Test", "Готово"),
        ]
    ]}
    trans = parse_transitions(_issue)
    assert len(trans) == 6
    assert returns_count(trans, {"DEV"}) == 1
    end = parse_dt("2026-06-03T16:00:00+03:00")
    tis = time_in_each_status(trans, end)
    # DEV: 10-15 (5ч) + 11-14 (3ч) = 8ч; CR: 15-19 + 10-11 (день 2) и 14-19 + 10-12 (день 3)
    assert tis["DEV"] == 8 * 3600, tis["DEV"]
    assert tis["Code Review"] == (4 + 1 + 5 + 2) * 3600, tis["Code Review"]
    assert tis["Test"] == 4 * 3600, tis["Test"]
    assert "Готово" not in tis  # переход в конце окна, времени не накопилось
    print("jira_time self-check OK")
