"""Загрузка config/project.json - единственный источник констант проекта.

Все скрипты берут отсюда: URL Jira, project key, ID кастомных полей, наборы
статусов, ростер команды, GitLab-маппинг. Хардкода в скриптах быть не должно.

Путь переопределяется переменной окружения SCRUMABANANA_CONFIG (удобно для
тестов и для запуска на втором проекте).
"""
import functools
import json
import os
import re

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(PROJECT_ROOT, "config", "project.json")


@functools.lru_cache(maxsize=4)
def load(path=None):
    p = path or os.environ.get("SCRUMABANANA_CONFIG") or DEFAULT_PATH
    if not os.path.exists(p):
        raise SystemExit(
            f"Нет конфига {p}\n"
            f"Скопируй config/project.example.json в config/project.json и заполни."
        )
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def jira(path=None):
    return load(path)["jira"]


def field(name, path=None):
    """ID кастомного поля по логическому имени: sprint / stack / qa_engineer / category."""
    return jira(path)["fields"][name]


def fields_param(names, path=None):
    """Строка для параметра fields= у jira_search: field_ids('sprint','stack')."""
    return ",".join(field(n, path) for n in names)


def statuses(name, path=None):
    """Набор статусов по имени. Возвращает set - в скриптах используется как множество."""
    return set(status_list(name, path=path))


def status_list(*names, path=None):
    """Статусы в порядке конфига, без дублей. Нужно там, где порядок важен -
    например колонки пайплайна в отчёте."""
    out = []
    for name in names:
        v = jira(path)["statuses"][name]
        for s in ([v] if isinstance(v, str) else v):
            if s not in out:
                out.append(s)
    return out


def done_statuses(mobile=False, path=None):
    """Завершённые статусы. Для мобильных стэков добавляется Ready to Prod."""
    s = statuses("done", path)
    return s | statuses("mobile_done_extra", path) if mobile else s


def is_mobile(stack, path=None):
    """Мобильный ли стэк - у них свой набор завершающих статусов."""
    return stack in jira(path)["mobile_stacks"]


@functools.lru_cache(maxsize=4)
def ticket_re(path=None):
    """Скомпилированный regex ключа задачи, напр. PROJ-\\d+."""
    return re.compile(jira(path)["ticket_regex"])


def browse_url(key, path=None):
    return f"{jira(path)['base_url'].rstrip('/')}/browse/{key}"


def team(role=None, path=None):
    """Записи ростера, опционально отфильтрованные по роли (dev / qa)."""
    members = load(path)["team"]
    return [m for m in members if role is None or m.get("role") == role]


def usernames(role=None, path=None):
    """Jira-логины в порядке конфига - он же порядок вывода в отчётах."""
    return [m["jira_username"] for m in team(role, path)]


def mcp_params(path=None):
    """Значения, которые скиллы подставляют в MCP-вызовы Jira/GitLab.

    Печатаются по `python3 scripts/config.py --mcp`, чтобы SKILL.md не хранил
    ни project key, ни ID кастомных полей.
    """
    j = jira(path)
    return {
        "PROJECT_KEY": j["project_key"],
        "BOARD_ID": j["board_id"],
        "JIRA_BASE_URL": j["base_url"],
        "CUSTOM_FIELDS": fields_param(["stack", "qa_engineer", "sprint", "category"], path),
        "SPRINT_FIELD": field("sprint", path),
        "GOAL_LABEL": j["goal_label"],
        "TICKET_REGEX": j["ticket_regex"],
        "GITLAB_HOST": load(path)["gitlab"]["host"],
    }


if __name__ == "__main__":
    import sys

    if "--mcp" in sys.argv:
        for k, v in mcp_params().items():
            print(f"{k}={v}")
        raise SystemExit(0)

    example = os.path.join(PROJECT_ROOT, "config", "project.example.json")

    assert jira(example)["project_key"] == "PROJ"
    assert field("sprint", example) == "customfield_10005"
    assert fields_param(["sprint", "stack"], example) == "customfield_10005,customfield_10100"
    assert browse_url("PROJ-1", example) == "https://jira.example.com/browse/PROJ-1"

    # cancelled - строка в конфиге, наружу всё равно set
    assert statuses("cancelled", example) == {"Cancelled"}
    assert statuses("done", example) == {"Done", "Closed"}
    assert done_statuses(mobile=True, path=example) == {"Done", "Closed", "Ready to Prod"}
    assert done_statuses(path=example) == {"Done", "Closed"}  # без мутации исходного set

    assert is_mobile("Mobile", example) and not is_mobile("Backend", example)
    assert ticket_re(example).findall("см. PROJ-12 и PROJ-7") == ["PROJ-12", "PROJ-7"]

    mp = mcp_params(example)
    assert mp["PROJECT_KEY"] == "PROJ" and mp["GOAL_LABEL"] == "goal"
    assert mp["CUSTOM_FIELDS"].count(",") == 3  # четыре поля для fields=

    assert usernames("dev", example) == ["jdoe", "asmith"]  # порядок сохранён
    assert usernames("qa", example) == ["qa1"]
    assert len(usernames(path=example)) == 3

    # реальный конфиг тоже должен грузиться, если он есть
    if os.path.exists(DEFAULT_PATH):
        assert usernames("dev") and jira()["project_key"]
        print(f"OK: {DEFAULT_PATH} валиден, devs={usernames('dev')}")

    print("OK: config.py self-check passed")
