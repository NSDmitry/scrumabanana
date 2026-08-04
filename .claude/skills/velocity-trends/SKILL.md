---
name: velocity-trends
description: Построить сводный трендовый отчёт по всем доступным спринтам из output/sprint-review/sprint{N}.json. Сохраняет в output/velocity-trends/trends-YYYY-MM-DD.{md,html,png}. Только чтение. Запускать когда пользователь пишет /velocity-trends, "тренды спринтов", "динамика спринтов", "velocity trends", "velocity".
---

# /velocity-trends

Сводный трендовый отчёт по спринтам. **Только чтение.**

Читает структурированные `output/sprint-review/sprint*.json` (от `/sprint-review`) и `output/daily_digest/report*.json` (для траектории цели) - **никакого парсинга markdown**.

Пайплайн = 3 Python-скрипта. Никаких subagent'ов, никакого нарратива - всё детерминированно.

## Пайплайн

```
1. trends_process.py — scan sprint*.json → /tmp/trends_data.json
2. trends_render.py  — /tmp/trends_data.json → output/velocity-trends/trends-{TODAY}.md
3. trends_image.py   — /tmp/trends_data.json → output/velocity-trends/trends-{TODAY}.{html,png}
```

## Шаг 1 - Процессинг

```bash
python3 scripts/trends_process.py
```

Скрипт сканирует `output/sprint-review/sprint*.json`, агрегирует метрики (velocity в задачах и часах, completion, inflow + состав по категориям, rollover/зомби-задачи, rework, KTLO, FE, cycle median/p75/p90, медианы времени по этапам DEV/Code Review/Ready to Test/Test, точность оценок факт-в-DEV/оценка по команде и исполнителям, goal verdict), плюс сканирует `output/daily_digest/report*.json` для траектории цели (в какие дни спринта цель была behind, когда вышла). Считает тренды (↑/↓/→) и средние, агрегат по исполнителям, capacity recommendation (в часах и задачах), готовый список insights по правилам:
- Inflow >20% в 2+ из последних 3 спринтов
- Inflow сдвиг ≥10 пп vs предыдущий спринт
- Inflow последнего спринта >50% из «Цель (KR)» (при 5+ задачах) - проблема декомпозиции цели
- Rollover ≥25% в последнем спринте - переходящие задачи из прошлых спринтов
- Цель выходит из behind во второй половине спринта (или не выходит) в 2+ из 3 отслеженных
- Активный спринт (вне базы снапшотов): цель в behind на последнем наблюдении - red
- Completion падает при стабильной velocity / velocity растёт при падающей completion
- Velocity в задачах растёт (>10%), а в часах нет (<5%) - задачи измельчали
- Median cycle падает (≥20%), а p90 нет (<10%) - хвост долгих задач не ускоряется
- Очередь в пайплайн-статусе (DEV / Code Review / Ready to Test / Test) растёт 3 спринта подряд
- Исполнитель стабильно недооценивает: факт/оценка ≥1.5 при 2+ задачах в каждом из 3 последних спринтов
- Rework растёт 3 спринта подряд
- Концентрация rework на одном исполнителе (>50% от общего)
- KTLO >20% в 2+ из последних 3 спринтов
- Velocity снижается на ≥20%
- Sprint Goal провален 2+ из 3 последних / достигнут 3 подряд

**Атрибуция переходящих задач:** задача, попавшая в несколько снапшотов, учитывается один раз - в последнем спринте появления. Это касается матрицы точности оценок и агрегата по исполнителям (взял/закрыл/rework); rollover-секция, наоборот, специально показывает повторы.

Если нет ни одного `sprint*.json` - выход с инструкцией запустить `/sprint-review N`.

Если только 1 спринт в базе - warning, что тренды ненадёжны, но скрипт продолжит.

## Шаг 2 - Рендер

```bash
python3 scripts/trends_render.py
```

Пишет `output/velocity-trends/trends-{TODAY}.md`. 12 секций детерминированно:
1. Заголовок + количество спринтов
2. Сводная таблица (метрика × спринт + колонка «Тренд»; velocity в задачах и ч/день, median и p90 cycle, факт/оценка команды)
3. Velocity & Predictability (зад/день + ч/день)
4. Inflow trend + состав inflow по категориям (КР / Доработка / Рутина / Техдолг / Поддержка / н/з)
5. Переходящие задачи (rollover % по спринтам + список зомби-задач в 3+ спринтах)
6. Траектория цели спринта (по дайджестам: дни в behind, день выхода; включая активный спринт вне базы)
7. Время по этапам (медиана времени в DEV / Code Review / Ready to Test / Test по спринтам)
8. По исполнителям (только с участием в 2+ спринтах)
9. Точность оценок (матрица исполнитель × спринт: факт-в-DEV/оценка + число задач; строка «Команда»)
10. Rework trend
11. 💡 Рекомендация capacity (часы оценки как основная единица, задачи как справочная; буфер если inflow высокий)
12. 🔍 Ключевые наблюдения (готовый список insights)

## Шаг 3 - Картинка

```bash
python3 scripts/trends_image.py
```

Пишет самодостаточный `trends-{TODAY}.html` (данные и рендер графиков inline, без CDN) и снимает с него `trends-{TODAY}.png` через headless Chrome - дашборд-плитка для README: 5 KPI, графики velocity / predictability / inflow-rollover / KTLO-flow efficiency, плашки insights.

Высота PNG подгоняется под контент (Chrome вызывается дважды: `--dump-dom` за высотой, потом скриншот), поэтому число insights на кадрирование не влияет.

Если Chrome не найден - шаг не падает: HTML остаётся, PNG пропускается с предупреждением. `--no-png` отключает скриншот явно, `--self-check` гоняет проверку сборки данных.

## Итог

Сообщи пользователю:
- Путь к `.md` и к `.png`
- Диапазон спринтов (Sprint X-Y) и количество в базе
- Capacity recommendation на следующий спринт (часы + задачи)
- 2-3 главных insight из секции 12

---

**Справочники:**
- Пороги (inflow 20%, KTLO 20%) импортируются из `scripts/review_render.py`
- Названия статусов и категорий берутся из `config/project.json`
- Список правил для insights → `scripts/trends_process.py`
- Шаблон отчёта и форматирование → `scripts/trends_render.py`
- Шаблон картинки (HTML/CSS/SVG) → `scripts/trends_image.py`
