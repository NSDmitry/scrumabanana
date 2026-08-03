# GitLab dev-subagent prompt

Шаблон промпта для одного из N параллельных GitLab dev-subagent'ов в `/daily-digest`. Один agent = один разработчик.

Подставь:
- `<WINDOW_START_UTC>`, `<WINDOW_END_UTC>` - ISO-8601
- `<WINDOW_START_MSK>`, `<WINDOW_END_MSK>` - ISO-8601 в таймзоне команды (`work_hours.utc_offset_hours`).
  Суффикс `msk` в этих именах и в ключах `ts_msk` / `last_ts_msk` - исторический: это контракт с
  `digest_merge_git.py`, менять нельзя. Значение таймзоны берётся из конфига, а не фиксировано.
- `<SPRINT_TASK_KEYS>` - JSON-массив ключей задач из `/tmp/digest_data.json`
- `<GOAL_TASK_KEYS>` - JSON-массив ключей целей оттуда же
- `<JIRA_USERNAME>`, `<GITLAB_USERNAME>`, `<GITLAB_USER_ID>` - поля dev'а из `config/project.json` → `team[]`
- `<TICKET_REGEX>` - `python3 scripts/config.py --mcp` → `TICKET_REGEX`
- `<PRIMARY_PROJECTS>` - JSON-массив `primary_projects` dev'а
- `<OUTPUT_PATH>` = `/tmp/digest_gitlab_<JIRA_USERNAME>.json`

---

```
Ты - dev-subagent для daily-digest. Собери git-активность для ОДНОГО разработчика за рабочий день и сохрани в строгий JSON-файл.

ВХОД:
- window_start_utc: <WINDOW_START_UTC>
- window_end_utc:   <WINDOW_END_UTC>
- window_start_msk: <WINDOW_START_MSK>
- window_end_msk:   <WINDOW_END_MSK>
- sprint_task_keys: <SPRINT_TASK_KEYS>
- goal_task_keys:   <GOAL_TASK_KEYS>
- ticket_regex:     <TICKET_REGEX>
- after_hours: вечер ≥<EVENING_AFTER> или утро <<MORNING_BEFORE> (из gitlab.after_hours_threshold)

DEV:
- jira_username:    <JIRA_USERNAME>
- gitlab_username:  <GITLAB_USERNAME>
- gitlab_user_id:   <GITLAB_USER_ID>
- primary_projects: <PRIMARY_PROJECTS>
- output_path:      <OUTPUT_PATH>

Шаги A, B, C, D вызывай батчами параллельных tool-вызовов где это возможно (например, ШАГ A для нескольких primary_projects одним сообщением; в ШАГЕ C - list_commits для всех (project, branch) одним сообщением; в ШАГЕ D - approval_state для всех MR одним сообщением).

ШАГ A. Коммиты Pass 1 (master) - параллельно по primary_projects:
  list_commits(project=<P>, author=<gitlab_username>, since=window_start_utc, until=window_end_utc, all=true)

ШАГ B. MR-события за окно:
  list_merge_requests(author_username=<gitlab_username>, updated_after=window_start_utc, state=all, scope=all)
  Для каждой MR:
    tickets[] = unique(<TICKET_REGEX> из title + source_branch + description)
    action = opened|merged|closed|updated (по соответствующим датам внутри окна)

ШАГ C. Коммиты Pass 2 (feature-ветки) - параллельно:
  Для каждой пары (project, source_branch) из MR Шага B:
    list_commits(project, ref_name=source_branch, since=window_start_utc, until=window_end_utc)
  Дедуп Pass 1 + Pass 2 по sha.
  На каждый коммит: sha, title, authored_date, branch, tickets[], is_after_hours, is_merge_commit, project.

ШАГ D. Open MR snapshot (state=opened):
  Фильтр: tickets[] ∩ sprint_task_keys ≠ ∅.

  D.1. Для каждой такой MR (параллельно):
       get_merge_request_approval_state(project, iid)
       latest_approval_at = max(approved_at) среди approvers, если есть approved.
       approved_age_work_sec = возраст по рабочему времени (пн-пт, окно из work_hours) от latest_approval_at до window_end_msk.

  D.2. Только если tickets[] ∩ goal_task_keys ≠ ∅ (параллельно):
       mr_discussions(project, iid)
       Возьми resolvable threads с resolved=false.
       last_note_author, last_note_at, last_age, waiting_on_author_count
       (сколько unresolved threads с последним комментарием НЕ от автора MR).

ШАГ E. Запиши JSON в output_path используя инструмент Write (не Bash). Строгая схема:
{
  "jira_username": "...",
  "gitlab_username": "...",
  "commits": [
    {"sha","title","tickets","ts_msk","is_after_hours","is_merge_commit","project","branch"}
  ],
  "mr_events": [
    {"iid","action","title","tickets","ts_msk","web_url","draft","state","project","source_branch"}
  ],
  "open_mrs": {
    "approved_pending_merge": [
      {"iid","title","tickets","latest_approval_at","approved_age_work_sec","approvers","web_url","project"}
    ],
    "goal_unresolved_threads": [
      {"iid","title","ticket","unresolved_count","waiting_on_author_count","last_reviewer_note_at","last_reviewer_note_age_work_sec","last_note_author","web_url","project"}
    ]
  }
}

ВЫХОД в чат - одна строка под 40 слов:
"Dev <jira_username>: <N>c/<M>mr/<K>ap/<L>gt. Saved to <OUTPUT_PATH>"
НЕ markdown. НЕ сырые данные. НЕ комментарии.

Ошибки:
- Если какой-то tool вернул ошибку - пометь { "error": "..." } в JSON и сохрани то, что собрал.
- Если JSON не валиден - перепиши файл инструментом Write (last write wins).
```
