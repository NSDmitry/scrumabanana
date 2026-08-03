# Sprint Review - Sprint 37: 08.06-19.06
2026-06-08 - 2026-06-19

---

## Sprint Goal
> [KR1.1] Точка входа в подписку с главной на мобильных
> [KR1.3] Улучшения выдачи в поиске
> [KR2.1] Регресс авторизации в основном приложении

🟡 ЧАСТИЧНО - 4 из 5 goal-задач завершены (80%)

---

### 3. Общая сводка

| Метрика | Спринт | vs N-1 |
|---|---|---|
| Всего активных задач | 39 | -30 |
| Завершено | 26 (66.7%) | +2.9 пп |
| В работе | 7 |  |
| Не начато | 4 |  |
| Отменено | 2 |  |
| Inflow (добавлено после старта) | 12 (30.8%) ⚠️ | -8.3 пп |
| Outflow (убрано из спринта) | 0 |  |
| Velocity (задач/раб. день) | 2.60 | -1.8 |
| KTLO % | 27.2% ⚠️ | -12.0 пп |
| Rework (задач с возвратами) | 11 | -3 |
| Median cycle time | 3д 2ч |  |

**Разбивка по категориям** (`customfield_10102`):

| Категория | Кол-во | % задач | Часы | % часов | Завершено |
|---|---:|---:|---:|---:|---:|
| Цель (KR) | 20 | 51.3% | 184.0ч | 72.4% | 12 (60.0%) |
| Доработка, не влияющая на цель (KR) | 12 | 30.8% | 50.0ч | 19.7% | 8 (66.7%) |
| Поддержка, не фичи | 4 | 10.3% | 1.0ч | 0.4% | 4 (100.0%) |
| Техническое улучшение / техдолг | 2 | 5.1% | 18.0ч | 7.1% | 2 (100.0%) |
| - не задано | 1 | 2.6% | 1.0ч | 0.4% | 0 (0.0%) |

- ⚠️ KTLO > 20% по часам - не-goal работа съедает спринт

---

### 4. Распределение по статусам

| Статус | Кол-во | % от активных |
|---|---:|---:|
| Done | 21 | 56.8% |
| On Prod | 5 | 13.5% |
| Ready to Test | 3 | 8.1% |
| Backlog | 3 | 8.1% |
| Code Review | 2 | 5.4% |
| Ready to Prod | 2 | 5.4% |
| Cancelled | 2 | 5.4% |
| To Do | 1 | 2.7% |

---

### 5. Velocity и burndown shape

- Запланировано часов: **254.0ч** (по estimate активных задач)
- Завершено часов: **154.0ч** (60.6% от запланированного)
- Velocity (всё, включая inflow): **2.60** задач/раб. день
- Velocity (по стартовому коммиту): **1.60** задач/раб. день

**Burndown shape:**

- Первая половина спринта: 14 задач (54%)
- Вторая половина спринта: 12 задач (46%)

---

### 6. Scope change

Добавлено после старта: **12** задач, суммарно **25.0ч** estimate.

| Задача | Status | Estimate | Goal? |
|---|---|---:|:---:|
| [PROJ-3183: Переезд на новый эндпоинт каталога](https://jira.example.com/browse/PROJ-3183) | Code Review | 1.0ч | — |
| [PROJ-3171: Дедупликация событий трекинга](https://jira.example.com/browse/PROJ-3171) | On Prod | 2.0ч | — |
| [PROJ-3170: Тёмная тема на экране профиля](https://jira.example.com/browse/PROJ-3170) | Done | 4.0ч | — |
| [PROJ-3169: Обновить SDK аналитики](https://jira.example.com/browse/PROJ-3169) | Done | — | — |
| [PROJ-3166: Валидация промокода на бэкенде](https://jira.example.com/browse/PROJ-3166) | On Prod | 3.0ч | — |
| [PROJ-3161: Кэширование дерева категорий](https://jira.example.com/browse/PROJ-3161) | Done | — | — |
| [PROJ-3156: Обработка офлайн-режима](https://jira.example.com/browse/PROJ-3156) | Done | — | — |
| [PROJ-3155: Фильтр по статусу в админке](https://jira.example.com/browse/PROJ-3155) | Done | 8.0ч | — |
| [PROJ-3152: Разбор ошибок платёжного шлюза](https://jira.example.com/browse/PROJ-3152) | Ready to Test | 4.0ч | — |
| [PROJ-3151: Кнопка «поделиться» в карточке](https://jira.example.com/browse/PROJ-3151) | Done | — | — |
| [PROJ-3142: Онбординг для новых пользователей](https://jira.example.com/browse/PROJ-3142) | Done | 1.0ч | — |
| [PROJ-3139: Починить вёрстку карточки на планшете](https://jira.example.com/browse/PROJ-3139) | On Prod | 2.0ч | — |

---

### 7. Flow / Bottlenecks

| Статус | Медиана | Флаг |
|---|---:|:---:|
| DEV | 4.9ч |  |
| Code Review | 1.7ч |  |
| Ready to Test | 5.0ч |  |
| Test | 1.2ч |  |
| Ready to Prod | 2.2ч |  |

**Flow Efficiency: 56.2%**
- ✅ Отличный поток, мало очередей

---

### 8. Блокеры

Задач с блокерами: **3** (из них goal: 2)  
Суммарное время блокировки: **39д 7ч** (рабочих)

| Задача | Блокер | Время блокировки | Goal? |
|---|---|---:|:---:|
| [PROJ-3062: Открытие диплинков из письма](https://jira.example.com/browse/PROJ-3062) | [PROJ-3060: Чистка устаревших фичефлагов](https://jira.example.com/browse/PROJ-3060) | 9д 8ч | ✅ |
| [PROJ-3060: Чистка устаревших фичефлагов](https://jira.example.com/browse/PROJ-3060) | [PROJ-3062: Открытие диплинков из письма](https://jira.example.com/browse/PROJ-3062) | 9д 8ч | ✅ |
| [PROJ-2843: Пуш-уведомление о брошенной корзине](https://jira.example.com/browse/PROJ-2843) | [PROJ-3024](https://jira.example.com/browse/PROJ-3024) | 20д | — |

---

### 9. Cycle Time

По задачам, прошедшим через DEV → Done (рабочие часы).

- Медиана: **3д 2ч**
- P75: **9д 5ч**
- P90: **12д 2ч**

---

### 10. Точность оценок

Сравнено задач: **25**  
- Точно (±20%): 2
- Занижено (факт > оценки): 14
- Завышено: 9

> ⚠️ Фактическое время считается по changelog (рабочие часы в DEV за всю историю задачи). Для задач, начатых до спринта, может быть сильно завышено - помечай отдельно от реалистичных перерасходов.

**Аутлайеры (отклонение > 50%):**

| Задача | Оценка | Факт | Отклонение |
|---|---:|---:|---:|
| [PROJ-3058: Экспорт истории заказов в CSV](https://jira.example.com/browse/PROJ-3058) | 1.0ч | 3д 5ч | +3100% |
| [PROJ-3057: Локализация экрана оплаты](https://jira.example.com/browse/PROJ-3057) | 3.0ч | 4д 8ч | +1367% |
| [PROJ-2843: Пуш-уведомление о брошенной корзине](https://jira.example.com/browse/PROJ-2843) | 16.0ч | 8д 3ч | +369% |
| [PROJ-2628: Рефактор клиента фичефлагов](https://jira.example.com/browse/PROJ-2628) | 8.0ч | 3д 8ч | +338% |
| [PROJ-3096: Пустое состояние в списке избранного](https://jira.example.com/browse/PROJ-3096) | 3.0ч | 10.0ч | +233% |
| [PROJ-3140: Фоновая синхронизация профиля](https://jira.example.com/browse/PROJ-3140) | 12.0ч | 3д 2ч | +142% |
| [PROJ-3062: Открытие диплинков из письма](https://jira.example.com/browse/PROJ-3062) | 16.0ч | 3д 6ч | +106% |
| [PROJ-3101: Алертинг на рост 5xx](https://jira.example.com/browse/PROJ-3101) | 3.0ч | 6.0ч | +100% |
| [PROJ-2903: Логирование ошибок авторизации](https://jira.example.com/browse/PROJ-2903) | 2д 6ч | 4.0ч | -83% |
| [PROJ-3152: Разбор ошибок платёжного шлюза](https://jira.example.com/browse/PROJ-3152) | 4.0ч | 1.0ч | -75% |
| [PROJ-3023: Метрики времени ответа поиска](https://jira.example.com/browse/PROJ-3023) | 16.0ч | 3д 1ч | +75% |
| [PROJ-2904: Скелетоны при загрузке ленты](https://jira.example.com/browse/PROJ-2904) | 4.0ч | 1.0ч | -75% |
| [PROJ-3060: Чистка устаревших фичефлагов](https://jira.example.com/browse/PROJ-3060) | 2д 6ч | 7.0ч | -71% |
| [PROJ-3117: Кастомный скролл в длинных списках](https://jira.example.com/browse/PROJ-3117) | 12.0ч | 20.0ч | +67% |
| [PROJ-2906: Миграция таблицы сессий](https://jira.example.com/browse/PROJ-2906) | 3.0ч | 1.0ч | -67% |

---

### 11. Качество (Rework)

Задач с возвратами: **11**

| Задача | Возвратов | Status | Исполнитель |
|---|---:|---|---|
| [PROJ-3057: Локализация экрана оплаты](https://jira.example.com/browse/PROJ-3057) | 6 | Done | kkhan |
| [PROJ-3058: Экспорт истории заказов в CSV](https://jira.example.com/browse/PROJ-3058) | 4 | Done | kkhan |
| [PROJ-3096: Пустое состояние в списке избранного](https://jira.example.com/browse/PROJ-3096) | 3 | Done | mbrown |
| [PROJ-2843: Пуш-уведомление о брошенной корзине](https://jira.example.com/browse/PROJ-2843) | 2 | Ready to Prod | kkhan |
| [PROJ-3183: Переезд на новый эндпоинт каталога](https://jira.example.com/browse/PROJ-3183) | 1 | Code Review | dpatel |
| [PROJ-3166: Валидация промокода на бэкенде](https://jira.example.com/browse/PROJ-3166) | 1 | On Prod | dpatel |
| [PROJ-3097: Ограничение частоты запросов к поиску](https://jira.example.com/browse/PROJ-3097) | 1 | On Prod | dpatel |
| [PROJ-3062: Открытие диплинков из письма](https://jira.example.com/browse/PROJ-3062) | 1 | On Prod | dpatel |
| [PROJ-3061: Прогресс-бар при загрузке файла](https://jira.example.com/browse/PROJ-3061) | 1 | Code Review | tlee |
| [PROJ-2906: Миграция таблицы сессий](https://jira.example.com/browse/PROJ-2906) | 1 | Backlog | kkhan |
| [PROJ-2867: Индекс для выборки по автору](https://jira.example.com/browse/PROJ-2867) | 1 | Done | mbrown |

---

### 12. Разбивка по платформам

| Stack | Кол-во | Завершено | Rework | Медиана cycle |
|---|---:|---:|---:|---:|
| React | 16 | 9 | 6 | 5д 4ч |
| Python | 15 | 12 | 0 | 22.9ч |
| Android | 7 | 5 | 4 | 19.5ч |
| iOS | 1 | 0 | 1 | — |

---

### 13. Разбивка по исполнителям

| Исполнитель | Взял | Завершил | В работе | Rework | Avg estimate |
|---|---:|---:|---:|---:|---:|
| kkhan | 9 | 3 | 3 | 4 | 6.4ч |
| dpatel | 7 | 5 | 2 | 4 | 4.4ч |
| mbrown | 7 | 6 | 1 | 2 | 7.0ч |
| jdoe | 6 | 5 | 0 | 0 | 12.0ч |
| asmith | 5 | 3 | 0 | 0 | 8.0ч |
| tlead | 4 | 4 | 0 | 0 | 16.0ч |
| tlee | 1 | 0 | 1 | 1 | 2д 6ч |

---

### 14. Goal-задачи

| Задача | Status | Cycle | Rework | Флаги |
|---|---|---:|---:|---|
| [PROJ-3140: Фоновая синхронизация профиля](https://jira.example.com/browse/PROJ-3140) | Done | 5д 5ч | 0 | — |
| [PROJ-3111: Сортировка списка по дате](https://jira.example.com/browse/PROJ-3111) | Done | 0.0ч | 0 | — |
| [PROJ-3062: Открытие диплинков из письма](https://jira.example.com/browse/PROJ-3062) | On Prod | 9д 5ч | 1 | 🔁 |
| [PROJ-3061: Прогресс-бар при загрузке файла](https://jira.example.com/browse/PROJ-3061) | Code Review | — | 1 | 🔁 |
| [PROJ-3060: Чистка устаревших фичефлагов](https://jira.example.com/browse/PROJ-3060) | Done | 2д 7ч | 0 | — |

---

### 15. KTLO-анализ

Задач: **18** (27.2% по часам) ⚠️

| Задача | Категория | Estimate | Status |
|---|---|---:|---|
| [PROJ-3132: Таймаут на запрос рекомендаций](https://jira.example.com/browse/PROJ-3132) | Техническое улучшение / техдолг | 16.0ч | Done |
| [PROJ-3117: Кастомный скролл в длинных списках](https://jira.example.com/browse/PROJ-3117) | Доработка, не влияющая на цель (KR) | 12.0ч | Done |
| [PROJ-3155: Фильтр по статусу в админке](https://jira.example.com/browse/PROJ-3155) | Доработка, не влияющая на цель (KR) | 8.0ч | Done |
| [PROJ-2867: Индекс для выборки по автору](https://jira.example.com/browse/PROJ-2867) | Доработка, не влияющая на цель (KR) | 8.0ч | Done |
| [PROJ-2628: Рефактор клиента фичефлагов](https://jira.example.com/browse/PROJ-2628) | Доработка, не влияющая на цель (KR) | 8.0ч | Done |
| [PROJ-3152: Разбор ошибок платёжного шлюза](https://jira.example.com/browse/PROJ-3152) | Доработка, не влияющая на цель (KR) | 4.0ч | Ready to Test |
| [PROJ-3101: Алертинг на рост 5xx](https://jira.example.com/browse/PROJ-3101) | Доработка, не влияющая на цель (KR) | 3.0ч | Done |
| [PROJ-3097: Ограничение частоты запросов к поиску](https://jira.example.com/browse/PROJ-3097) | Доработка, не влияющая на цель (KR) | 3.0ч | On Prod |
| [PROJ-3096: Пустое состояние в списке избранного](https://jira.example.com/browse/PROJ-3096) | Доработка, не влияющая на цель (KR) | 3.0ч | Done |
| [PROJ-3139: Починить вёрстку карточки на планшете](https://jira.example.com/browse/PROJ-3139) | Техническое улучшение / техдолг | 2.0ч | On Prod |
| [PROJ-3142: Онбординг для новых пользователей](https://jira.example.com/browse/PROJ-3142) | Поддержка, не фичи | 1.0ч | Done |
| [PROJ-3075: Отзыв токена при смене пароля](https://jira.example.com/browse/PROJ-3075) | Доработка, не влияющая на цель (KR) | 1.0ч | Done |
| [PROJ-3161: Кэширование дерева категорий](https://jira.example.com/browse/PROJ-3161) | Поддержка, не фичи | — | Done |
| [PROJ-3156: Обработка офлайн-режима](https://jira.example.com/browse/PROJ-3156) | Поддержка, не фичи | — | Done |
| [PROJ-3151: Кнопка «поделиться» в карточке](https://jira.example.com/browse/PROJ-3151) | Поддержка, не фичи | — | Done |
| [PROJ-3110: Восстановление пароля по коду](https://jira.example.com/browse/PROJ-3110) | Доработка, не влияющая на цель (KR) | — | To Do |
| [PROJ-3103: Батчинг запросов к сервису цен](https://jira.example.com/browse/PROJ-3103) | Доработка, не влияющая на цель (KR) | — | Backlog |
| [PROJ-2406: Валидация промокода на бэкенде](https://jira.example.com/browse/PROJ-2406) | Доработка, не влияющая на цель (KR) | — | Backlog |

---

### 16. Незакрытые задачи

| Задача | Status | Исполнитель | Estimate | Рекомендация |
|---|---|---|---:|---|
| [PROJ-3061: Прогресс-бар при загрузке файла](https://jira.example.com/browse/PROJ-3061) | Code Review | tlee | 2д 6ч | → Перенести: в активной работе |
| [PROJ-3103: Батчинг запросов к сервису цен](https://jira.example.com/browse/PROJ-3103) | Backlog | asmith | — | → Вынести: не начата, не goal |
| [PROJ-2906: Миграция таблицы сессий](https://jira.example.com/browse/PROJ-2906) | Backlog | kkhan | 3.0ч | → Вынести: не начата, не goal |
| [PROJ-2406: Валидация промокода на бэкенде](https://jira.example.com/browse/PROJ-2406) | Backlog | jdoe | — | → Вынести: не начата, не goal |
| [PROJ-3183: Переезд на новый эндпоинт каталога](https://jira.example.com/browse/PROJ-3183) | Code Review | dpatel | 1.0ч | → Перенести: в активной работе |
| [PROJ-3019: Пагинация в списке результатов поиска](https://jira.example.com/browse/PROJ-3019) | Ready to Prod | mbrown | 18.0ч | → Перенести: в активной работе |
| [PROJ-2843: Пуш-уведомление о брошенной корзине](https://jira.example.com/browse/PROJ-2843) | Ready to Prod | kkhan | 16.0ч | → Переоценить (перерасход >100%) |
| [PROJ-3152: Разбор ошибок платёжного шлюза](https://jira.example.com/browse/PROJ-3152) | Ready to Test | dpatel | 4.0ч | → Перенести: в активной работе |
| [PROJ-2908: Ретраи для внешнего API оплаты](https://jira.example.com/browse/PROJ-2908) | Ready to Test | kkhan | 3.0ч | → Перенести: в активной работе |
| [PROJ-2907: Экран настроек уведомлений](https://jira.example.com/browse/PROJ-2907) | Ready to Test | kkhan | 3.0ч | → Перенести: в активной работе |
| [PROJ-3110: Восстановление пароля по коду](https://jira.example.com/browse/PROJ-3110) | To Do | asmith | — | → Вынести: не начата, не goal |

---

### 17. Scrum Master Summary

**Итог:** 🟡 Sprint Goal достигнут частично. Завершено 26/39 задач (66.7%), velocity 2.60/день.

**Сигналы:** KTLO 27.2% часов; inflow 30.8%; rework на 11 задачах

**Нарратив SM:** Спринт закрыл 4 из 5 целей и финишировал на 26/39 (66.7%) при velocity 2.60 и хорошем flow efficiency 56.2%: то, что бралось в работу, шло без долгих простоев. Сильнее всего отработал бэкенд - 12 из 15 задач закрыто без единого возврата. Главный риск - качество на фронтенде: стек держит 6 возвратов и худшую медиану cycle 5д 4ч, а несколько задач перерасходовали оценки в разы. Вторая болевая точка - iOS: единственная незакрытая цель осталась в Code Review на момент закрытия спринта, и весь стек держится на одном человеке - bus factor 1. На следующий спринт: декомпозировать крупные задачи на оценённые тикеты до взятия в работу, заложить второго ревьюера на iOS и вынести поток незапланированной поддержки (inflow 30.8%, KTLO 27.2%) в явный бюджет ёмкости.

