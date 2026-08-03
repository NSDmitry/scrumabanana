#!/usr/bin/env python3
"""
setup_detect.py - разведка Jira-инстанса для первичной настройки config/project.json.

ID кастомных полей, названия статусов и справочник категорий у каждого инстанса
Jira свои. Скрипт разбирает сырой ответ jira_search и печатает всё, что нужно,
чтобы заполнить конфиг: поле спринта (определяется однозначно), кандидатов в
stack / qa / category с примерами значений, полный словарь статусов и лейблов.

Вход:
  --jira-raw PATH   сырой результат jira_search (fields=*all, expand=changelog)
  --json            машинночитаемый вывод вместо человекочитаемого

Что определяется автоматически, а что нет:
  сприн-поле, статусы, лейблы, стэки  - однозначно из данных
  какое поле stack / qa / category    - выбирает человек из списка кандидатов
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict

SPRINT_MARKER = "com.atlassian.greenhopper.service.sprint.Sprint@"


def load_raw(path):
    """Читает результат jira_search: {result: "<json>"} от MCP либо чистый JSON."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    inner = data
    if isinstance(data, dict) and isinstance(data.get("result"), str):
        inner = json.loads(data["result"])
    if isinstance(inner, dict) and "issues" in inner:
        return inner["issues"]
    return inner if isinstance(inner, list) else []


def unwrap(v):
    """MCP оборачивает кастомные поля в {"value": ...}. Возвращает содержимое."""
    if isinstance(v, dict) and "value" in v:
        return v["value"]
    return v


def scalar(v):
    """Приводит значение поля к строке для показа человеку. None если пусто."""
    v = unwrap(v)
    if isinstance(v, dict):
        v = v.get("value") or v.get("name")
    if isinstance(v, list):
        v = v[0] if v else None
        return scalar(v) if v is not None else None
    if v in (None, "", []):
        return None
    return str(v)


def detect_sprint_field(issues):
    """Поле спринта - единственное, где встречается greenhopper-строка."""
    hits = Counter()
    for it in issues:
        for k, v in it.items():
            if not k.startswith("customfield_"):
                continue
            raw = unwrap(v)
            items = raw if isinstance(raw, list) else [raw]
            if any(isinstance(x, str) and SPRINT_MARKER in x for x in items):
                hits[k] += 1
    return hits


def custom_field_candidates(issues):
    """Все заполненные кастомные поля с примерами значений и покрытием."""
    values = defaultdict(Counter)
    for it in issues:
        for k, v in it.items():
            if not k.startswith("customfield_"):
                continue
            s = scalar(v)
            if s and SPRINT_MARKER not in s:
                values[k][s] += 1
    out = []
    for k, cnt in values.items():
        out.append({
            "field": k,
            "filled": sum(cnt.values()),
            "distinct": len(cnt),
            "samples": [v for v, _ in cnt.most_common(6)],
        })
    out.sort(key=lambda x: (-x["filled"], x["field"]))
    return out


def collect_statuses(issues):
    """Статусы: текущие + все, встреченные в changelog. Даёт полный словарь workflow."""
    cur = Counter()
    seen = Counter()
    for it in issues:
        st = scalar(it.get("status"))
        if st:
            cur[st] += 1
            seen[st] += 1
        for c in it.get("changelogs") or []:
            for item in c.get("items") or []:
                if item.get("field") != "status":
                    continue
                for key in ("from_string", "to_string"):
                    v = item.get(key)
                    if v:
                        seen[v] += 1
    return cur, seen


def collect_labels(issues):
    c = Counter()
    for it in issues:
        for l in it.get("labels") or []:
            c[l] += 1
    return c


def collect_assignees(issues):
    """Ассайни - заготовка для team[] в конфиге (роль и GitLab-логин добавит человек)."""
    c = Counter()
    for it in issues:
        a = scalar(it.get("assignee"))
        if a:
            c[a] += 1
    return c


def detect_project_key(issues):
    keys = Counter()
    for it in issues:
        m = re.match(r"([A-Z][A-Z0-9_]+)-\d+", it.get("key") or "")
        if m:
            keys[m.group(1)] += 1
    return keys


def build_report(issues):
    sprint_hits = detect_sprint_field(issues)
    cur_statuses, all_statuses = collect_statuses(issues)
    return {
        "issues_scanned": len(issues),
        "project_keys": detect_project_key(issues).most_common(),
        "sprint_field": sprint_hits.most_common(),
        "custom_field_candidates": custom_field_candidates(issues),
        "statuses_current": cur_statuses.most_common(),
        "statuses_all": all_statuses.most_common(),
        "labels": collect_labels(issues).most_common(20),
        "assignees": collect_assignees(issues).most_common(),
    }


def print_report(r):
    print(f"Просканировано задач: {r['issues_scanned']}")

    keys = r["project_keys"]
    print(f"\nPROJECT_KEY: {keys[0][0] if keys else '?'}"
          + (f"   (ещё в выборке: {[k for k, _ in keys[1:]]})" if len(keys) > 1 else ""))

    print("\n--- Поле спринта (определено однозначно) ---")
    if r["sprint_field"]:
        for f, n in r["sprint_field"]:
            print(f"  {f}   найдено в {n} задачах")
    else:
        print("  НЕ НАЙДЕНО. Запрашивал ли ты fields=*all? Есть ли задачи в спринте?")

    print("\n--- Кандидаты в stack / qa_engineer / category (выбирает человек) ---")
    if not r["custom_field_candidates"]:
        print("  Заполненных кастомных полей нет.")
    for c in r["custom_field_candidates"]:
        print(f"  {c['field']}  заполнено:{c['filled']}  разных значений:{c['distinct']}")
        print(f"      примеры: {', '.join(c['samples'])}")

    print("\n--- Статусы (текущие у задач) ---")
    for s, n in r["statuses_current"]:
        print(f"  {s}  ({n})")

    extra = [s for s, _ in r["statuses_all"] if s not in dict(r["statuses_current"])]
    if extra:
        print("\n--- Статусы, встреченные только в changelog ---")
        for s in extra:
            print(f"  {s}")

    print("\n--- Ассайни (заготовка для team[]) ---")
    for a, n in r["assignees"]:
        print(f"  {a}  ({n})")

    print("\n--- Лейблы (кандидат в goal_label) ---")
    for l, n in r["labels"]:
        print(f"  {l}  ({n})")

    print("\nДальше: сопоставь поля и разложи статусы по группам в config/project.json.")


def self_check():
    sprint_str = (SPRINT_MARKER + "1[id=42,name=Sprint 7,state=ACTIVE,"
                  "startDate=2026-01-01T10:00:00.000Z,endDate=2026-01-14T19:00:00.000Z]")
    issues = [
        {
            "key": "PROJ-1",
            "status": {"value": "DEV"},
            "assignee": {"value": "jdoe"},
            "labels": ["goal", "urgent"],
            "customfield_10005": {"value": [sprint_str]},
            "customfield_10100": {"value": "Backend"},
            "customfield_10102": {"value": "Goal (KR)"},
            "changelogs": [{"items": [
                {"field": "status", "from_string": "Backlog", "to_string": "DEV"},
                {"field": "assignee", "from_string": "a", "to_string": "b"},
            ]}],
        },
        {
            "key": "PROJ-2",
            "status": {"value": "Done"},
            "assignee": {"value": "jdoe"},
            "labels": ["goal"],
            "customfield_10005": {"value": [sprint_str]},
            "customfield_10100": {"value": "Frontend"},
            "changelogs": [{"items": [
                {"field": "status", "from_string": "Test", "to_string": "Done"},
            ]}],
        },
    ]
    r = build_report(issues)

    assert r["issues_scanned"] == 2
    assert r["project_keys"] == [("PROJ", 2)]
    # поле спринта найдено и не утекло в кандидаты
    assert r["sprint_field"] == [("customfield_10005", 2)]
    cand = {c["field"] for c in r["custom_field_candidates"]}
    assert cand == {"customfield_10100", "customfield_10102"}, cand

    by_field = {c["field"]: c for c in r["custom_field_candidates"]}
    assert by_field["customfield_10100"]["filled"] == 2
    assert by_field["customfield_10100"]["distinct"] == 2
    assert by_field["customfield_10102"]["filled"] == 1

    assert dict(r["statuses_current"]) == {"DEV": 1, "Done": 1}
    # Backlog и Test встречаются только в changelog - иначе workflow не восстановить
    all_st = dict(r["statuses_all"])
    assert "Backlog" in all_st and "Test" in all_st, all_st
    # смена ассайни не должна попасть в статусы
    assert "b" not in all_st

    assert dict(r["labels"])["goal"] == 2
    assert r["assignees"] == [("jdoe", 2)], r["assignees"]
    print("OK: setup_detect self-check passed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jira-raw")
    ap.add_argument("--json", action="store_true", help="машинночитаемый вывод")
    ap.add_argument("--self-check", action="store_true", help="прогнать самопроверку и выйти")
    args = ap.parse_args()

    if args.self_check:
        self_check()
        return
    if not args.jira_raw:
        ap.error("нужен --jira-raw PATH (или --self-check)")

    issues = load_raw(args.jira_raw)
    if not issues:
        print(f"ERROR: в {args.jira_raw} нет задач", file=sys.stderr)
        sys.exit(1)

    report = build_report(issues)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)


if __name__ == "__main__":
    main()
