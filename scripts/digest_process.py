#!/usr/bin/env python3
"""
digest_process.py — обработка сырых данных из Jira для daily-digest.

Вход:
  --date YYYY-MM-DD       (по умолчанию сегодня)
  --baseline YYYY-MM-DD   (по умолчанию предыдущий рабочий день)
  --jira-raw PATH         (путь к raw-результату jira_search; обычно файл из MCP tool-results)
  --out PATH              (по умолчанию /tmp/digest_data.json)

Выход: JSON в --out со схемой digest_data (см. SKILL.md).

Скрипт читает baseline-снепшот из output/daily_digest/reportBASELINE.json и
start-scope-снепшот из output/daily_digest/reportSTART.json (день старта спринта).

Goals определяются КАЖДЫЙ день по лейблу `goal` напрямую из текущих данных Jira
(не из baseline) — состав целевых задач меняется по ходу спринта, задачи
добавляются/убираются. Если ни одна задача не помечена `goal` — goals_out пустой.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta, date
from collections import Counter, defaultdict

import config  # noqa: E402
from jira_time import (
    TZ,
    WORK_DAY_SEC,
    parse_transitions,
    returns_count,
    time_in_each_status,
    work_seconds_between,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(PROJECT_ROOT, 'output', 'daily_digest')

DONE_STATUSES = config.done_statuses()
MOBILE_DONE = config.done_statuses(mobile=True)
DEV_STATUSES = config.statuses("dev")
CR_STATUSES = config.statuses("code_review")
RTT_STATUSES = config.statuses("ready_to_test")
TEST_STATUSES = config.statuses("test")
IDLE_STATUSES = config.statuses("idle")

GOAL_LABEL = config.jira()["goal_label"]
DEVELOPERS = config.usernames("dev")
TESTERS = config.usernames("qa")

WD_SEC = WORK_DAY_SEC


def is_done(status, stack):
    if config.is_mobile(stack):
        return status in MOBILE_DONE
    return status in DONE_STATUSES


def parse_dt(s):
    if not s:
        return None
    s = s.replace('Z', '+00:00')
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


def previous_workday(d: date) -> date:
    """Понедельник → пятница; иначе вчера."""
    if d.weekday() == 0:  # Monday
        return d - timedelta(days=3)
    return d - timedelta(days=1)


def count_workdays(start: date, end: date) -> int:
    """Считаем пн-пт включительно от start до end."""
    n = 0
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            n += 1
        cur += timedelta(days=1)
    return n


def parse_category(it: dict):
    """Значение поля-классификатора (jira.fields.category). None если поле не заполнено.
    Поле проставляется на каждой не-sub-task задаче, поэтому None — сигнал к грумингу."""
    cat_field = it.get(config.field("category")) or {}
    cat_val = cat_field.get('value') if isinstance(cat_field, dict) else cat_field
    if isinstance(cat_val, dict):
        cat_val = cat_val.get('value')
    return cat_val or None


def parse_sprint_string(s: str) -> dict:
    """Парс строки поля спринта (jira.fields.sprint) в dict."""
    m = re.search(r'id=(\d+),', s)
    sid = m.group(1) if m else None
    m = re.search(r'name=(.*?),(?:incompleteIssuesDestinationId|sequence|startDate|state|rapidViewId)', s)
    name = m.group(1) if m else None
    m = re.search(r'startDate=([\dT:\-\.Z]+|<null>)', s)
    sd = m.group(1) if m and m.group(1) != '<null>' else None
    m = re.search(r'endDate=([\dT:\-\.Z]+|<null>)', s)
    ed = m.group(1) if m and m.group(1) != '<null>' else None
    m = re.search(r'state=(\w+)', s)
    state = m.group(1) if m else None
    # goal — между goal= и ,id=
    m = re.search(r'goal=(.*?),id=', s, re.DOTALL)
    goal = m.group(1) if m else ""
    return {"id": sid, "name": name, "start_date": sd, "end_date": ed, "state": state, "goal_text": goal}


def load_jira_raw(path: str) -> list:
    """Раскрывает результат jira_search. Файл может быть либо {result: "<json string>"} (MCP wrapper),
    либо уже распакованным JSON. Возвращает список issues (не sub-task'и)."""
    with open(path) as f:
        data = json.load(f)
    inner = data
    if isinstance(data, dict) and 'result' in data and isinstance(data['result'], str):
        inner = json.loads(data['result'])
    if 'issues' in inner:
        issues = inner['issues']
    else:
        issues = inner
    # Guard: jira_search капается на limit=50, а в спринте бывает больше задач.
    # Если total > чем реально пришло — данные обрезаны, отчёт будет неверным
    # (ложные outflow/out_of_sprint). Падаем громко, чтобы оркестратор подгрузил
    # недостающие страницы (start_at) и слил их в один файл.
    total = inner.get('total') if isinstance(inner, dict) else None
    if total is not None and len(issues) < total:
        raise SystemExit(
            f"ERROR: jira_search обрезан: пришло {len(issues)} из {total} задач спринта. "
            f"Подгрузи остальные страницы (start_at={len(issues)}) и слей все issues в один файл."
        )
    # Фильтр sub-task'ов
    return [i for i in issues if i.get('issue_type', {}).get('name') != 'Sub-task']


def load_baseline(baseline_date: str):
    path = os.path.join(OUT_DIR, f'report{baseline_date}.json')
    if not os.path.exists(path):
        return None, path
    with open(path) as f:
        return json.load(f), path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', default=None, help='YYYY-MM-DD сегодняшнего отчёта (default: today)')
    ap.add_argument('--baseline', default=None, help='YYYY-MM-DD baseline (default: previous workday)')
    ap.add_argument('--jira-raw', required=True, help='Путь к raw результату jira_search')
    ap.add_argument('--out', default='/tmp/digest_data.json')
    ap.add_argument('--extra-issues', default=None,
                    help='JSON-файл со списком jira_get_issue-ответов для goal-задач, '
                         'не попавших в sprint search (напр. закрытых до запроса)')
    args = ap.parse_args()

    today_str = args.date or datetime.now(TZ).date().isoformat()
    today = date.fromisoformat(today_str)
    baseline_str = args.baseline or previous_workday(today).isoformat()
    baseline_date = date.fromisoformat(baseline_str)
    baseline_dt = datetime.combine(baseline_date, datetime.min.time(), tzinfo=TZ).replace(hour=11)

    # Load Jira
    issues = load_jira_raw(args.jira_raw)
    if not issues:
        print(f"ERROR: no issues in {args.jira_raw}", file=sys.stderr)
        sys.exit(1)

    # Sprint info
    first = issues[0]
    sprint_strings = (first.get(config.field("sprint")) or {}).get('value') or []
    if not sprint_strings:
        print(f"ERROR: no {config.field('sprint')} (поле спринта) on first issue", file=sys.stderr)
        sys.exit(1)
    # Берём ACTIVE-спринт
    active = None
    for s in sprint_strings:
        info = parse_sprint_string(s)
        if info.get('state') == 'ACTIVE':
            active = info
            break
    if not active:
        active = parse_sprint_string(sprint_strings[0])

    sprint_start = date.fromisoformat(active['start_date'][:10]) if active.get('start_date') else today
    sprint_end = date.fromisoformat(active['end_date'][:10]) if active.get('end_date') else today
    total_work_days = count_workdays(sprint_start, sprint_end)
    day_of_sprint = count_workdays(sprint_start, today)

    SPRINT = {
        "id": active['id'],
        "name": active['name'],
        "goal_text": active['goal_text'],
        "start_date": active.get('start_date', '')[:10],
        "end_date": active.get('end_date', '')[:10],
        "day_of_sprint": day_of_sprint,
        "total_work_days": total_work_days,
    }

    # Baseline & start_scope
    baseline, baseline_path = load_baseline(baseline_str)
    # Если baseline из другого спринта (смена спринта в понедельник) — игнорируем:
    # inflow/outflow между спринтами не имеют смысла, день 1 = чистый старт.
    baseline_sprint_id = (baseline.get('sprint') or {}).get('id') if baseline else None
    baseline_sprint_id = baseline_sprint_id or (baseline.get('sprint_id') if baseline else None)
    if baseline and baseline_sprint_id != SPRINT['id']:
        baseline = None
    baseline_by_key = {i['key']: i for i in baseline['issues']} if baseline else {}
    prev_keys = set(baseline_by_key.keys())
    now_keys = set(i['key'] for i in issues)
    # Inflow/outflow имеет смысл только при наличии baseline от того же спринта.
    # Без baseline (день 1 нового спринта или пропущенный день) — не считаем.
    if baseline:
        inflow = sorted(now_keys - prev_keys)
        outflow = sorted(prev_keys - now_keys)
    else:
        inflow = []
        outflow = []

    start_path = os.path.join(OUT_DIR, f"report{SPRINT['start_date']}.json")
    start_scope = None
    if os.path.exists(start_path):
        with open(start_path) as f:
            start_scope = json.load(f)
    start_keys = set(i['key'] for i in start_scope['issues']) if start_scope else now_keys
    start_total = len(start_keys)

    # Goals — определяем каждый день по лейблу `goal` напрямую из Jira.
    # Состав целевых задач меняется по ходу спринта (задачи добавляются/убираются),
    # поэтому НЕ кэшируем из baseline, а пересчитываем из текущего снапшота.
    GOAL_ID = 'sprint_goal'
    GOAL_TASK_KEYS = {it['key'] for it in issues if GOAL_LABEL in (it.get('labels') or [])}
    if GOAL_TASK_KEYS:
        GOALS = [{"id": GOAL_ID, "text": SPRINT.get('goal_text') or 'Цели спринта',
                  "task_keys": sorted(GOAL_TASK_KEYS)}]
    else:
        GOALS = []
    GOAL_BY_KEY = {k: GOAL_ID for k in GOAL_TASK_KEYS}

    # Status counts
    status_now = Counter(i['status']['name'] for i in issues)
    status_prev = Counter(i['status'] for i in baseline['issues']) if baseline else Counter()

    # WIP, QA
    wip = defaultdict(lambda: {"DEV": 0, "CR": 0, "RTT": 0, "DEV_keys": [], "CR_keys": [], "RTT_keys": []})
    qa_load = defaultdict(int)

    # Transitions & desc edits
    transitions = []
    description_edits = []
    for it in issues:
        key = it['key']
        for c in it.get('changelogs', []):
            c_dt = parse_dt(c.get('created'))
            if not c_dt or c_dt <= baseline_dt:
                continue
            for item in c.get('items', []):
                if item.get('field') == 'status':
                    transitions.append({
                        "key": key, "summary": it['summary'],
                        "from": item.get('from_string'), "to": item.get('to_string'),
                        "by": c.get('author', {}).get('name'), "ts": c.get('created'),
                    })
                elif item.get('field') == 'description':
                    description_edits.append({"key": key, "summary": it['summary'], "by": c.get('author', {}).get('name')})

    # Snapshot
    now_dt = datetime.now(TZ)
    issues_snapshot = []
    for it in issues:
        key = it['key']
        summary = it['summary']
        status = it['status']['name']
        assignee = (it.get('assignee') or {}).get('name') or None
        stack = (it.get(config.field("stack")) or {}).get('value')
        # Время в статусах - по changelog (раньше из кастомных полей плагина Time in Status
        # из плагина Time in Status; на новых проектах его нет).
        trans = parse_transitions(it)
        tis = time_in_each_status(trans, now_dt)
        time_in_dev = sum(tis.get(s, 0) for s in DEV_STATUSES)
        in_current_since = parse_dt(trans[-1]['at']) if trans else parse_dt(it.get('created'))
        time_in_current = work_seconds_between(in_current_since, now_dt) if in_current_since else 0
        returns = returns_count(trans, DEV_STATUSES)
        qa_eng = (it.get(config.field("qa_engineer")) or {}).get('value')
        qa_eng_name = qa_eng.get('name') if isinstance(qa_eng, dict) else None
        category = parse_category(it)

        issues_snapshot.append({
            "key": key, "summary": summary, "status": status, "assignee": assignee,
            "stack": stack, "estimate_sec": 0, "time_in_dev_sec": int(time_in_dev or 0),
            "time_in_current_status_sec": int(time_in_current or 0), "returns": int(returns or 0),
            "comments_count": 0, "description_revisions": 0,
            "is_goal": key in GOAL_TASK_KEYS, "goal_id": GOAL_BY_KEY.get(key),
            "labels": list(it.get('labels') or []), "qa_engineer": qa_eng_name,
            "category": category,
        })

        if assignee in DEVELOPERS:
            if status in DEV_STATUSES:
                wip[assignee]['DEV'] += 1
                wip[assignee]['DEV_keys'].append({"key": key, "summary": summary})
            elif status in CR_STATUSES:
                wip[assignee]['CR'] += 1
                wip[assignee]['CR_keys'].append({"key": key, "summary": summary})
            elif status in RTT_STATUSES:
                wip[assignee]['RTT'] += 1
                wip[assignee]['RTT_keys'].append({"key": key, "summary": summary})
        if status in TEST_STATUSES and qa_eng_name in TESTERS:
            qa_load[qa_eng_name] += 1

    # Merge extra goal issues (goal-задачи не вернувшиеся из jira_search — напр. закрытые)
    if args.extra_issues and os.path.exists(args.extra_issues):
        with open(args.extra_issues) as f:
            extras = json.load(f)
        if not isinstance(extras, list):
            extras = [extras]
        snap_keys_set = {s['key'] for s in issues_snapshot}
        for it in extras:
            key = it.get('key') or it.get('issue_key')
            if not key or key in snap_keys_set:
                continue
            status = (it.get('status') or {}).get('name', '')
            assignee = (it.get('assignee') or {}).get('name') or None
            stack = (it.get(config.field("stack")) or {}).get('value')
            labels = list(it.get('labels') or [])
            # Дозапрошенная задача тоже может быть целевой — учитываем её лейбл.
            if GOAL_LABEL in labels and key not in GOAL_TASK_KEYS:
                GOAL_TASK_KEYS.add(key)
                GOAL_BY_KEY[key] = GOAL_ID
                if GOALS:
                    GOALS[0]['task_keys'] = sorted(set(GOALS[0]['task_keys']) | {key})
                else:
                    GOALS.append({"id": GOAL_ID, "text": SPRINT.get('goal_text') or 'Цели спринта',
                                  "task_keys": [key]})
            issues_snapshot.append({
                "key": key, "summary": it.get('summary', ''), "status": status,
                "assignee": assignee, "stack": stack,
                "estimate_sec": 0, "time_in_dev_sec": 0,
                "time_in_current_status_sec": 0, "returns": 0,
                "comments_count": 0, "description_revisions": 0,
                "is_goal": key in GOAL_TASK_KEYS, "goal_id": GOAL_BY_KEY.get(key),
                "labels": labels, "qa_engineer": None,
                "category": parse_category(it),
            })
            snap_keys_set.add(key)

    # Detect goal keys absent from sprint search (для дозапроса через jira_get_issue)
    snap_keys = {s['key'] for s in issues_snapshot}
    missing_goal_keys = sorted(GOAL_TASK_KEYS - snap_keys)
    if missing_goal_keys:
        print(f"WARNING: goal keys missing from sprint issues: {missing_goal_keys}", file=sys.stderr)

    # Goals progress
    goals_out = []
    for g in GOALS:
        keys = g['task_keys']
        done = 0
        statuses = []
        for k in keys:
            snap = next((s for s in issues_snapshot if s['key'] == k), None)
            if snap and is_done(snap['status'], snap['stack']):
                done += 1
            if snap:
                statuses.append((snap['status'], snap.get('assignee'), snap.get('stack')))
        total = len(keys)
        pct = (done / total * 100) if total else 0
        time_pct = (day_of_sprint - 1) / total_work_days * 100 if total_work_days else 0
        diff = pct - time_pct
        if done == total and total > 0:
            status = 'done'
        elif diff >= -10:
            status = 'on_track'
        elif diff >= -25:
            status = 'at_risk'
        else:
            status = 'behind'
        goals_out.append({
            "id": g['id'], "text": g['text'], "task_keys": keys,
            "done": done, "total": total, "status": status, "pct": round(pct, 1),
            "task_statuses": statuses,
        })

    # Start scope metrics
    start_done = sum(1 for s in issues_snapshot if s['key'] in start_keys and is_done(s['status'], s['stack']))
    start_cancelled = sum(1 for s in issues_snapshot if s['key'] in start_keys and s['status'] == 'Cancelled')
    goal_done = sum(g['done'] for g in goals_out)
    goal_total = sum(g['total'] for g in goals_out)

    # Alerts
    alerts = []
    for s in issues_snapshot:
        if s['status'] == 'Cancelled' or is_done(s['status'], s['stack']):
            continue
        if s['status'] in CR_STATUSES and s['time_in_current_status_sec'] > WD_SEC:
            alerts.append({"level": "orange", "type": "cr_long",
                "key": s['key'], "summary": s['summary'], "assignee": s['assignee'],
                "time_sec": s['time_in_current_status_sec']})
        elif s['status'] in RTT_STATUSES and s['time_in_current_status_sec'] > WD_SEC:
            alerts.append({"level": "orange", "type": "rtt_long",
                "key": s['key'], "summary": s['summary'], "assignee": s['assignee'],
                "time_sec": s['time_in_current_status_sec']})

    for dev in DEVELOPERS:
        w = wip[dev]
        if w['DEV'] > 1:
            alerts.append({"level": "yellow", "type": "wip_overload",
                "assignee": dev, "dev_count": w['DEV'], "keys": w['DEV_keys']})
        elif w['DEV'] == 0:
            alerts.append({"level": "yellow", "type": "wip_empty_dev", "assignee": dev})
    for t in TESTERS:
        if qa_load[t] == 0:
            alerts.append({"level": "yellow", "type": "wip_empty_test", "assignee": t})

    # Off-goal
    goal_backlog_by_assignee = defaultdict(list)
    goal_backlog_unassigned = []
    for s in issues_snapshot:
        if s['is_goal'] and s['status'] in IDLE_STATUSES:
            if s['assignee']:
                goal_backlog_by_assignee[s['assignee']].append(s)
            else:
                goal_backlog_unassigned.append(s)

    off_goal_signals = []
    for dev in DEVELOPERS:
        active_task = next((s for s in issues_snapshot
                            if s['assignee'] == dev and s['status'] in DEV_STATUSES | CR_STATUSES and not s['is_goal']),
                           None)
        if not active_task:
            continue
        candidates = goal_backlog_by_assignee.get(dev, []) + goal_backlog_unassigned
        if candidates:
            gtask = candidates[0]
            off_goal_signals.append({
                "dev": dev, "active_key": active_task['key'], "active_summary": active_task['summary'],
                "active_status": active_task['status'], "goal_key": gtask['key'],
                "goal_summary": gtask['summary'], "goal_id": gtask['goal_id'],
            })
            alerts.append({"level": "red", "type": "off_goal", "assignee": dev,
                "active_key": active_task['key'], "active_summary": active_task['summary'],
                "active_status": active_task['status'], "goal_key": gtask['key'],
                "goal_summary": gtask['summary'], "goal_id": gtask['goal_id']})

    # Team activity
    team_activity = defaultdict(lambda: {"transitions": [], "description_edits": []})
    for t in transitions:
        snap = next((s for s in issues_snapshot if s['key'] == t['key']), None)
        actor = t.get('by')
        target = actor if actor in DEVELOPERS else (snap['assignee'] if snap and snap['assignee'] in DEVELOPERS else None)
        if target:
            team_activity[target]['transitions'].append(t)
    for d in description_edits:
        snap = next((s for s in issues_snapshot if s['key'] == d['key']), None)
        actor = d.get('by')
        target = actor if actor in DEVELOPERS else (snap['assignee'] if snap and snap['assignee'] in DEVELOPERS else None)
        if target:
            team_activity[target]['description_edits'].append(d)

    result = {
        "today": today_str, "baseline_date": baseline_str,
        "sprint": SPRINT,
        "goals": goals_out,
        "status_now": dict(status_now),
        "status_prev": dict(status_prev),
        "transitions": transitions,
        "inflow": inflow, "outflow": outflow,
        "description_edits": description_edits,
        "comments": [],
        "alerts": alerts,
        "team_activity": {k: v for k, v in team_activity.items()},
        "wip_per_assignee": {k: dict(v) for k, v in wip.items()},
        "qa_load": dict(qa_load),
        "off_goal_signals": off_goal_signals,
        "issues_snapshot": issues_snapshot,
        "start_scope": {"total": start_total, "done": start_done, "cancelled": start_cancelled},
        "inflow_count": len(inflow), "outflow_count": len(outflow),
        "goal_progress": {"done": goal_done, "total": goal_total},
        "goal_task_keys": sorted(GOAL_TASK_KEYS),
        "sprint_task_keys": sorted(now_keys),
        "missing_goal_keys": missing_goal_keys,
    }

    with open(args.out, 'w') as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)

    # Компактный stdout-итог
    print(f"Sprint {SPRINT['name']} (id={SPRINT['id']}), day {day_of_sprint}/{total_work_days}")
    print(f"Issues: {len(issues)} (baseline: {len(baseline['issues']) if baseline else 0})")
    print(f"Inflow: {len(inflow)} {inflow}, Outflow: {len(outflow)} {outflow}")
    print(f"Transitions: {len(transitions)}, Desc edits: {len(description_edits)}")
    print(f"Start scope: {start_done}/{start_total} done, {start_cancelled} cancelled")
    print(f"Goal progress: {goal_done}/{goal_total}")
    print(f"Alerts: {len(alerts)} (by level: {Counter(a['level'] for a in alerts)})")
    print(f"Off-goal signals: {len(off_goal_signals)}")
    ktlo_missing_cnt = sum(1 for s in issues_snapshot if not s.get('category'))
    print(f"KTLO not filled: {ktlo_missing_cnt}")
    if missing_goal_keys:
        print(f"Missing goal keys (fetch via jira_get_issue): {missing_goal_keys}")
    print(f"Wrote {args.out}")
    if not baseline:
        if day_of_sprint == 1:
            print(f"INFO: день 1 спринта, baseline не используется (inflow=0, все задачи — стартовый скоуп)")
        else:
            print(f"WARNING: baseline {baseline_path} not found — no diff, no goals")


if __name__ == '__main__':
    main()
