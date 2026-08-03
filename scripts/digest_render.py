#!/usr/bin/env python3
"""
digest_render.py — рендер markdown-отчёта и JSON-снепшота из /tmp/digest_data.json.

Вход:
  --data PATH       (по умолчанию /tmp/digest_data.json)
  --out-dir DIR     (по умолчанию output/daily_digest относительно корня проекта)

Выход: report{TODAY}.md и report{TODAY}.json в --out-dir.
"""
import argparse
import json
import os
import sys
from datetime import datetime
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from jira_time import TZ  # noqa: E402

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEVS = config.usernames("dev")
TESTERS = config.usernames("qa")
DONE_STATUSES = config.done_statuses()
MOBILE_DONE_EXTRA = config.statuses("mobile_done_extra")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='/tmp/digest_data.json')
    ap.add_argument('--out-dir', default=os.path.join(PROJECT_ROOT, 'output', 'daily_digest'))
    args = ap.parse_args()

    with open(args.data) as f:
        d = json.load(f)

    issues = d['issues_snapshot']
    issues_by_key = {i['key']: i for i in issues}
    today = d['today']
    baseline_date = d['baseline_date']

    def link(key, summary=None):
        if summary is None:
            snap = issues_by_key.get(key)
            summary = snap['summary'] if snap else ''
        if summary and len(summary) > 60:
            summary = summary[:57].rstrip() + '...'
        if summary:
            return f"[{key}: {summary}]({config.browse_url(key)})"
        return f"[{key}]({config.browse_url(key)})"

    def fmt_hours(sec):
        h = sec / 3600
        if h < 1:
            return f"{int(sec/60)}м"
        if h < 10:
            return f"{h:.1f}ч"
        return f"{int(h)}ч"

    def fmt_work_hours(sec):
        h = sec / 3600
        if h < 9:
            return f"{h:.1f}ч раб"
        dd = h / 9
        return f"{dd:.1f}д раб"

    ga_local = d.get('git_activity')

    def goal_mr_info(key):
        """Краткий статус MR для задачи цели (или пусто)."""
        if not ga_local:
            return ""
        for gu in ga_local.get('open_mrs', {}).get('goal_unresolved_threads', []):
            if gu.get('ticket') == key:
                iid = gu['iid']
                url = gu['web_url']
                unc = gu.get('unresolved_count', 0)
                wfa = gu.get('waiting_on_author_count', 0)
                wfa_str = f", ждёт автора" if wfa else ""
                return f" — MR [!{iid}]({url}) CR, {unc} unresolved{wfa_str}"
        for ap in ga_local.get('open_mrs', {}).get('approved_pending_merge', []):
            if key in (ap.get('tickets') or []):
                iid = ap['iid']
                url = ap['web_url']
                age = fmt_work_hours(ap.get('approved_age_work_sec', 0))
                return f" — MR [!{iid}]({url}) approved, {age} ждёт merge"
        bt = ga_local.get('by_ticket', {}).get(key)
        if bt and bt.get('mrs'):
            mrs = bt['mrs']
            latest = mrs[-1]
            return f" — MR !{latest['iid']} `{latest.get('state','?')}`"
        return ""

    # Сигналы для дейлика (используются в секциях 1 TL;DR и 11 «Что спросить»)
    goal_text_by_id = {g['id']: g['text'] for g in d['goals']}
    signals_all = []
    for a in d['alerts']:
        t = a['type']
        if t == 'off_goal':
            gt = goal_text_by_id.get(a['goal_id'], '')[:60]
            signals_all.append((1, f"🔴 `{a['assignee']}` — взял {link(a['active_key'], a['active_summary'])} (не цель), при этом {link(a['goal_key'], a['goal_summary'])} ({a['goal_id']}: {gt}) свободна"))
        elif t == 'approved_not_merged':
            ticket = a['tickets'][0] if a['tickets'] else None
            signals_all.append((2, f"🟠 `{a['author']}` — [!{a['iid']}]({a['web_url']}) {link(ticket) if ticket else ''} approved {fmt_work_hours(a['approved_age_sec'])} назад, не merged — мерджим сегодня?"))
        elif t == 'goal_mr_unresolved':
            signals_all.append((3, f"🟠 `{a['author']}` — [!{a['iid']}]({a['web_url']}) {link(a['ticket'])} ({a['goal_id']}) — {a['unresolved_count']} нерешённых тредов, ревьюер ждёт ответа автора"))
        elif t == 'cr_long':
            signals_all.append((4, f"🟠 `{a['assignee']}` — {link(a['key'])} висит в CR {fmt_hours(a['time_sec'])}, кому ревью?"))
        elif t == 'rtt_long':
            signals_all.append((5, f"🟠 `{a['assignee']}` — {link(a['key'])} висит в RTT {fmt_hours(a['time_sec'])}"))
        elif t == 'git_ahead_jira':
            signals_all.append((6, f"🟠 `{a['author']}` — {a['commits']} коммитов в {link(a['ticket'])}, но в Jira всё ещё `{a['jira_status']}` — двигаем дальше?"))
        elif t == 'wip_overload':
            keys_str = ", ".join(link(x['key']) for x in a['keys'])
            signals_all.append((7, f"🟡 `{a['assignee']}` — {a['dev_count']} задачи в DEV ({keys_str}), приоритет?"))
        elif t == 'out_of_sprint':
            signals_all.append((8, f"🟡 `{a['author']}` — {a['commits']} коммитов в [{a['ticket']}]({config.browse_url(a['ticket'])}) (вне спринта) — ad-hoc или добавить?"))
        elif t == 'after_hours':
            last_t = a['last_ts_msk'][11:16] if a.get('last_ts_msk') else '-'
            tlinks = ", ".join(link(k) if k in issues_by_key else f"[{k}]({config.browse_url(k)})" for k in a['tickets']) if a.get('tickets') else '(без тикета)'
            signals_all.append((9, f"🟡 `{a['author']}` — поздняя активность (после 19:00 МСК), последний коммит {last_t} на {tlinks} — горящий таск?"))
    signals_all.sort(key=lambda x: x[0])

    lines = []
    sp = d['sprint']
    lines.append(f"# Daily Digest - {today}")
    lines.append(f"Спринт: {sp['name']} | День {sp['day_of_sprint']} из {sp['total_work_days']} рабочих | Сравнение с: {baseline_date} 11:00 МСК")
    lines.append("")

    # 1. TL;DR
    ss_pre = d['start_scope']
    gp_pre = d['goal_progress']
    day_pct_pre = (sp['day_of_sprint'] - 1) / sp['total_work_days'] * 100 if sp['total_work_days'] else 0
    goal_pct_pre = gp_pre['done'] / gp_pre['total'] * 100 if gp_pre['total'] else 0
    if goal_pct_pre >= day_pct_pre - 10:
        goal_emoji_pre = "🟢"
    elif goal_pct_pre >= day_pct_pre - 25:
        goal_emoji_pre = "🟡"
    else:
        goal_emoji_pre = "🔴"
    behind_pre = [g for g in d['goals'] if g['status'] == 'behind']

    lines.append("## 1. TL;DR")
    lines.append("")
    lines.append(f"День {sp['day_of_sprint']}/{sp['total_work_days']} ({day_pct_pre:.0f}% времени), по целям {gp_pre['done']}/{gp_pre['total']} ({goal_pct_pre:.0f}%) {goal_emoji_pre} — главная метрика")
    if behind_pre:
        names = ", ".join(g['id'] for g in behind_pre)
        suffix = "все цели" if len(behind_pre) == len(d['goals']) else f"{len(behind_pre)} из {len(d['goals'])} целей"
        lines.append(f"Behind: {names} ({suffix}).")
    if d.get('off_goal_signals'):
        s = d['off_goal_signals'][0]
        lines.append(f"`{s['dev']}` параллелит на не-целевой задаче ({link(s['active_key'])}), при этом goal-задача {link(s['goal_key'])} ({s['goal_id']}) свободна.")
    n_ah_pre = len(ga_local['after_hours']) if ga_local else 0
    if n_ah_pre:
        lines.append(f"Поздняя активность у {n_ah_pre} разработчиков — следить за выгоранием.")
    lines.append("")
    lines.append("**Топ вопросов на дейлике:**")
    lines.append("")
    if signals_all:
        for _, s in signals_all[:5]:
            lines.append(f"- {s}")
    else:
        lines.append("- _Острых сигналов нет_")
    lines.append("")

    # 2. Goals
    lines.append("## 2. Цели спринта")
    lines.append("")
    status_emoji = {"done": "✅", "on_track": "🟢", "at_risk": "🟡", "behind": "🔴"}
    for g in d['goals']:
        emoji = status_emoji.get(g['status'], '⚪')
        pct = g['pct']
        lines.append(f"{emoji} **{g['id']}: {g['text']}** - {g['done']}/{g['total']} задач готово ({pct:.0f}%)")
        for k in g['task_keys']:
            snap = issues_by_key.get(k)
            if snap:
                stack = snap.get('stack') or '-'
                mark = " ✅" if (snap['status'] in DONE_STATUSES or (config.is_mobile(snap.get('stack')) and snap['status'] in MOBILE_DONE_EXTRA)) else ""
                mr_info = goal_mr_info(k)
                lines.append(f"  - {link(k)} [{stack}] - {snap['status']}{mark}{mr_info}")
        lines.append("")

    goal_keys = {k for g in d['goals'] for k in g['task_keys']}
    non_goal = [i for i in issues if i['key'] not in goal_keys]
    st_count = Counter(i['status'] for i in non_goal)
    parts = [f"{s} {c}" for s, c in sorted(st_count.items(), key=lambda x: -x[1])]
    lines.append(f"**Вне целей:** {len(non_goal)} задач ({', '.join(parts)})")
    lines.append("")

    # 3. Progress
    ss = d['start_scope']
    gp = d['goal_progress']
    day_pct = (sp['day_of_sprint'] - 1) / sp['total_work_days'] * 100 if sp['total_work_days'] else 0
    done_pct = ss['done'] / ss['total'] * 100 if ss['total'] else 0
    done_pct_no_cancel = ss['done'] / (ss['total'] - ss['cancelled']) * 100 if (ss['total'] - ss['cancelled']) else 0
    goal_pct = gp['done'] / gp['total'] * 100 if gp['total'] else 0
    rate = ss['done'] / sp['day_of_sprint'] if sp['day_of_sprint'] else 0
    proj = int(round(rate * sp['total_work_days'])) if sp['total_work_days'] else 0

    lines.append("## 3. Прогресс спринта")
    lines.append("")
    lines.append(f"День {sp['day_of_sprint']} из {sp['total_work_days']} рабочих ({day_pct:.0f}% времени)")
    lines.append(f"Готово (от стартовых {ss['total']}): {ss['done']} / {ss['total']} задач ({done_pct:.0f}%)")
    lines.append(f"Без Cancelled:                        {ss['done']} / {ss['total'] - ss['cancelled']} задач ({done_pct_no_cancel:.0f}%)")
    goal_emoji = " 🔴" if goal_pct < day_pct - 25 else (" 🟡" if goal_pct < day_pct - 10 else "")
    lines.append(f"По целям:                             {gp['done']} / {gp['total']} задач ({goal_pct:.0f}%){goal_emoji}  <- главная метрика")
    lines.append(f"Темп: при текущем ~{rate:.1f} задачи/день закроем ~{proj} из {ss['total']} к концу спринта")
    lines.append("")
    if d['inflow_count'] or d['outflow_count']:
        lines.append(f"За сутки влетело +{d['inflow_count']} задач, покинули {d['outflow_count']}")
        lines.append("")

    # 4. Status summary
    lines.append("## 4. Сводка по статусам")
    lines.append("")
    lines.append("| Статус | Сейчас | Было | Δ |")
    lines.append("|---|---|---|---|")
    all_statuses = sorted(set(d['status_now'].keys()) | set(d['status_prev'].keys()))
    for s in all_statuses:
        n = d['status_now'].get(s, 0)
        p = d['status_prev'].get(s, 0)
        if n == 0 and p == 0:
            continue
        delta = n - p
        delta_s = f"+{delta}" if delta > 0 else (f"{delta}" if delta < 0 else "0")
        lines.append(f"| {s} | {n} | {p} | {delta_s} |")
    lines.append("")

    # 4.5 KTLO not filled
    ktlo_missing = [i for i in issues if not i.get('category')]
    lines.append("## 4.5. Незаполнен KTLO (тип задачи)")
    lines.append("")
    if not ktlo_missing:
        lines.append(f"_Все задачи спринта классифицированы (`{config.field('category')}` заполнен)._")
    else:
        lines.append(
            f"Задач без значения `{config.field('category')}`: **{len(ktlo_missing)}** из {len(issues)} "
            f"- нужно проставить тип задачи на груминге."
        )
        lines.append("")
        lines.append("| Задача | Статус | Исполнитель | Стек |")
        lines.append("|---|---|---|---|")
        for i in sorted(ktlo_missing, key=lambda x: x['key']):
            asg = f"`{i['assignee']}`" if i.get('assignee') else "-"
            stack = i.get('stack') or "-"
            lines.append(f"| {link(i['key'])} | {i['status']} | {asg} | {stack} |")
    lines.append("")

    # 5. Movement
    lines.append("## 5. Движение задач")
    lines.append("")
    lines.append("### Переходы статусов")
    lines.append("")
    if d['transitions']:
        lines.append("| Задача | Переход | Кем |")
        lines.append("|---|---|---|")
        for t in d['transitions']:
            lines.append(f"| {link(t['key'])} | {t['from']} -> {t['to']} | `{t['by']}` |")
    else:
        lines.append("_Нет_")
    lines.append("")

    lines.append("### Inflow")
    lines.append("")
    if d['inflow']:
        for k in d['inflow']:
            lines.append(f"- {link(k)}")
    else:
        lines.append("_Нет_")
    lines.append("")

    lines.append("### Outflow")
    lines.append("")
    if d['outflow']:
        for k in d['outflow']:
            lines.append(f"- {link(k)}")
    else:
        lines.append("_Нет_")
    lines.append("")

    lines.append("### Правки описания")
    lines.append("")
    if d['description_edits']:
        for de in d['description_edits']:
            lines.append(f"- {link(de['key'])} - `{de['by']}`")
    else:
        lines.append("_Нет_")
    lines.append("")

    lines.append("### Новые комментарии")
    lines.append("")
    lines.append("_Данных не получено (MCP-сервер не отдаёт `comment` через jira_search)._")
    lines.append("")

    # 6. WIP
    lines.append("## 6. WIP / загрузка команды")
    lines.append("")
    lines.append("| Разработчик | DEV | CR | RTT | Сигнал |")
    lines.append("|---|---|---|---|---|")
    for dev in DEVS:
        w = d['wip_per_assignee'].get(dev, {"DEV":0,"CR":0,"RTT":0,"DEV_keys":[],"CR_keys":[],"RTT_keys":[]})
        signal = "-"
        if w['DEV'] > 1:
            keys_str = ", ".join(link(x['key']) for x in w['DEV_keys'])
            signal = f"🔴 >1 в DEV ({keys_str})"
        elif w['DEV'] == 0:
            signal = "🟡 пусто в DEV"
        lines.append(f"| `{dev}` | {w['DEV']} | {w['CR']} | {w['RTT']} | {signal} |")
    lines.append("")
    lines.append("**Тестировщики:**")
    lines.append("")
    lines.append("| Тестировщик | Test | Сигнал |")
    lines.append("|---|---|---|")
    for t in TESTERS:
        n = d['qa_load'].get(t, 0)
        sig = "🟡 пусто в Test" if n == 0 else "-"
        lines.append(f"| `{t}` | {n} | {sig} |")
    lines.append("")

    # 7. Alerts
    lines.append("## 7. Алерты 🚨")
    lines.append("")
    alerts = d['alerts']

    def render_alert(a):
        t = a['type']
        if t == 'cr_long':
            return f"🟠 **Code Review > 1 дня**: {link(a['key'])} у `{a['assignee']}` - {fmt_hours(a['time_sec'])} в Code Review"
        if t == 'rtt_long':
            return f"🟠 **Ready to Test > 1 дня**: {link(a['key'])} у `{a['assignee']}` - {fmt_hours(a['time_sec'])} в RTT"
        if t == 'wip_overload':
            keys_str = ", ".join(link(x['key']) for x in a['keys'])
            return f"🟡 **WIP-перегруз**: `{a['assignee']}` - {a['dev_count']} в DEV ({keys_str})"
        if t == 'wip_empty_dev':
            return f"🟡 **Простой**: `{a['assignee']}` - 0 в DEV"
        if t == 'wip_empty_test':
            return f"🟡 **Пустой Test**: `{a['assignee']}`"
        if t == 'off_goal':
            gtext = next((g['text'] for g in d['goals'] if g['id'] == a['goal_id']), '')
            return (f"🔴 **Не работает над целью**: `{a['assignee']}` сейчас в {a['active_status']} на "
                    f"{link(a['active_key'], a['active_summary'])} (не цель), при этом "
                    f"{link(a['goal_key'], a['goal_summary'])} ({a['goal_id']}: {gtext[:60]}) лежит в Backlog не заблокирована - спросить почему")
        if t == 'approved_not_merged':
            ticket = a['tickets'][0] if a['tickets'] else None
            tlink = link(ticket) if ticket else ''
            return (f"🟠 **Approved, не merged**: `{a['author']}` - [!{a['iid']}]({a['web_url']}) {tlink} "
                    f"approved {fmt_work_hours(a['approved_age_sec'])} назад, не merged. Кому жмём merge?")
        if t == 'goal_mr_unresolved':
            return (f"🟠 **Goal-MR с unresolved threads**: `{a['author']}` - [!{a['iid']}]({a['web_url']}) {link(a['ticket'])} "
                    f"({a['goal_id']}) - {a['unresolved_count']} нерешённых тредов, {a['waiting_on_author_count']} ждут ответа автора, "
                    f"последний коммент ревьюера {fmt_work_hours(a['last_age_sec'])} назад. Автор ответит?")
        if t == 'git_ahead_jira':
            return (f"🟠 **Git ушёл вперёд Jira**: `{a['author']}` - {a['commits']} коммитов в {link(a['ticket'])} вчера, "
                    f"в Jira статус `{a['jira_status']}` ({a['signal']})")
        if t == 'out_of_sprint':
            return f"🟡 **Out-of-sprint работа**: `{a['author']}` - {a['commits']} коммитов в {link(a['ticket'])} (вне спринта)"
        if t == 'after_hours':
            last_t = a['last_ts_msk'][11:16] if a.get('last_ts_msk') else '-'
            tlinks = ", ".join(link(k) for k in a['tickets']) if a.get('tickets') else '(без тикета)'
            return f"🟡 **Переработка**: `{a['author']}` - {a['commits_count']} коммитов после 19:00 МСК (последний {last_t}) на {tlinks}"
        return f"🔵 {t}: {a}"

    # Группируем wip_empty_dev и wip_empty_test в по одной строке
    wip_empty_dev_list = [a['assignee'] for a in alerts if a.get('type') == 'wip_empty_dev']
    wip_empty_test_list = [a['assignee'] for a in alerts if a.get('type') == 'wip_empty_test']
    other_alerts = [a for a in alerts if a.get('type') not in ('wip_empty_dev', 'wip_empty_test')]

    priority = {'red':0,'orange':1,'yellow':2}
    alerts_sorted = sorted(other_alerts, key=lambda a: (priority.get(a.get('level'),9), a.get('type','')))
    for a in alerts_sorted:
        lines.append(f"- {render_alert(a)}")
    if wip_empty_dev_list:
        devs_str = ", ".join(f"`{x}`" for x in wip_empty_dev_list)
        lines.append(f"- 🟡 **Простой в DEV** (0 задач): {devs_str}")
    if wip_empty_test_list:
        users_str = ", ".join(f"`{x}`" for x in wip_empty_test_list)
        lines.append(f"- 🟡 **Пустой Test**: {users_str}")
    lines.append("")

    # 8. QA
    lines.append("## 8. QA-статус")
    lines.append("")
    test_issues = [i for i in issues if i['status'] == 'Test']
    if test_issues:
        lines.append("| Задача | QA-инженер | Время в Test |")
        lines.append("|---|---|---|")
        for i in test_issues:
            qa = i.get('qa_engineer') or '-'
            t_str = fmt_hours(i['time_in_current_status_sec']) if i['time_in_current_status_sec'] else '-'
            lines.append(f"| {link(i['key'])} | `{qa}` | {t_str} |")
    else:
        lines.append("_Задач в Test нет_")
    lines.append("")

    # 9. React deploy
    lines.append("## 9. React deploy queue")
    lines.append("")
    react_rtp = [i for i in issues if i.get('stack') == 'React' and i['status'] == 'Ready to Prod']
    if react_rtp:
        for i in react_rtp:
            t_str = fmt_hours(i['time_in_current_status_sec']) if i['time_in_current_status_sec'] else '-'
            lines.append(f"- {link(i['key'])} - {t_str} в RTP")
    else:
        lines.append("_React задач в Ready to Prod нет_")
    lines.append("")

    # 9.5 GitLab
    ga = d.get('git_activity')
    if ga:
        lines.append("## 9.5. GitLab активность (за рабочий день)")
        lines.append("")
        lines.append(f"Окно: {ga['window']['start_msk']} - {ga['window']['end_msk']}")
        lines.append("")
        lines.append("### 9.5.1. Сводка по разработчикам")
        lines.append("")
        lines.append("| Разработчик | Коммитов | MR-события | Тикеты |")
        lines.append("|---|---|---|---|")
        for dev in DEVS:
            info = ga['by_author'].get(dev, {})
            cc = info.get('commits_count', 0)
            me = info.get('mr_events_count', 0)
            if cc == 0 and me == 0:
                continue
            mrs = info.get('mr_events', [])
            ac = Counter(m.get('action') for m in mrs)
            me_str = f"{me} (opened: {ac.get('opened',0)}, merged: {ac.get('merged',0)}, closed: {ac.get('closed',0)}, updated: {ac.get('updated',0)})"
            tickets = info.get('tickets', [])
            tlinks = ", ".join(link(t) if t in issues_by_key else f"[{t}]({config.browse_url(t)})" for t in tickets)
            lines.append(f"| `{dev}` | {cc} | {me_str} | {tlinks} |")
        lines.append("")

        lines.append("### 9.5.2. Сверка git ↔ jira")
        lines.append("")
        cc = ga['cross_check']
        if cc['matched']:
            lines.append("**✅ Совпадает (коммиты ↔ переход статуса):**")
            lines.append("")
            seen = set()
            for m in cc['matched']:
                key = (m['ticket'], m['transition'])
                if key in seen:
                    continue
                seen.add(key)
                bt = ga['by_ticket'].get(m['ticket'], {})
                mrs_str = ", ".join(f"!{x['iid']} `{x['state']}`" for x in bt.get('mrs', []))
                lines.append(f"- `{m['author']}` - {link(m['ticket'])} {m['commits']} коммитов -> переход `{m['transition']}` ({mrs_str})")
            lines.append("")
        if cc['git_ahead_of_jira']:
            lines.append("**⚠️ Git ушёл вперёд Jira:**")
            lines.append("")
            for g in cc['git_ahead_of_jira']:
                lines.append(f"- `{g['author']}` - {link(g['ticket'])} {g['commits']} коммитов, в Jira `{g['jira_status']}` ({g['signal']})")
            lines.append("")
        if cc['jira_ahead_of_git']:
            lines.append("**⚠️ Jira ушла вперёд гита:**")
            lines.append("")
            for j in cc['jira_ahead_of_git']:
                lines.append(f"- `{j['author']}` - [{j['ticket']}]({config.browse_url(j['ticket'])}) переход `{j['transition']}`, но 0 коммитов в гите")
            lines.append("")
        if cc['out_of_sprint']:
            lines.append("**⚠️ Коммиты вне спринта:**")
            lines.append("")
            for o in cc['out_of_sprint']:
                lines.append(f"- `{o['author']}` - [{o['ticket']}]({config.browse_url(o['ticket'])}) {o['commits']} коммитов, тикета нет в текущем спринте")
            lines.append("")

        if ga['after_hours']:
            lines.append("### 9.5.3. Поздняя активность (after-hours)")
            lines.append("")
            for ah in ga['after_hours']:
                last_t = ah['last_ts_msk'][11:16] if ah.get('last_ts_msk') else '-'
                tlinks = ", ".join(link(k) if k in issues_by_key else f"[{k}]({config.browse_url(k)})" for k in ah['tickets']) if ah.get('tickets') else '(без тикета)'
                lines.append(f"- 🟡 `{ah['author']}` - {ah['commits_count']} коммитов после 19:00 МСК (последний {last_t}) на {tlinks}")
            lines.append("")

        if ga['open_mrs']['approved_pending_merge']:
            lines.append("### 9.5.4. Approved, ждёт мержа")
            lines.append("")
            lines.append("_По workflow merge идёт после Test. Оранжевым — реальный блокер; серым — задача ещё в QA-цикле, это норма._")
            lines.append("")
            aps = sorted(ga['open_mrs']['approved_pending_merge'], key=lambda x: -x.get('approved_age_work_sec', 0))
            for ap in aps:
                ticket = ap['tickets'][0] if ap['tickets'] else None
                tlink = link(ticket) if ticket else ''
                past_test = ap.get('past_test', False)
                # Соберём статусы связанных задач
                ticket_statuses = ap.get('ticket_statuses') or []
                if ticket_statuses:
                    status_str = ", ".join(f"{ts['ticket']}: {ts['status']}" for ts in ticket_statuses)
                else:
                    status_str = "статус задачи неизвестен"
                marker = "🟠" if past_test else "⚪"
                suffix = " — past Test, блокирует деплой" if past_test else " — ждёт Test, норма"
                lines.append(f"- {marker} [!{ap['iid']}]({ap['web_url']}) {tlink} (`{ap['author']}`) - approved {fmt_work_hours(ap['approved_age_work_sec'])} назад, не merged [{status_str}]{suffix}")
            lines.append("")

        if ga['open_mrs']['goal_unresolved_threads']:
            lines.append("### 9.5.5. Goal-MR с unresolved threads")
            lines.append("")
            for gu in ga['open_mrs']['goal_unresolved_threads']:
                ticket = gu['ticket']
                lines.append(f"- 🟠 [!{gu['iid']}]({gu['web_url']}) {link(ticket)} ({gu['goal_id']}, `{gu['author']}`) - "
                             f"{gu['unresolved_count']} нерешённых тредов, {gu['waiting_on_author_count']} ждут ответа автора, "
                             f"последний коммент ревьюера {fmt_work_hours(gu['last_reviewer_note_age_work_sec'])} назад")
            lines.append("")

    # 10. Team activity
    lines.append("## 10. Активность команды")
    lines.append("")
    ta = d['team_activity']
    ga_by_author = (ga or {}).get('by_author', {})
    any_activity = False
    for dev in DEVS:
        jira_act = ta.get(dev, {"transitions":[],"description_edits":[]})
        git_info = ga_by_author.get(dev, {})
        has_jira = jira_act['transitions'] or jira_act['description_edits']
        has_git = git_info.get('commits_count',0) > 0 or git_info.get('mr_events_count',0) > 0
        if not has_jira and not has_git:
            continue
        any_activity = True
        lines.append(f"### `{dev}`")
        lines.append("")
        if jira_act['transitions']:
            for t in jira_act['transitions']:
                lines.append(f"- {link(t['key'])} `{t['from']} -> {t['to']}`")
        if jira_act['description_edits']:
            for de in jira_act['description_edits']:
                lines.append(f"- ✏️ описание {link(de['key'])}")
        if has_git:
            lines.append(f"- 🔧 git: {git_info.get('commits_count',0)} коммитов / {git_info.get('mr_events_count',0)} MR-событий - см. секцию 9.5")
        lines.append("")
    if not any_activity:
        lines.append("_Активности не зафиксировано._")
        lines.append("")

    # 11. Что спросить
    lines.append("## 11. Что спросить на дейлике")
    lines.append("")
    if signals_all:
        for _, s in signals_all:
            lines.append(f"- {s}")
    else:
        lines.append("_Острых вопросов нет_")
    lines.append("")

    # 12. Риски и фокус
    lines.append("## 12. Риски и фокус")
    lines.append("")
    day = sp['day_of_sprint']
    total_days = sp['total_work_days'] or 1
    time_pct = round((day - 1) / total_days * 100) if total_days else 0
    start_done = d.get('start_scope', {}).get('done', 0)
    start_total = d.get('start_scope', {}).get('total', 0)
    done_pct = round(start_done / start_total * 100) if start_total else 0
    delta = done_pct - time_pct
    if delta >= -10:
        prog_icon = "✅"
    elif delta >= -25:
        prog_icon = "🟡"
    else:
        prog_icon = "🔴"
    gp = d.get('goal_progress') or {}
    lines.append(
        f"**Прогресс:** {prog_icon} день {day}/{sp['total_work_days']} ({time_pct}% времени), "
        f"готово {start_done}/{start_total} ({done_pct}%), "
        f"цели {gp.get('done',0)}/{gp.get('total',0)}"
    )
    lines.append("")

    severity = {'red': 0, 'orange': 1, 'yellow': 2}
    top_alerts = sorted(d.get('alerts') or [], key=lambda a: severity.get(a.get('level'), 9))[:5]
    if top_alerts:
        lines.append("**Главные риски:**")
        for a in top_alerts:
            lines.append(f"- {render_alert(a)}")
        lines.append("")

    done_status_set = DONE_STATUSES
    mobile_done = config.done_statuses(mobile=True)
    def _is_done(snap):
        if not snap:
            return False
        if config.is_mobile(snap.get('stack')):
            return snap['status'] in mobile_done
        return snap['status'] in done_status_set

    focus_items = []
    for og in d.get('off_goal_signals') or []:
        gtext = next((g['text'] for g in d.get('goals') or [] if g['id'] == og.get('goal_id')), '')
        gtext_short = (gtext[:60] + '...') if len(gtext) > 60 else gtext
        focus_items.append(
            f"`{og['dev']}` переключить с {link(og['active_key'], og.get('active_summary'))} "
            f"→ {link(og['goal_key'], og.get('goal_summary'))} ({og.get('goal_id','')}{': '+gtext_short if gtext_short else ''})"
        )
    qa_pipeline = {"Ready to Test", "Test"}
    for g in d.get('goals') or []:
        if g.get('status') in ('behind', 'at_risk') and g.get('done', 0) < g.get('total', 0):
            unfin = [k for k in g.get('task_keys', []) if not _is_done(issues_by_key.get(k))]
            if unfin:
                # Задача в QA-пайплайне (Ready to Test / Test) не "висит" на разработчике:
                # dev и ревью уже сделаны, ждём тестировщика. Сначала ищем задачу,
                # которой реально нужен dev-пуш; если все незакрытые в QA - так и пишем.
                dev_needed = [k for k in unfin if (issues_by_key.get(k) or {}).get('status') not in qa_pipeline]
                k0 = dev_needed[0] if dev_needed else unfin[0]
                snap = issues_by_key.get(k0) or {}
                assignee = snap.get('assignee')
                who = f"({assignee})" if assignee else "(не назначена)"
                if snap.get('status') in qa_pipeline:
                    focus_items.append(
                        f"{g['id']} {g['done']}/{g['total']} {g['status']}: {link(k0)} в `{snap.get('status')}` - ждёт тестирования (ревью пройдено, MR открыт штатно)"
                    )
                else:
                    focus_items.append(
                        f"{g['id']} {g['done']}/{g['total']} {g['status']}: двинуть {link(k0)} {who}"
                    )
    ga = d.get('git_activity') or {}
    for amr in (ga.get('open_mrs') or {}).get('approved_pending_merge', [])[:2]:
        tickets_l = amr.get('tickets') or []
        tlink = link(tickets_l[0]) if tickets_l else f"!{amr.get('iid')}"
        focus_items.append(
            f"merge: {tlink} - approved {fmt_work_hours(amr.get('approved_age_work_sec', 0))} назад"
        )

    if focus_items:
        lines.append("**Фокус на сегодня:**")
        for f in focus_items[:5]:
            lines.append(f"- {f}")
        lines.append("")

    lines.append("**Нарратив:** <!-- AGENT_NARRATIVE_HERE -->")
    lines.append("")
    lines.append("")

    # Footer
    now_msk = datetime.now(TZ).strftime("%Y-%m-%d %H:%M МСК")
    lines.append("---")
    lines.append(f"*Сгенерировано: {now_msk} | Sprint ID: {sp['id']} | День {sp['day_of_sprint']} из {sp['total_work_days']}*")

    md = "\n".join(lines)

    os.makedirs(args.out_dir, exist_ok=True)
    md_path = os.path.join(args.out_dir, f"report{today}.md")
    json_path = os.path.join(args.out_dir, f"report{today}.json")
    with open(md_path, 'w') as f:
        f.write(md)

    out_json = {
        "date": today,
        "sprint_id": sp['id'],
        "sprint_name": sp['name'],
        "sprint_goal_text": sp['goal_text'],
        "sprint_day": sp['day_of_sprint'],
        "sprint_total_days": sp['total_work_days'],
        "snapshot_time": now_msk,
        "goals": [{"id": g['id'], "text": g['text'], "task_keys": g['task_keys'],
                   "done": g['done'], "total": g['total'], "status": g['status']} for g in d['goals']],
        "issues": [{"key": i['key'], "summary": i['summary'], "status": i['status'],
                    "assignee": i['assignee'], "stack": i.get('stack'),
                    "estimate_sec": i['estimate_sec'], "time_in_dev_sec": i['time_in_dev_sec'],
                    "time_in_current_status_sec": i['time_in_current_status_sec'],
                    "returns": i['returns'], "comments_count": i['comments_count'],
                    "description_revisions": i['description_revisions'],
                    "is_goal": i['is_goal'], "goal_id": i['goal_id'], "labels": i['labels']}
                   for i in issues],
        "git_activity": ({
            "window": ga['window'],
            "by_author": {u: {"gitlab_username": v.get('gitlab_username'),
                              "commits_count": v.get('commits_count', 0),
                              "mr_events_count": v.get('mr_events_count', 0),
                              "tickets": v.get('tickets', [])} for u, v in ga['by_author'].items()},
            "by_ticket": {k: {"commits": v['commits'],
                              "mr_iids": [m['iid'] for m in v['mrs']],
                              "authors": v['authors']} for k, v in ga['by_ticket'].items()},
            "cross_check": ga['cross_check'],
            "after_hours": [{"author": a['author'], "commits_count": a['commits_count'],
                             "tickets": a['tickets'], "last_ts_msk": a['last_ts_msk']}
                            for a in ga['after_hours']],
            "open_mrs": ga['open_mrs'],
        } if ga else None)
    }
    with open(json_path, 'w') as f:
        json.dump(out_json, f, ensure_ascii=False, indent=2)

    print(f"Wrote {md_path} ({len(md)} bytes)")
    print(f"Wrote {json_path}")


if __name__ == '__main__':
    main()
