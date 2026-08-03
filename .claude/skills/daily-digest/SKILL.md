---
name: daily-digest
description: Построить ежедневную сводку по активному спринту (Jira + GitLab) и сохранить в output/daily_digest/reportYYYY-MM-DD.{md,json}. Только чтение. Запускать когда пользователь пишет /daily-digest, "ежедневная сводка", "ежедневный отчёт", "дейли отчёт", "дейли-дайджест", "дейли отчет", "стендап-отчёт", "стендап отчёт", "daily report", "daily digest".
---

# /daily-digest

Дневная сводка по активному спринту. **Только чтение, никаких изменений в Jira.**

Пайплайн = 3 Python-скрипта в `scripts/` + N параллельных GitLab dev-subagent'ов (1 на разработчика). Главный агент только дирижирует - вся логика в скриптах.

## Пайплайн

```
0. config --mcp                — project key, ID кастомных полей, ростер
0. ToolSearch                  — подгрузка схем MCP (один батч)
1. jira_search                 — спринт + changelog (MCP сохранит >1MB в файл)
2. digest_process.py           — Jira raw → /tmp/digest_data.json
2.5. jira_get_issue (если нужно) — дозапрос goal-задач, выпавших из sprint search
3. N dev-subagent'ов ‖         — GitLab → /tmp/digest_gitlab_<jira_user>.json (×N), 1 agent на dev
4. digest_merge_git.py         — склейка + git-derived alerts
5. digest_render.py            — output/daily_digest/report{TODAY}.{md,json}
```

Все правила (формат ссылок, маппинг статусов, фильтрация sub-tasks, парсинг времени, пороги алертов, структура отчёта) **закодированы в скриптах** - не повторяй их.

## Шаг 0 - Параметры проекта и схемы

```bash
python3 scripts/config.py --mcp
```

Выведет `PROJECT_KEY`, `CUSTOM_FIELDS`, `GOAL_LABEL`, `TICKET_REGEX`, `GITLAB_HOST` из `config/project.json`.
Подставляй эти значения ниже вместо `{PROJECT_KEY}` / `{CUSTOM_FIELDS}` - **не бери их из памяти или из примеров в этом файле**.

```
ToolSearch(query="select:mcp__jira__jira_search,mcp__jira__jira_get_issue,mcp__gitlab__list_commits,mcp__gitlab__list_merge_requests,mcp__gitlab__get_merge_request_approval_state,mcp__gitlab__mr_discussions")
```

## Шаг 1 - jira_search

Если сегодня сб/вс - прерви без отчёта.

```
mcp__jira__jira_search(
  jql="sprint in openSprints() AND project = {PROJECT_KEY}",
  fields="summary,status,assignee,created,updated,labels,components,description,issuetype,timetracking,comment,issuelinks,{CUSTOM_FIELDS}",
  expand="changelog",
  limit=50
)
```

Результат >1 МБ - MCP сохранит в файл и вернёт путь типа `.../tool-results/mcp-jira-jira_search-<timestamp>.txt`. **Не читай через Read** - передай путь в шаг 2.

⚠️ **Пагинация (обязательно).** `limit` максимум 50, а в спринте бывает больше задач. После запроса проверь поле `total` в результате (через `jq`/`python3`, не Read - файл большой). Если `total > len(issues)` - данные обрезаны: задачи за пределами первой страницы выпадут и дадут **ложные `outflow` и `out_of_sprint`**. Дозапроси остальные страницы с `start_at=50`, `start_at=100`, ... пока не наберёшь все `total` задач, затем **слей все `issues` в один файл** схемы `{result: "<json с полем issues>"}` и передай этот объединённый файл в шаг 2. Скрипт `digest_process.py` падает с ошибкой, если получит обрезанный файл (`len(issues) < total`) - это страховка, а не замена пагинации.

Если 0 issues (нет открытого спринта) или сетевая ошибка - **прерви, не формируй отчёт**.

## Шаг 2 - Jira → data

```bash
python3 scripts/digest_process.py --jira-raw <PATH-FROM-STEP-1> --out /tmp/digest_data.json
```

`--date YYYY-MM-DD` опционально (default = сегодня). Скрипт сам определяет day-of-sprint, грузит baseline, считает alerts. В stdout - компактные счётчики.

## Шаг 2.5 - Дозапрос выпавших goal-задач (условный)

Проверь stdout шага 2. Если есть строка `Missing goal keys (fetch via jira_get_issue): [...]`:

1. Вызови `mcp__jira__jira_get_issue` для каждого ключа из списка (параллельно если больше одного):
   ```
   mcp__jira__jira_get_issue(issue_key="<KEY>", fields="summary,status,assignee,{CUSTOM_FIELDS}", comment_limit=0)
   ```
2. Распакуй результат (`JSON.parse(result.result)`) и собери в JSON-массив.
3. Запиши в `/tmp/goal_extras.json`.
4. Перезапусти шаг 2 с флагом `--extra-issues`:
   ```bash
   python3 scripts/digest_process.py --jira-raw <PATH> --extra-issues /tmp/goal_extras.json --out /tmp/digest_data.json
   ```
   На этот раз WARNING исчезнет, цели будут посчитаны корректно.

> Почему это происходит: `jira_search` с `sprint in openSprints()` иногда не возвращает закрытые задачи, несмотря на то что они числятся в спринте. Чаще всего — goal-задачи, закрытые прямым переходом в Done без прохождения через QA (Code Review → Done).

## Шаг 3 - GitLab dev-subagents (параллельно, 1 agent на dev)

В **одном сообщении главного агента** запусти **N Agent-вызовов параллельно** (по одному на каждого разработчика с `role: "dev"` из `config/project.json` → `team[]`):
- `subagent_type: "general-purpose"`
- `model: "haiku"` (haiku в 5-7× дешевле, справляется со структурным ETL)
- Каждый agent получает данные только своего dev'а - контекст минимален

Окно: `[baseline_date, today]` по часам из `config/project.json` → `gitlab.working_day_window`. Ключи спринта/целей - из `/tmp/digest_data.json` (поля `sprint_task_keys`, `goal_task_keys`).

Промпт-шаблон: `.claude/skills/daily-digest/prompts/gitlab-dev.md`. Подставь переменные окна и поля одного разработчика.

> ⚠️ Если конкретный dev-agent на haiku срывается (битый JSON, путаница в шагах) - **перезапусти только этот agent с `model: "sonnet"`**. Превентивно не повышай.

> 💡 Wall-clock = время самого медленного dev'а. Токены экономятся за счёт того, что каждый agent видит данные только своего разработчика (без объединённого контекста на 3 dev'а).

## Шаг 4 - Склейка

```bash
python3 scripts/digest_merge_git.py --data /tmp/digest_data.json --gitlab-dir /tmp
```

Читает `/tmp/digest_gitlab_<jira_user>.json` (×N), строит `git_activity` + дописывает git-derived alerts (approved_not_merged, goal_mr_unresolved, git_ahead_jira, out_of_sprint, after_hours).

Если файл какого-то разработчика отсутствует (agent упал) - скрипт пропустит с warning. Решение:
- Упал goal-owner или >1 agent → перезапустить упавший agent и заново вызвать merge.
- Упал dev не на цели → принять отчёт без него.

## Шаг 5 - Рендер

```bash
python3 scripts/digest_render.py --data /tmp/digest_data.json
```

Пишет `output/daily_digest/report{TODAY}.{md,json}`. Структура отчёта - в скрипте.

После рендера прочитай **только Section 12 «Риски и фокус»**. Если в данных есть что-то, что секция не подсветила - добавь 1-2 предложения нарратива (главный риск дня + фокус). Не переписывай отчёт.

> ⚠️ Интерпретация статусов в нарративе: открытый approved MR на задаче в `Ready to Test` / `Test` - это **штатный ход workflow**, а не риск. Ревью уже пройдено; MR по договорённости команды не мерджится до тех пор, пока тестировщик не протестирует (merge только после `Test` → `Ready to Prod`). По таким задачам ждём **QA**, а не разработчика - не пиши «срочно смержить» / «двинуть разработчика». См. MR-workflow в `CLAUDE.md` проекта.

## Итог

Выведи пользователю:
- Пути к `.md` и `.json`
- 3-5 буллетов с ключевыми сигналами (off-goal, approved-pending-merge, отстающие цели, переработка)
- Цифры: день N/M, готово X/Y, цели Z/W

---

**Справочники:**
- Project key, ID кастомных полей, статусы, ростер, GitLab-репозитории → `config/project.json`
- Jira-поля и договорённости команды → `CLAUDE.md` проекта
- Маппинг статусов, пороги алертов, формат отчёта → `scripts/digest_process.py`, `scripts/digest_render.py`
- Шаблон промпта dev-subagent'а → `prompts/gitlab-dev.md`
