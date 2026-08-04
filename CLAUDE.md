# Scrumabanana

Аналитика спринтов через MCP-серверы Jira/GitLab + скиллы Claude Code. Только чтение.

## Главное правило

**Проектно-специфичных значений в коде и скиллах быть не должно.** Project key, URL Jira, ID кастомных полей, названия статусов, категории, ростер команды, рабочие часы - всё живёт в `config/project.json` и читается через `scripts/config.py`.

Если понадобилось захардкодить строку вроде `PROJ-\d+`, `"Done"` или `customfield_12345` - вместо этого добавь ключ в конфиг (и в `config/project.example.json` тоже).

Проверить, что подставляется в MCP-вызовы:

```bash
python3 scripts/config.py --mcp
```

## MCP-серверы

Поднимаются автоматически из `.mcp.json` при старте Claude Code. Секреты - через `${JIRA_PERSONAL_TOKEN}` и `${GITLAB_PERSONAL_ACCESS_TOKEN}` из `.claude/settings.local.json` → `env`.

**Jira (read-only):** `jira_search`, `jira_get_issue`, `jira_get_issue_comments`, `jira_get_all_agile_boards`, `jira_get_sprints`, `jira_get_board_issues`.

**GitLab (read-only):** коммиты, MR, approval state, discussions.

`.mcp.json` не перечитывается в живой сессии - после смены токена нужен рестарт Claude Code.

## Скиллы

| Скилл | Вызов | Результат |
| --- | --- | --- |
| Jira Setup | `/jira-setup` | `config/project.json` |
| Sprint Review | `/sprint-review [N]` | `output/sprint-review/sprintN.{md,json}` |
| Daily Digest | `/daily-digest` | `output/daily_digest/reportYYYY-MM-DD.{md,json}` |
| Sprint Retro | `/sprint-retro [N]` | `output/sprint-retro/retroN.md` |
| Dev Profile | `/dev-profile <имя>` | `output/dev-profile/<user>-YYYY-MM-DD.md` |
| Velocity Trends | `/velocity-trends` | `output/velocity-trends/trends-YYYY-MM-DD.{md,html,png}` |

Архитектура одинаковая: агент дирижирует, логика в Python. `*_process.py` разбирает сырой Jira-ответ в JSON, `*_render.py` рендерит markdown, `trends_image.py` дополнительно собирает HTML-дашборд и снимает с него PNG через headless Chrome. Агент дописывает только нарративные секции по маркерам `<!-- AGENT_*_HERE -->` и не пересчитывает числа.

## Jira: что нужно знать

### Поле спринта

Спринты лежат не в стандартном поле `sprint`, а в кастомном (ID в конфиге - `jira.fields.sprint`). При запросе его нужно указывать явно в `fields=`.

Значение - строка вида:

```
com.atlassian.greenhopper.service.sprint.Sprint@...[...,name=...,state=CLOSED,...]
```

Из неё парсятся `name`, `state` (ACTIVE / CLOSED / FUTURE), `startDate`, `endDate`, `id`. Парсер - `parse_sprint_string()` в `review_process.py` и `digest_process.py`.

### Кастомные поля

Четыре логических поля, ID - в `config/project.json` → `jira.fields`:

| Ключ | Что хранит |
| --- | --- |
| `sprint` | спринт |
| `stack` | стэк (какая платформа/команда) |
| `qa_engineer` | QA-инженер |
| `category` | классификатор типа работы, основа метрики KTLO |

Обращаться только через `config.field("sprint")`, никогда по ID напрямую.

### Время в статусах

Считается **по changelog** (`expand="changelog"`, хелперы в `scripts/jira_time.py`), а не по плагину Time in Status - плагин не нужен. Расчёт по рабочим часам из `config/project.json` → `work_hours`.

### Метрика KTLO

Поле `category` - классификатор, проставленный на каждой задаче; отдельного значения «KTLO» в справочнике нет.

- **Goal KR %** - доля часов на категорию `categories.goal_kr`
- **KTLO %** - всё остальное (комплемент)

Любое новое значение справочника по умолчанию попадает в KTLO.

### Пагинация

`jira_search` отдаёт максимум 50 задач за вызов. Если в спринте больше - обязательно свери поле `total` с длиной `issues` и дозапроси остальные страницы через `start_at`, слив всё в один файл. Иначе выпавшие задачи дадут **ложные `outflow` и `out_of_sprint`**.

`digest_process.py` падает с ошибкой на обрезанном файле - это страховка, а не замена пагинации.

## Договорённости

Настраиваются в `config/project.json`:

- Рабочий день - `work_hours` (пн-пт)
- Завершённые статусы - `jira.statuses.done`; для стэков из `jira.mobile_stacks` добавляется `mobile_done_extra`
- Цели спринта - по лейблу `jira.goal_label`
- Окно сбора git-активности - `gitlab.working_day_window`

Зашито в логику:

- Sub-task'и фильтруются
- Pre-done задачи (закрытые до старта спринта) исключаются из метрик
- Прогресс спринта (done/total) считается от стартового скоупа; inflow и outflow - отдельно

**MR-workflow:** разработчик не мерджит MR сразу после approve. Порядок: approve → задача идёт в тест → и только после прохождения теста merge. Поэтому алерт `approved_not_merged` срабатывает только если задача уже прошла Test (`jira.statuses.test_passed`). В нарративе открытый approved MR на задаче в тесте - штатный ход, а не риск: ждём QA, а не разработчика.

## Самопроверки

```bash
python3 scripts/config.py             # конфиг + хелперы
python3 scripts/jira_time.py          # changelog-метрики, рабочие часы
python3 scripts/setup_detect.py --self-check
```

Регрессия рендера на сохранённых данных:

```bash
python3 scripts/review_render.py --data output/sprint-review/sprintN.json --out /tmp/check.md
diff output/sprint-review/sprintN.md /tmp/check.md
```

Расхождения ожидаются только в нарративных секциях (маркеры вместо дописанного текста).
