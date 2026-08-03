---
name: dev-profile
description: Построить профиль разработчика за последние спринты (Jira + дайджесты + GitLab-ревью) как материал к 1:1. Сохраняет в output/dev-profile/<user>-YYYY-MM-DD.md. Только чтение. Запускать когда пользователь пишет /dev-profile <имя>, "профиль разработчика", "профиль <имя/фамилия>", "подготовь к 1:1", "материал для 1:1", "dev profile".
---

# /dev-profile <имя> [--last N] [--no-review]

Профиль одного разработчика по накопленным данным. **Только чтение, материал для поддерживающего 1:1, не рейтинг.**

Аргументы:
- `имя` - jira_username, gitlab_username, имя или фамилия из `config/project.json` → `team[]`
- `--last N` - только последние N спринтов (default - все sprint*.json)
- `--no-review` - пропустить живую GitLab-часть (секция 8), быстрый прогон

Пайплайн = 2 Python-скрипта + 1 опциональный GitLab-субагент + нарративный проход. Главный агент дирижирует, логика в скриптах.

## Пайплайн

```
1. profile_process.py   — sprint*.json + daily_digest/*.json → /tmp/profile_<user>.json
2. Token-check          — 1 дешёвый GitLab-вызов; 401 → пропустить шаг 3
3. review-субагент ‖    — GitLab → /tmp/profile_gitlab_<user>.json (haiku)
4. profile_render.py    — output/dev-profile/<user>-{TODAY}.md (секции 1-9 готовы)
5. Нарратив             — секция 10: talking points для 1:1 по маркеру
```

Все правила (пороги флагов, классификация возвратов, WIP-аппроксимация, расчёт time-to-first-review) **закодированы в скриптах** - не повторяй их.

## Шаг 1 - Process

```bash
python3 scripts/profile_process.py --user <имя> [--last N]
```

Stdout содержит всё для следующих шагов: resolved user (gitlab_username, id, projects), review window UTC, team gitlab usernames, путь к JSON.

- `ERROR: нет sprint*.json` → запусти `/sprint-review N` хотя бы для одного спринта, потом возвращайся.
- `ERROR: у '<user>' нет задач` → проверь имя; покажи пользователю список из `config/project.json` → `team[]`.
- `WARNING: только 1-2 спринта` → доведи прогон до конца, но в итоге предложи бэкфилл: `/sprint-review N` для старых закрытых спринтов (Jira хранит всё).

## Шаг 2 - Token-check (пропусти при --no-review)

```
ToolSearch(query="select:mcp__gitlab__get_project,mcp__gitlab__list_merge_requests,mcp__gitlab__get_merge_request_approval_state,mcp__gitlab__mr_discussions")
```

Затем один дешёвый вызов `mcp__gitlab__get_project(project_id=...)` на любой репозиторий из
`config/project.json` → `gitlab.projects` (шаг 1 печатает `primary_projects` разработчика).

- **401/403** → токен мёртв. НЕ запускай субагент (haiku при 401 фабрикует данные). Переходи к шагу 4 без `--gitlab`, в итоге сообщи пользователю про токен (refresh - рестарт сессии или REST-ETL, см. память проекта).
- ОК → шаг 3.

## Шаг 3 - GitLab review-субагент

Один Agent-вызов:
- `subagent_type: "general-purpose"`, `model: "haiku"`
- Промпт-шаблон: `.claude/skills/dev-profile/prompts/gitlab-review.md`. Подставь значения из stdout шага 1.

Если субагент вернул битый JSON или сорвался - **перезапусти один раз с `model: "sonnet"`**. Если в файле `{"error": "token"}` - см. шаг 2, рендерь без `--gitlab`.

Окно по умолчанию - последние 3 спринта (печатает шаг 1). Это самая дорогая часть скилла: до ~70 MR × 2-3 запроса.

## Шаг 4 - Render

```bash
python3 scripts/profile_render.py --data /tmp/profile_<user>.json [--gitlab /tmp/profile_gitlab_<user>.json]
```

Пишет `output/dev-profile/<user>-{TODAY}.md`. Секции:
- 1 (шапка), 2 (сводная таблица + тренды), 3 (микс работы), 4 (возвраты и источники), 5 (оценки), 6 (flow), 7 (git из дайджестов), 8 (ревью-вклад), 9 (флаги) - готовы
- 10 (talking points) - маркер `<!-- AGENT_TALKING_POINTS_HERE -->`

## Шаг 5 - Нарратив (главный агент)

Прочитай готовый `<user>-{TODAY}.md` целиком (он небольшой). Замени маркер на **3-5 talking points для 1:1**. Каждый:

```
**[тема]** - [факт с цифрами из секций 2-9] - [открытый вопрос разработчику]
```

Правила интерпретации (обязательны):
- Сравнивай только с медианой команды, не с другими людьми поимённо.
- Низкая личная velocity при высокой ревью-нагрузке (секция 8) - это скрытая работа, подай как вклад, а не как проблему.
- Approved-MR-не-смержен - штатный MR-workflow (ждём QA), не «двигай разработчика».
- Флаг по 1 спринту - не паттерн: формулируй как наблюдение, не как вывод.
- After-hours и off-sprint темы формулируй заботливо («как нагрузка?»), не обвинительно.
- Минимум 1 позитивный пункт, если данные дают (goal streak, точные оценки, ревью-вклад).

Удали строку-маркер. Не переписывай секции 1-9, не пересчитывай числа.

## Итог

Сообщи пользователю:
- Путь к `.md`
- 3 строки: взято/закрыто за последний спринт, главный флаг (или «флагов нет»), ревью-вклад (или причина пропуска секции 8)
- Если спринтов <3 - предложи бэкфилл через `/sprint-review N`

---

**Справочники:**
- Пороги флагов (ratio 1.2/0.8, after-hours 30%, KTLO 50%, rework/cycle 1.5x team) → `scripts/profile_process.py`
- Расчёт time-to-first-review, формат секций → `scripts/profile_render.py`
- Маппинг команды, GitLab-репозитории → `config/project.json`
- Промпт субагента → `prompts/gitlab-review.md`
- Jira-поля и договорённости → `CLAUDE.md` проекта
