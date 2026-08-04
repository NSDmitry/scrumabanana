# 🍌 Scrumabanana

**Spot the banana skins before your team steps on them.**

<img width="2560" height="1704" alt="velocity" src="https://github.com/user-attachments/assets/9243bfad-fd19-41a1-8423-f016e99ee299" />

Аналитика спринтов через Claude Code: MCP-серверы Jira и GitLab плюс набор слэш-команд, которые собирают отчёты по спринту, ежедневные сводки, ретро-материалы, профили разработчиков и тренды по velocity.

Всё работает **только на чтение** - никаких изменений в Jira и GitLab скрипты не вносят.

## Зачем это нужно

Тимлид или скрам-мастер собирает данные для дейли, ретро и ревью руками: листает доску, считает часы, сверяет оценки с фактом, ищет зависшие задачи и тех, кто молчит. Это 30-90 минут на каждый отчёт и неизбежные пропуски.

Проект автоматизирует рутину:

- **Daily Digest** - утром готовая сводка: что изменилось за ночь и выходные, кто двигает цели, где зависли задачи, какие MR ждут мержа, что спросить на дейлике.
- **Sprint Review** - итоговый отчёт со скоупом, done/total, точностью оценок, разбивкой по стэкам, целям и людям.
- **Sprint Retro** - материалы к ретроспективе: что пошло хорошо и плохо, статистика возвратов, аномалии по эстимейтам.
- **Dev Profile** - профиль разработчика за несколько спринтов как материал к 1:1.
- **Velocity Trends** - тренды по нескольким спринтам: динамика скоупа, точности оценок, доли KTLO, нагрузки на стэки.

Отчёты сохраняются в `output/` и накапливаются, чтобы спринты можно было сравнивать.

Как это выглядит - [examples/](examples/): дейли-дайджест, ревью и ретро с реального спринта (данные обезличены).

## Требования

- [Claude Code](https://claude.com/claude-code)
- Python 3.9+ (без внешних зависимостей, только стандартная библиотека)
- Jira Server / Data Center с Jira Software (спринты, доски) и personal access token
- Node.js и `npx` - для GitLab MCP-сервера (нужен только `/daily-digest` и `/dev-profile`)
- `uvx` ([uv](https://docs.astral.sh/uv/)) - для Jira MCP-сервера

## Быстрый старт

1. **Токены.** Скопируй шаблон локальных настроек и впиши свои значения:

   ```bash
   cp .claude/settings.local.example.json .claude/settings.local.json
   ```

   ```json
   "env": {
     "JIRA_BASE_URL": "https://jira.example.com",
     "JIRA_PERSONAL_TOKEN": "<токен>",
     "GITLAB_API_URL": "https://gitlab.example.com/api/v4",
     "GITLAB_PERSONAL_ACCESS_TOKEN": "<токен, scope read_api>"
   }
   ```

   Файл в `.gitignore`. `.mcp.json` подставляет эти переменные и сам секретов не содержит.

2. **Запусти Claude Code** из корня проекта - MCP-серверы стартуют автоматически.

3. **Собери конфиг:**

   ```
   /jira-setup
   ```

   Скилл разведает Jira-инстанс (ID кастомных полей, статусы, лейблы, ассайни) и соберёт `config/project.json`. Без него остальные скиллы не работают.

   Руками это же делается копированием `config/project.example.json` в `config/project.json`, но ID кастомных полей всё равно придётся искать - у каждого инстанса Jira они свои.

4. **Проверь:**

   ```
   /sprint-review
   ```

## Скиллы

| Команда | Параметр | Что делает | Куда пишет |
|---|---|---|---|
| `/jira-setup` | - | Разведка Jira и сборка `config/project.json` | `config/project.json` |
| `/sprint-review [N]` | номер спринта | Итоговый отчёт: scope, done/total, точность оценок, разбивка по стэкам, целям, людям | `output/sprint-review/sprintN.{md,json}` |
| `/daily-digest` | - | Ежедневная сводка по активному спринту с кросс-проверкой GitLab | `output/daily_digest/reportYYYY-MM-DD.{md,json}` |
| `/sprint-retro [N]` | номер спринта | Материалы к ретро: успехи, проблемы, возвраты, аномалии оценок | `output/sprint-retro/retroN.md` |
| `/dev-profile <имя>` | имя из `team[]` | Профиль разработчика за несколько спринтов, материал к 1:1 | `output/dev-profile/<user>-YYYY-MM-DD.md` |
| `/velocity-trends` | - | Тренды по всем накопленным sprint-review | `output/velocity-trends/trends-YYYY-MM-DD.md` |

Без параметра `/sprint-review` берёт активный спринт, `/sprint-retro` - последний закрытый.

`/velocity-trends`, `/sprint-retro` и `/dev-profile` читают результаты `/sprint-review`, так что сначала нужен хотя бы один прогон ревью. Jira хранит историю, поэтому старые спринты можно набить задним числом: `/sprint-review 30`, `/sprint-review 31` и так далее.

## Источники данных

| Источник | Сервер MCP | Что забираем |
|---|---|---|
| Jira | `mcp-atlassian` через uvx | задачи спринта, статусы, ассайни, оценки, changelog, комментарии, цели спринта по лейблу, кастомные поля |
| GitLab | `@zereight/mcp-gitlab` (read-only) | коммиты, MR, approval state, unresolved threads, активность за рабочий день, привязка коммитов к задачам по ключу |

Время в статусах, время в текущем статусе и количество возвратов считаются **по changelog**, а не по плагину Time in Status - плагин не нужен.

### Кросс-проверка Jira ↔ GitLab

`/daily-digest` сверяет переходы задач в Jira с git-активностью:

- задача в работе без коммитов в окне → алерт
- approved MR без мержа → в «что обсудить на дейлике»
- MR на цели спринта с unresolved discussions → алерт
- коммиты вне рабочих часов → отдельный сигнал

## Конфигурация

Весь проектно-специфичный контекст живёт в одном файле `config/project.json`: URL Jira, project key, board, ID кастомных полей, наборы статусов, категории, рабочие часы, ростер команды и GitLab-репозитории. В коде и скиллах ничего этого не захардкожено.

Шаблон с комментариями - `config/project.example.json`. Сам `config/project.json` в `.gitignore`: там имена людей и внутренние хосты.

Посмотреть, что скиллы подставляют в MCP-вызовы:

```bash
python3 scripts/config.py --mcp
```

## Структура проекта

```
scrumabanana/
├── .mcp.json                        # MCP-серверы, секреты через ${ENV_VAR}
├── CLAUDE.md                        # инструкции для агента
├── .claude/
│   ├── settings.local.example.json  # шаблон токенов
│   └── skills/                      # 6 скиллов (SKILL.md + промпты субагентов)
├── config/
│   ├── project.example.json         # шаблон конфига
│   └── project.json                 # твой конфиг (gitignored)
├── examples/                        # примеры отчётов, данные обезличены
├── scripts/                         # вся логика: process → render
│   ├── config.py                    # загрузка конфига
│   ├── jira_time.py                 # рабочие часы, changelog-метрики
│   ├── setup_detect.py              # разведка Jira для /jira-setup
│   └── *_process.py / *_render.py   # по паре на скилл
└── output/                          # отчёты (gitignored)
```

Архитектура одинаковая у всех скиллов: главный агент дирижирует, вся логика в Python. `*_process.py` превращает сырой ответ Jira в структурированный JSON, `*_render.py` рендерит из него markdown. Агент дописывает только нарративные секции по маркерам `<!-- AGENT_*_HERE -->`.

## Разработка

Самопроверки без фреймворков:

```bash
python3 scripts/config.py            # конфиг + хелперы
python3 scripts/jira_time.py         # changelog-метрики и рабочие часы
python3 scripts/setup_detect.py --self-check
```

Регрессия рендера на сохранённых данных:

```bash
python3 scripts/review_render.py --data output/sprint-review/sprintN.json --out /tmp/check.md
diff output/sprint-review/sprintN.md /tmp/check.md
```

## Лицензия

MIT - см. [LICENSE](LICENSE).
