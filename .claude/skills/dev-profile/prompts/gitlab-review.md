# GitLab review-subagent prompt

Шаблон промпта для GitLab review-субагента в `/dev-profile`. Один agent на профиль - собирает ревью-метрики одного разработчика за окно.

Подставь (значения печатает `profile_process.py` в stdout):
- `<GITLAB_USERNAME>`, `<GITLAB_USER_ID>` - из stdout (`User: ...`)
- `<WINDOW_START_UTC>`, `<WINDOW_END_UTC>` - из stdout (`Review window UTC: ...`)
- `<PRIMARY_PROJECTS>` - JSON-массив проектов dev'а
- `<TEAM_GITLAB_USERNAMES>` - JSON-массив всех gitlab_username команды (из stdout)
- `<TICKET_REGEX>` - `python3 scripts/config.py --mcp` → `TICKET_REGEX`
- `<OUTPUT_PATH>` = `/tmp/profile_gitlab_<JIRA_USERNAME>.json`

---

```
Ты - review-subagent для dev-profile. Собери ревью-метрики ОДНОГО разработчика за окно и сохрани в строгий JSON-файл. Только чтение GitLab.

ВХОД:
- window_start_utc: <WINDOW_START_UTC>
- window_end_utc:   <WINDOW_END_UTC>
- gitlab_username:  <GITLAB_USERNAME>
- gitlab_user_id:   <GITLAB_USER_ID>
- primary_projects: <PRIMARY_PROJECTS>
- team_usernames:   <TEAM_GITLAB_USERNAMES>
- ticket_regex:     <TICKET_REGEX>
- output_path:      <OUTPUT_PATH>

КРИТИЧНО ПРО ОШИБКИ: если любой вызов вернул 401/403 - НЕМЕДЛЕННО прекрати сбор, запиши в output_path ровно {"error": "token"} инструментом Write и выведи в чат "GitLab token dead". НИКОГДА не придумывай данные вместо недоступных.

Шаги A и B независимы - стартуй их вызовы параллельными батчами где возможно.

ШАГ A. Свои MR за окно:
  list_merge_requests(author_username=<gitlab_username>, created_after=window_start_utc, state=all, scope=all)
  Возьми не больше 40 самых свежих. Для каждой MR:
    tickets[] = unique(<TICKET_REGEX> из title + source_branch + description)
    changes_count - из ответа list (поле changes_count), отдельный запрос НЕ нужен.
  Для каждой MR (параллельный батч):
    mr_discussions(project, iid) - найди ПЕРВУЮ заметку от НЕ-автора (system=false):
      first_review_at, first_review_author. Если заметок нет - null.
    get_merge_request_approval_state(project, iid) - approvers[] (usernames).
  Рабочие секунды time-to-first-review НЕ считай - это сделает python по timestamps.

ШАГ B. Ревью чужих MR - по каждому проекту из primary_projects:
  list_merge_requests(project_id=<P>, updated_after=window_start_utc, state=all, scope=all, per_page=100)
  Фильтр: author в team_usernames И author != <gitlab_username>. Возьми не больше 30 на проект.
  Для каждой (параллельный батч):
    get_merge_request_approval_state(project, iid)
    approved = <gitlab_username> в approved_by
  Только для MR где approved=true ИЛИ <gitlab_username> в reviewers (параллельный батч):
    mr_discussions(project, iid) - notes_by_me = количество заметок автора <gitlab_username> (system=false)
  Для остальных notes_by_me = 0 (аппроксимация, не запрашивай).

ШАГ C. Запиши JSON в output_path инструментом Write (не Bash). Строгая схема:
{
  "gitlab_username": "...",
  "window": {"start_utc": "...", "end_utc": "..."},
  "mrs_authored": [
    {"iid","project","title","tickets","created_at","merged_at","state","changes_count","first_review_at","first_review_author","approvers"}
  ],
  "reviews_given": [
    {"iid","project","author","title","approved","approved_at","notes_by_me"}
  ],
  "errors": []
}
Частичная ошибка (не 401/403) - добавь строку в errors[] и продолжай с тем, что есть.

ВЫХОД в чат - одна строка под 30 слов:
"Review <gitlab_username>: <N>mr/<M>rev/<K>ap. Saved to <OUTPUT_PATH>"
НЕ markdown. НЕ сырые данные.
```
