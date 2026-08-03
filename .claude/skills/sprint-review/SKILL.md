---
name: sprint-review
description: Построить итоговый отчёт по спринту проекта (завершённому или активному). Опциональный параметр - номер спринта. Сохраняет в output/sprint-review/sprintN.{md,json}. Только чтение. Запускать когда пользователь пишет /sprint-review, "обзор спринта", "итоги спринта", "ревью спринта", "sprint review".
---

# /sprint-review [N]

Итоговый отчёт по спринту. **Только чтение, никаких изменений в Jira.**

Опциональный аргумент - номер спринта (`/sprint-review 32`). Без аргумента берётся ACTIVE-спринт.

Пайплайн = 2 Python-скрипта + 1 опциональный subagent. Главный агент дирижирует, логика - в скриптах.

## Пайплайн

```
0. config --mcp      — project key, board, ID кастомных полей
0. ToolSearch        — подгрузка схемы jira_search
1. jira_search       — задачи спринта (changelog включён, MCP сохранит >1MB в файл)
2. review_process.py — Jira → /tmp/sprint_data.json (агрегаты + per-issue)
3. review_render.py  — sprint_data.json → output/sprint-review/sprint{N}.{md,json}
4. Section 17        — главный агент дописывает 3-5 предложений нарратива по маркеру
```

Все правила (формат ссылок `[KEY-123: summary](url)`, маппинг статусов, sub-task/pre-done фильтры, пороги алертов, рекомендации SM в секции 16) **закодированы в скриптах**.

## Шаг 0 - Параметры проекта и схемы

```bash
python3 scripts/config.py --mcp
```

Выведет `PROJECT_KEY`, `BOARD_ID`, `CUSTOM_FIELDS` и т.д. из `config/project.json`.
Подставляй эти значения ниже вместо `{PROJECT_KEY}` / `{CUSTOM_FIELDS}` - **не бери их из памяти или из примеров в этом файле**.

`ToolSearch(query="select:mcp__jira__jira_search,mcp__jira__jira_get_all_agile_boards,mcp__jira__jira_get_sprints")`

## Шаг 1 - jira_search

**Если передан номер спринта N** (например `/sprint-review 32`):
1. `jira_get_all_agile_boards(project_key="{PROJECT_KEY}")` - возьми scrum-борду (или используй `BOARD_ID` из шага 0)
2. `jira_get_sprints(board_id=...)` без фильтра state - найди спринт с числом N в названии (номер спринта = первое число в имени)
3. Запомни `sprintId`

**Если N не передан:** JQL ниже и так найдёт открытый спринт.

Затем:

```
mcp__jira__jira_search(
  jql="sprint = {sprintId} AND project = {PROJECT_KEY}"  # если N передан
       или "sprint in openSprints() AND project = {PROJECT_KEY}"  # если нет
  fields="summary,status,assignee,issuetype,created,updated,components,labels,timetracking,resolutiondate,comment,issuelinks,{CUSTOM_FIELDS}"
  expand="changelog"
  limit=200
)
```

Результат >1 МБ → MCP сохранит в файл и вернёт путь. **Не читай через Read** - передай в шаг 2.

Если 0 issues или сетевая ошибка - **прерви, не формируй отчёт**.

## Шаг 2 - Jira → data

```bash
python3 scripts/review_process.py --jira-raw <PATH-FROM-STEP-1> [--sprint-number N] --out /tmp/sprint_data.json
```

`--sprint-number N` нужен только если в данных несколько спринтов (issue был в нескольких) - иначе скрипт сам найдёт ACTIVE.

Скрипт сам делает: поиск спринта в поле спринта, фильтр sub-task/pre-done, transitions, time-in-status, cycle time, blockers, agregates (velocity, KTLO%, by_stack, by_assignee, burndown, flow efficiency). Загружает `output/sprint-review/sprint{N-1}.json` (если есть) для колонки «vs N-1».

Stdout - компактные счётчики.

## Шаг 3 - Render

```bash
python3 scripts/review_render.py --data /tmp/sprint_data.json
```

Пишет `output/sprint-review/sprint{N}.md` + `.json`. Секции 1-16 рендерятся детерминированно. Секция 17 содержит маркер `<!-- AGENT_NARRATIVE_HERE -->`.

## Шаг 4 - Нарратив секции 17 (главный агент)

Прочитай **только секцию 17** в `output/sprint-review/sprint{N}.md`. Там уже:
- Вердикт по Sprint Goal
- Цифры (done/total, velocity)
- Сигналы (KTLO, inflow, rework, rush в конце)

Замени маркер `<!-- AGENT_NARRATIVE_HERE -->` на 3-5 предложений:
1. Что пошло хорошо (опирайся на цифры из секции 3, 5, 14)
2. Главный риск / проблема спринта (опирайся на секции 7, 8, 10, 11)
3. Рекомендация на следующий спринт (учти overflow из секции 16)

Не переписывай остальные секции. Не пересчитывай числа - бери только из отчёта.

## Итог

Сообщи пользователю:
- Путь к `.md` и `.json`
- Sprint Goal verdict (✅/🟡/🔴/⚪)
- Завершено X/Y задач (XX%), velocity Z.Z/день
- 2-3 главных сигнала из секции 17

---

**Справочники:**
- Project key, board, ID кастомных полей, статусы, ростер → `config/project.json` (шаблон - `config/project.example.json`)
- Jira-поля и договорённости команды → `CLAUDE.md` проекта
- Маппинг статусов, фильтры, пороги (KTLO 20%, rush 65%, bottleneck 18ч, estimate ±20%) → `scripts/review_process.py`, `scripts/review_render.py`
- Формат ссылок и шаблоны секций → `scripts/review_render.py`
- Общие хелперы времени (parse_jira_time, work_seconds_between) → `scripts/jira_time.py`
