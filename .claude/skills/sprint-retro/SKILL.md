---
name: sprint-retro
description: Подготовить материалы для ретроспективы по последнему завершённому (или активному) спринту. Сохраняет в output/sprint-retro/retroN.md. Только чтение. Запускать когда пользователь пишет /sprint-retro, "ретро", "ретроспектива", "ретро спринта", "sprint retro".
---

# /sprint-retro

Материалы для ретроспективы спринта. **Только чтение, никаких изменений в Jira.**

Опирается на `output/sprint-review/sprint{N}.json` (от `/sprint-review`). Если файла нет - сначала запусти `/sprint-review`.

Пайплайн = 2 Python-скрипта + 1 нарративный проход агента. Главный агент дирижирует.

## Пайплайн

```
0. config --mcp      — project key, board
0. ToolSearch        — подгрузка схем jira-tools
1. Найти спринт      — jira_get_sprints (последний closed, иначе active)
2. (опц.) /sprint-review N — если нет sprint{N}.json
3. retro_process.py  — sprint{N}.json + опц. start-scope → /tmp/retro_data.json
4. retro_render.py   → output/sprint-retro/retro{N}.md (секции 1-5, 9 готовы; 6-8 маркеры)
5. Нарратив 6-8      — главный агент заполняет паттерны, предложения, вопросы
```

Все правила (формат ссылок, sub-task/pre-done фильтры, маппинг статусов, пороги для positives/concerns) **в скриптах** - не повторяй.

## Шаг 0 - Параметры проекта и схемы

```bash
python3 scripts/config.py --mcp
```

Даёт `PROJECT_KEY` и `BOARD_ID` из `config/project.json`. Подставляй их ниже вместо `{PROJECT_KEY}` - **не бери из памяти**.

`ToolSearch(query="select:mcp__jira__jira_search,mcp__jira__jira_get_all_agile_boards,mcp__jira__jira_get_sprints")`

## Шаг 1 - Найти спринт

1. `jira_get_all_agile_boards(project_key="{PROJECT_KEY}")` → возьми scrum-борду (или `BOARD_ID` из шага 0)
2. `jira_get_sprints(board_id=...)` без фильтра state
3. Если есть `state=closed` - возьми **последний закрытый** по `endDate`. Иначе - активный.
4. Запомни `sprint.id` и номер N (первое число в названии спринта)

## Шаг 2 - Убедиться, что есть sprint{N}.json

```bash
test -f output/sprint-review/sprintN.json && echo OK || echo MISSING
```

Если нет - **запусти `/sprint-review N`** (передай номер закрытого спринта). Это создаст `output/sprint-review/sprint{N}.{md,json}`. Потом возвращайся сюда.

## Шаг 3 - Process

```bash
python3 scripts/retro_process.py --review-data output/sprint-review/sprint{N}.json --out /tmp/retro_data.json
```

Скрипт сам:
- Читает sprint{N}.json (issues, aggregates, prev_sprint_metrics).
- Ищет `output/daily_digest/report{sprint_start}.json` для точного start-scope. Если нет - fall back на inflow-detection с пометкой в отчёте.
- Считает trust-метрики: `start_done / start_commit`, inflow done/cancelled/open, velocity по стартовому коммиту vs всё.
- Собирает `positives[]` и `concerns[]` по порогам из `review_render.py` (single source of truth).

Stdout - компактная сводка.

## Шаг 4 - Render

```bash
python3 scripts/retro_render.py --data /tmp/retro_data.json
```

Пишет `output/sprint-retro/retro{N}.md`. Секции:
- 1 (заголовок), 2 (одна строка-сводка), 3 (метрики), 4 (✅ позитивы), 5 (⚠️ концерны), 9 (пустой Action Items) - готово
- 6 (паттерны), 7 (предложения), 8 (вопросы) - маркеры `<!-- AGENT_*_HERE -->`

## Шаг 5 - Нарратив (главный агент)

Прочитай `output/sprint-retro/retro{N}.md` (только секции 6-8 + контекст из 3-5).

**Секция 6 — Системные паттерны** (2-4 штуки). Каждый:

```
**Паттерн: [название]**
Наблюдение: [факт с цифрами + примеры задач со ссылками [KEY-123](url)]
Возможная причина: [гипотеза]
Вопрос команде: [конкретный вопрос]
```

Только реально прослеживающиеся паттерны. Не выдумывай. Опирайся на цифры из секций 3-5 и на per-issue данные из `output/sprint-review/sprint{N}.json` (можешь его прочитать целиком - он не огромный).

**Секция 7 — Предложения** (3-5 действий, каждое из паттерна выше). Формат: `→ [Что] - [какую проблему решает]`.

**Секция 8 — Вопросы** (по паттернам, не шаблоны). Формат: маркированный список `• Вопрос?`.

Замени маркеры на содержимое и **удали** строки `<!-- AGENT_*_HERE -->` вместе с инструкциями-комментариями.

## Итог

Сообщи пользователю:
- Путь к `retro{N}.md`
- Sprint Goal verdict (✅/🟡/🔴/⚪), trust-метрика done/commit (%)
- Сколько positives и concerns в данных, сколько паттернов сформулировано
- Источник start-scope: `daily_digest_snapshot` (точный) vs `inflow_detection` (приближённый)

---

**Справочники:**
- Trust-метрика и start-scope логика → `scripts/retro_process.py`
- Шаблоны секций, пороги (KTLO 20%, inflow 20%, rush 65%, FE 15/40%, bottleneck 18ч) → `scripts/retro_render.py` (импорт из `review_render.py`)
- Project key, board, статусы, ростер → `config/project.json`
- Jira-поля и договорённости → `CLAUDE.md`
