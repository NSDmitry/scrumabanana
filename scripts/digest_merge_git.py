#!/usr/bin/env python3
"""
digest_merge_git.py — склейка JSON-выходов batch-subagent'ов в git_activity и
дописывание git-derived алертов в digest_data.json.

Вход:
  --data PATH          (по умолчанию /tmp/digest_data.json — должен существовать)
  --gitlab-dir DIR     (по умолчанию /tmp; ожидает digest_gitlab_<jira_username>.json)
  --window-start ISO   (start_msk; default — yesterday 10:00 TZ)
  --window-end ISO     (end_msk; default — today 10:00 TZ)

Выход: перезапись --data с добавленным git_activity и расширенным alerts.
"""
import argparse
import json
import os
import sys
from collections import defaultdict, Counter
from datetime import datetime, timedelta, date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from jira_time import TZ  # noqa: E402

TICKET_RE = config.ticket_re()
APPROVED_AGE_THRESHOLD = 14400
GOAL_UNRESOLVED_AGE_THRESHOLD = 32400

# Команда мерджит MR только после прохождения задачей статуса Test.
# Workflow: approve → Ready to Test → Test → Ready to Prod → merge.
# Поэтому approved_not_merged алертим только если задача УЖЕ прошла Test.
TEST_PASSED_STATUSES = config.statuses("test_passed")

DEVS = config.usernames("dev")
DONE_STATUSES = config.done_statuses()
MOBILE_DONE_EXTRA = config.statuses("mobile_done_extra")
TERMINAL_STATUSES = DONE_STATUSES | {config.jira()["statuses"]["cancelled"]}
DEV_STATUSES = config.statuses("dev")
CR_STATUSES = config.statuses("code_review")
POST_DEV_STATUSES = config.statuses("ready_to_test") | config.statuses("test") | config.statuses("ready_to_prod")
GIT_WINDOW = config.load()["gitlab"]["working_day_window"]


def previous_workday(d: date) -> date:
    if d.weekday() == 0:
        return d - timedelta(days=3)
    return d - timedelta(days=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='/tmp/digest_data.json')
    ap.add_argument('--gitlab-dir', default='/tmp')
    ap.add_argument('--window-start', default=None)
    ap.add_argument('--window-end', default=None)
    args = ap.parse_args()

    with open(args.data) as f:
        data = json.load(f)

    today = date.fromisoformat(data['today'])
    if args.window_start:
        window_start_msk = args.window_start
    else:
        window_start_msk = datetime.combine(previous_workday(today), datetime.min.time(), tzinfo=TZ).replace(hour=GIT_WINDOW["start_hour"]).isoformat()
    if args.window_end:
        window_end_msk = args.window_end
    else:
        window_end_msk = datetime.combine(today, datetime.min.time(), tzinfo=TZ).replace(hour=GIT_WINDOW["end_hour"]).isoformat()

    sprint_task_keys = set(data.get('sprint_task_keys') or [s['key'] for s in data['issues_snapshot']])
    goal_task_keys = set(data.get('goal_task_keys') or [k for g in data['goals'] for k in g['task_keys']])
    goal_by_key = {k: g['id'] for g in data['goals'] for k in g['task_keys']}

    by_author = {}
    by_ticket = defaultdict(lambda: {"commits": 0, "mrs": [], "authors": set()})
    after_hours = []
    approved_pending = []
    goal_unresolved = []

    for jira_user in DEVS:
        path = os.path.join(args.gitlab_dir, f'digest_gitlab_{jira_user}.json')
        if not os.path.exists(path):
            print(f"WARNING: {path} not found, skipping {jira_user}")
            continue
        with open(path) as f:
            d = json.load(f)
        commits = d.get('commits', [])
        mr_events = d.get('mr_events', [])
        tickets = set()
        for c in commits:
            for t in c.get('tickets', []) or []:
                tickets.add(t)
                by_ticket[t]['commits'] += 1
                by_ticket[t]['authors'].add(jira_user)
        for m in mr_events:
            for t in m.get('tickets', []) or []:
                tickets.add(t)
                by_ticket[t]['mrs'].append({"iid": m['iid'], "state": m.get('state')})
                by_ticket[t]['authors'].add(jira_user)
        by_author[jira_user] = {
            "gitlab_username": d.get('gitlab_username'),
            "commits_count": len(commits),
            "mr_events_count": len(mr_events),
            "tickets": sorted(tickets),
            "commits": commits, "mr_events": mr_events,
        }
        ah_commits = [c for c in commits if c.get('is_after_hours')]
        if ah_commits:
            tk = set()
            last_ts = None
            for c in ah_commits:
                for t in c.get('tickets', []) or []:
                    tk.add(t)
                ts = c.get('ts_msk')
                if last_ts is None or (ts and ts > last_ts):
                    last_ts = ts
            after_hours.append({"author": jira_user, "commits_count": len(ah_commits),
                                "tickets": sorted(tk), "last_ts_msk": last_ts, "commits": ah_commits})
        for amr in d.get('open_mrs', {}).get('approved_pending_merge', []):
            if (amr.get('approved_age_work_sec') or 0) >= APPROVED_AGE_THRESHOLD:
                tickets_l = amr.get('tickets', []) or []
                is_goal = any(t in goal_task_keys for t in tickets_l)
                gid = next((goal_by_key[t] for t in tickets_l if t in goal_by_key), None)
                # Проверяем, прошла ли хотя бы одна связанная задача статус Test
                past_test = False
                ticket_statuses = []
                for tk in tickets_l:
                    snap = next((s for s in data['issues_snapshot'] if s['key'] == tk), None)
                    if snap:
                        ticket_statuses.append({"ticket": tk, "status": snap['status']})
                        if snap['status'] in TEST_PASSED_STATUSES:
                            past_test = True
                approved_pending.append({**amr, "author": jira_user, "is_goal": is_goal,
                                         "goal_id": gid, "past_test": past_test,
                                         "ticket_statuses": ticket_statuses})
        for gt in d.get('open_mrs', {}).get('goal_unresolved_threads', []):
            if (gt.get('last_reviewer_note_age_work_sec') or 0) >= GOAL_UNRESOLVED_AGE_THRESHOLD \
               or (gt.get('waiting_on_author_count') or 0) >= 2:
                ticket = gt.get('ticket')
                gid = goal_by_key.get(ticket)
                goal_unresolved.append({**gt, "author": jira_user, "goal_id": gid})

    for v in by_ticket.values():
        v['authors'] = sorted(v['authors'])

    # Cross-check
    transitions = data['transitions']
    trans_by_ticket = defaultdict(list)
    for t in transitions:
        trans_by_ticket[t['key']].append(t)

    matched = []
    git_ahead = []
    jira_ahead = []
    out_of_sprint = []

    for ticket, info in by_ticket.items():
        snap = next((s for s in data['issues_snapshot'] if s['key'] == ticket), None)
        if ticket not in sprint_task_keys:
            out_of_sprint.append({"ticket": ticket, "commits": info['commits'],
                                  "author": info['authors'][0] if info['authors'] else None,
                                  "mrs": info['mrs']})
            continue
        if ticket in trans_by_ticket:
            for t in trans_by_ticket[ticket]:
                matched.append({"ticket": ticket, "transition": f"{t['from']}→{t['to']}",
                                "commits": info['commits'], "mrs": info['mrs'],
                                "author": info['authors'][0] if info['authors'] else None})
        else:
            status = snap['status'] if snap else None
            # git_ahead имеет смысл только если задача ещё НЕ закрыта: код движется,
            # а Jira отстаёт. Для уже завершённых/отменённых задач коммиты — это
            # пост-мердж/CI, двигать нечего → не алертим.
            is_terminal = status in TERMINAL_STATUSES or \
                          (snap and config.is_mobile(snap.get('stack')) and status in MOBILE_DONE_EXTRA)
            if not is_terminal:
                git_ahead.append({"ticket": ticket, "jira_status": status,
                                  "commits": info['commits'], "mrs_count": len(info['mrs']),
                                  "author": info['authors'][0] if info['authors'] else None,
                                  "signal": "no Jira transition for this ticket today"})

    for ticket, ts_list in trans_by_ticket.items():
        if ticket not in by_ticket:
            for t in ts_list:
                if t['from'] in DEV_STATUSES and t['to'] in CR_STATUSES:
                    snap = next((s for s in data['issues_snapshot'] if s['key'] == ticket), None)
                    jira_ahead.append({"ticket": ticket, "transition": f"{t['from']}→{t['to']}",
                                       "author": snap['assignee'] if snap else None})

    # MR merged but Jira still pre-RTT
    for ticket, info in by_ticket.items():
        if ticket not in sprint_task_keys:
            continue
        snap = next((s for s in data['issues_snapshot'] if s['key'] == ticket), None)
        if not snap:
            continue
        has_merged_mr = any(m.get('state') == 'merged' for m in info['mrs'])
        is_done_now = snap['status'] in DONE_STATUSES or \
                      (config.is_mobile(snap.get('stack')) and snap['status'] in MOBILE_DONE_EXTRA)
        if has_merged_mr and not is_done_now and snap['status'] not in POST_DEV_STATUSES:
            already = any(g['ticket'] == ticket for g in git_ahead)
            if not already:
                git_ahead.append({"ticket": ticket, "jira_status": snap['status'],
                                  "commits": info['commits'], "mrs_count": len(info['mrs']),
                                  "author": info['authors'][0] if info['authors'] else None,
                                  "signal": "merged MR but Jira still pre-RTT"})

    git_activity = {
        "window": {"start_msk": window_start_msk, "end_msk": window_end_msk},
        "by_author": by_author,
        "by_ticket": {k: dict(v) for k, v in by_ticket.items()},
        "cross_check": {"matched": matched, "git_ahead_of_jira": git_ahead,
                        "jira_ahead_of_git": jira_ahead, "out_of_sprint": out_of_sprint},
        "after_hours": after_hours,
        "open_mrs": {"approved_pending_merge": approved_pending, "goal_unresolved_threads": goal_unresolved},
    }
    data['git_activity'] = git_activity

    # Git-derived alerts
    for ap in approved_pending:
        # По workflow команды merge происходит ПОСЛЕ Test, не сразу после approve.
        # Поэтому алертим, только если задача уже прошла Test.
        if not ap.get('past_test'):
            continue
        data['alerts'].append({"level": "orange", "type": "approved_not_merged",
            "iid": ap['iid'], "title": ap.get('title'), "tickets": ap.get('tickets'),
            "author": ap['author'], "approved_age_sec": ap['approved_age_work_sec'],
            "web_url": ap.get('web_url')})
    for gu in goal_unresolved:
        data['alerts'].append({"level": "orange", "type": "goal_mr_unresolved",
            "iid": gu['iid'], "title": gu.get('title'), "ticket": gu.get('ticket'),
            "goal_id": gu.get('goal_id'), "author": gu['author'],
            "unresolved_count": gu.get('unresolved_count'),
            "waiting_on_author_count": gu.get('waiting_on_author_count'),
            "last_age_sec": gu.get('last_reviewer_note_age_work_sec'),
            "web_url": gu.get('web_url')})
    for ga in git_ahead:
        if ga['commits'] >= 3 or ga.get('signal') == "merged MR but Jira still pre-RTT":
            data['alerts'].append({"level": "orange", "type": "git_ahead_jira",
                "ticket": ga['ticket'], "jira_status": ga['jira_status'],
                "commits": ga['commits'], "author": ga['author'], "signal": ga['signal']})
    for oos in out_of_sprint:
        if oos['commits'] >= 3:
            data['alerts'].append({"level": "yellow", "type": "out_of_sprint",
                "ticket": oos['ticket'], "commits": oos['commits'], "author": oos['author']})
    for ah in after_hours:
        data['alerts'].append({"level": "yellow", "type": "after_hours",
            "author": ah['author'], "commits_count": ah['commits_count'],
            "tickets": ah['tickets'], "last_ts_msk": ah['last_ts_msk']})

    with open(args.data, 'w') as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)

    print(f"Git activity merged:")
    for u, v in by_author.items():
        print(f"  {u}: {v['commits_count']}c, {v['mr_events_count']}mr")
    print(f"Cross-check: matched={len(matched)}, git_ahead={len(git_ahead)}, "
          f"jira_ahead={len(jira_ahead)}, out_of_sprint={len(out_of_sprint)}")
    print(f"After-hours: {len(after_hours)}, Approved-pending: {len(approved_pending)}, "
          f"Goal-unresolved: {len(goal_unresolved)}")
    print(f"Total alerts now: {len(data['alerts'])}")


if __name__ == '__main__':
    main()
