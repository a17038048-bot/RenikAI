"""RenikAI Capability Pack — больше «рук» для модели.

Модуль добавляет пять групп инструментов, которых раньше не было:

* **Blender** — найти установленный Blender, выполнить Python внутри него
  (headless и «вживую» через мост-аддон), открыть .blend, поставить мост.
* **Автоматизация** — именованные сценарии из шагов (ввод, команды, Blender),
  их сохранение/запуск, плюс планировщик заданий Windows.
* **Игры** — сохранённые макросы ввода, состояние игрового режима.
* **Код** — git-операции, определение типа проекта, запуск/тесты/сборка.
* **Программы** — поиск установленных программ, справка о программе,
  winget-поиск и установка.

Принципы те же, что и в остальном ядре RenikAI:

* только стандартная библиотека — никаких новых зависимостей;
* ничего не выполняется без явного подтверждения там, где это команда;
* модуль импортируется где угодно (в тестах, в консоли) без PySide6 и без
  побочных эффектов: все проверки — чистые функции, а запуск — по вызову.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

__all__ = [
    "CAPABILITY_TOOL_DEFINITIONS",
    "CAPABILITY_PROMPT_LINES",
    "CAPABILITY_TOOL_NAMES",
    "CapabilityPack",
    "find_blender",
    "detect_project",
    "parse_schedule",
    "parse_scenario_text",
    "scenario_to_text",
    "step_to_text",
    "has_multiline_steps",
    "slugify",
    "resolve_key",
    "BRIDGE_ADDON_SOURCE",
    "BRIDGE_DEFAULT_PORT",
]

BRIDGE_DEFAULT_PORT = 9876
AUTOMATION_LIMIT = 60          # максимум шагов в одном сценарии
MACRO_LIMIT = 80

_S = {"type": "string"}
_I = {"type": "integer"}
_B = {"type": "boolean"}
_A = {"type": "array"}
_O = {"type": "object"}


def _fn(name, description, properties=None, required=()):
    """Короткая обёртка над OpenAI-описанием инструмента."""
    return {"type": "function", "function": {
        "name": name,
        "description": description,
        "parameters": {"type": "object",
                       "properties": dict(properties or {}),
                       "required": list(required)}}}


def _as_float(value):
    """Число из значения или ``None``, если разобрать не удалось."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Описания инструментов для модели
# --------------------------------------------------------------------------

CAPABILITY_TOOL_DEFINITIONS = [
    # ----------------------------------------------------------- Blender
    _fn("blender_info",
        "Проверить Blender на этом компьютере: найден ли, где лежит, какая версия, запущен ли сейчас. Начинай работу с Blender с этого вызова.",
        {"refresh": _B}),
    _fn("blender_script",
        "Выполнить Python-код внутри Blender (bpy). Работает в фоне (headless) — Blender можно не открывать. Открой файл .blend параметром blend, сохрани результат через save_as. Возвращает вывод и ошибки. Это основной способ делать в Blender что угодно: модели, материалы, рендер, экспорт.",
        {"code": _S, "blend": _S, "save_as": _S, "timeout": _I, "factory_startup": _B},
        ["code"]),
    _fn("blender_open",
        "Открыть Blender с интерфейсом (окно на экране), при необходимости сразу с файлом .blend.",
        {"blend": _S}),
    _fn("blender_bridge",
        "Живой мост с открытым Blender. action=install — поставить аддон-мост в Blender (один раз). action=status — порт и запущен ли мост. action=start/stop — поднять или остановить приём команд. После установки можно управлять Blender в реальном времени через blender_live.",
        {"action": {"type": "string", "enum": ["install", "status", "start", "stop"]},
         "port": _I}),
    _fn("blender_live",
        "Выполнить Python-код в уже открытом Blender через мост — без перезапуска. Нужен запущенный Blender с установленным аддоном (blender_bridge action=install). Возвращает результат выполнения.",
        {"code": _S, "port": _I, "timeout": _I}, ["code"]),

    # ------------------------------------------------------- Автоматизация
    _fn("automation_save",
        "Сохранить именованный сценарий автоматизации. steps — список шагов. Шаг — строка (команда ввода, как в pc_script) либо объект: {\"pc\":\"...\"} ввод, {\"run\":\"команда\"} команда оболочки, {\"app\":\"имя\"} запуск программы, {\"blender\":\"код\"} код в Blender, {\"wait\":1200} пауза в мс. Можно вместо списка передать steps_text — многострочный текст, где каждая строка это шаг (префиксы run:, app:, wait:, blender:, pc:; строка без префикса — ввод). Сценарий хранится в проекте и запускается одной командой.",
        {"name": _S, "steps": _A, "steps_text": _S, "description": _S}, ["name"]),
    _fn("automation_list",
        "Показать сохранённые сценарии автоматизации: имя, число шагов, описание."),
    _fn("automation_run",
        "Запустить сохранённый сценарий автоматизации по имени. dry_run=true — только показать шаги, ничего не выполнять.",
        {"name": _S, "dry_run": _B}, ["name"]),
    _fn("automation_delete",
        "Удалить сохранённый сценарий автоматизации по имени.",
        {"name": _S}, ["name"]),
    _fn("task_schedule",
        "Поставить задание в планировщик Windows: команда выполнится сама по расписанию. schedule: once|daily|weekly|onlogon|onstart. Для once/weekly укажи date (ГГГГ-ММ-ДД), для daily/weekly — time (ЧЧ:ММ).",
        {"name": _S, "command": _S,
         "schedule": {"type": "string", "enum": ["once", "daily", "weekly", "onlogon", "onstart"]},
         "time": _S, "date": _S},
        ["name", "command", "schedule"]),
    _fn("task_list",
        "Список заданий планировщика Windows (имя, расписание, команда, состояние). filter — подстрока имени.",
        {"filter": _S}),
    _fn("task_delete",
        "Удалить задание планировщика Windows по имени.",
        {"name": _S}, ["name"]),

    # ------------------------------------------------- Расписания RenikAI
    _fn("schedule_create",
        "Создать расписание внутри RenikAI: работа по графику или напоминание. when — фраза словами: «каждые 20 минут», «каждый час», «каждый день в 9:00», «по будням в 9:00», «по вт, чт в 9:00», «через 2 часа», «завтра в 15:00», «03.10.2026 15:00». action: remind — голосовое напоминание, prompt — спросить агента, command — выполнить команду оболочки. text — что именно напомнить, спросить или выполнить. idle_only=true — ждать простоя компьютера. Работает, пока RenikAI открыт. Это не планировщик Windows: task_schedule ставит задание системе, schedule_create — внутри приложения.",
        {"name": _S, "when": _S,
         "action": {"type": "string", "enum": ["remind", "prompt", "command"]},
         "text": _S, "idle_only": _B},
        ["when", "text"]),
    _fn("schedule_list",
        "Показать расписания RenikAI: имя, график, действие, когда следующее срабатывание."),
    _fn("schedule_delete",
        "Удалить расписание RenikAI по имени или идентификатору.",
        {"name": _S}, ["name"]),

    # --------------------------------------------------------------- Игры
    _fn("game_macro_save",
        "Сохранить игровой макрос: последовательность действий ввода (pc_script). Действия разделяются ';' или переводом строки — многострочная запись читается лучше. Макрос разбирается до сохранения, поэтому опечатка в клавише видна сразу. Потом макрос повторяется вызовом game_macro_play. Пример: 'key w; wait 400; key space; click left'.",
        {"name": _S, "macro": _S, "note": _S}, ["name", "macro"]),
    _fn("game_macro_list",
        "Показать сохранённые игровые макросы."),
    _fn("game_macro_play",
        "Проиграть сохранённый игровой макрос. Перед движением полезно вызвать screen_watch, чтобы увидеть экран.",
        {"name": _S, "repeat": _I}, ["name"]),
    _fn("game_status",
        "Состояние игрового режима: что запущено, активна ли игра с античитом (в неё ввод запрещён), включено ли управление мышью и клавиатурой."),

    # ---------------------------------------------------------------- Код
    _fn("git_run",
        "Git-операции в проекте. action: status|diff|log|branch|add|commit|push|pull|stash|checkout|remote|init. args — список строк, например [\"-m\",\"сообщение\"] для commit или [\"main\"] для checkout. Пуш и pull требуют подтверждения.",
        {"action": {"type": "string", "enum": ["status", "diff", "log", "branch", "add",
                                               "commit", "push", "pull", "stash",
                                               "checkout", "remote", "init"]},
         "args": _A, "path": _S},
        ["action"]),
    _fn("project_detect",
        "Определить, что это за проект в папке: Python, Node, Rust, Go, Docker, Blender-аддон и т. п., и какие команды у него для запуска, тестов и сборки.",
        {"path": _S}),
    _fn("project_run",
        "Запустить проект: task=install|run|test|build|lint. Команда определяется автоматически по типу проекта (project_detect). Выполняется с подтверждением.",
        {"task": {"type": "string", "enum": ["install", "run", "test", "build", "lint"]},
         "path": _S, "timeout": _I, "dry_run": _B},
        ["task"]),

    # ---------------------------------------------------------- Программы
    _fn("app_find",
        "Найти программу на компьютере: по меню «Пуск», по PATH и по списку установленных. Возвращает имена и пути — их можно передать в app_open.",
        {"query": _S, "limit": _I}, ["query"]),
    _fn("app_help",
        "Справка о программе: найден ли путь, версия, издатель, как запустить. Используй, когда пользователь просит помочь разобраться с программой.",
        {"name": _S}, ["name"]),
    _fn("winget_search",
        "Поиск программы в каталоге winget (только поиск, ничего не ставит)."),
    _fn("winget_install",
        "Установить программу через winget по точному id (получи его из winget_search). Требует подтверждения, ставится тихо и с принятием лицензий."),

    # ------------------------------------------------------ Голосовые команды
    _fn("command_save",
        "Сохранить голосовую команду: имя, фразы активации и шаги. После этого фраза запускает команду без участия модели — человек говорит, и действие выполняется. phrases — список фраз активации («включи музыку», «музыку»). optional — дополнительные фразы, тоже активируют. steps — как у automation_save, либо steps_text (одна строка — один шаг). folder — папка для дерева команд. bind=true разрешает запускать команду в составе составной фразы («открой браузер и включи музыку»). confirm=true — спрашивать подтверждение перед каждым запуском.",
        {"name": _S, "phrases": _A, "optional": _A, "steps": _A, "steps_text": _S,
         "folder": _S, "description": _S, "bind": _B, "confirm": _B,
         "old_name": _S},
        ["name", "phrases"]),
    _fn("command_list",
        "Показать голосовые команды по папкам: имя, фразы активации, число шагов.",
        {"folder": _S}),
    _fn("command_run",
        "Запустить голосовую команду по имени. dry_run=true — только показать шаги.",
        {"name": _S, "dry_run": _B}, ["name"]),
    _fn("command_hear",
        "Понять произнесённую фразу и выполнить подходящие голосовые команды. Так проверяют, что фраза активации написана удачно. Составная фраза («открой браузер и включи музыку») запускает несколько команд. dry_run=true — только подобрать, ничего не выполнять.",
        {"phrase": _S, "dry_run": _B}, ["phrase"]),
    _fn("command_delete",
        "Удалить голосовую команду по имени. Фраза активации перестанет срабатывать; сами шаги не выполняются и не откатываются.",
        {"name": _S}, ["name"]),

    # --------------------------------------------- Личность агента и кошелёк
    _fn("identity_show",
        "Показать визитку агента и состояние кошелька: имя, номер, почта, остаток, лимиты, расход за период. Это внутренние данные RenikAI: номер и адрес не подключены к реальной связи и почте."),
    _fn("identity_set",
        "Задать данные агента: имя, номер для обратного звонка, почту, заметку, валюту и лимиты кошелька. card — номер карты: сохраняются только последние 4 цифры, полный номер не хранится никогда.",
        {"name": _S, "number": _S, "email": _S, "note": _S,
         "card": _S, "currency": _S, "txn_limit": {"type": "number"},
         "period_limit": {"type": "number"}}),
    _fn("wallet_balance",
        "Состояние кошелька агента: остаток, расход за период, лимиты. Кошелёк — это учёт расходов RenikAI, а не банковский счёт."),
    _fn("wallet_topup",
        "Пополнить кошелёк агента. Это запись в учёте, а не реальное зачисление денег: банковских операций RenikAI не делает.",
        {"amount": _S, "note": _S}, ["amount"]),
    _fn("wallet_pay",
        "Записать трату из кошелька агента. Требует подтверждения человека. Отказывает, если превышен лимит одной операции, лимит на период или не хватает средств. dry_run=true — только проверить, укладывается ли платёж в лимиты. Реальные деньги не переводятся.",
        {"amount": _S, "to": _S, "purpose": _S, "dry_run": _B},
        ["amount", "to"]),
    _fn("wallet_history",
        "Журнал кошелька агента: пополнения и траты, новые сверху.",
        {"limit": _I}),
    _fn("outreach_draft",
        "Подготовить письмо, сообщение или звонок от лица агента: текст с подписью (имя и адрес агента) и получателем. RenikAI не имеет подключённого канала связи, поэтому это черновик — он не отправляется сам. Если у пользователя подключён сервис отправки (почта, Telegram), отправляй через его инструменты.",
        {"kind": {"type": "string", "enum": ["письмо", "сообщение", "звонок"]},
         "to": _S, "subject": _S, "body": _S},
        ["to", "body"]),

    # --------------------------------------------- Постоянные агенты («точки»)
    _fn("dots_save",
        "Создать или обновить «точку» — постоянного агента с одной целью. Точка сама просыпается по расписанию и работает, пока открыто приложение RenikAI: человек поставил цель один раз и больше не напоминает. goal — что точка должна делать своими словами. mode=интервал (пауза interval_minutes, минимум 5) или непрерывно (берётся заново сразу после запуска, пауза минимум 1 мин). provider и model оставь пустыми — тогда точка работает на текущей модели пользователя; их указывают, только если цель надо привязать к конкретной модели. may_act=true разрешает точке просить выполнить действия на компьютере (она присылает блок действий, а он исполняется). max_runs_per_day — предохранитель от лишних трат. old_name — переименование существующей точки.",
        {"name": _S, "goal": _S, "instructions": _S,
         "mode": {"type": "string", "enum": ["интервал", "непрерывно"]},
         "interval_minutes": _I, "provider": _S, "model": _S,
         "may_act": _B, "confirm_actions": _B, "max_runs_per_day": _I,
         "enabled": _B, "old_name": _S},
        ["name", "goal"]),
    _fn("dots_list",
        "Показать постоянные агенты («точки»): состояние, режим, когда был последний запуск и сколько раз сегодня сработала."),
    _fn("dots_show",
        "Подробно про одну точку: цель, режим, модель, действия, заметки, отзывы человека и последний результат.",
        {"name": _S}, ["name"]),
    _fn("dots_run",
        "Запустить точку сейчас, не дожидаясь расписания. Выполнит её ближайший тик приложения (несколько секунд). dry_run=true — показать, какой запрос уйдёт модели, и ничего не запускать.",
        {"name": _S, "dry_run": _B}, ["name"]),
    _fn("dots_pause",
        "Поставить точку на паузу: она перестанет просыпаться, пока её не включат снова. Данные, заметки и отзывы сохраняются.",
        {"name": _S}, ["name"]),
    _fn("dots_resume",
        "Снять точку с паузы и продолжить работу. Следующий запуск произойдёт сразу, а не через целый интервал.",
        {"name": _S}, ["name"]),
    _fn("dots_delete",
        "Удалить точку вместе с её заметками и историей. Отмены нет.",
        {"name": _S}, ["name"]),
    _fn("dots_note",
        "Добавить точке заметку или отзыв человека. Заметки и отзывы попадают в подсказку при следующих запусках — так точка «помнит», что для человека важно. rating: 1 — хорошо, -1 — плохо.",
        {"name": _S, "text": _S, "rating": _I}, ["name", "text"]),

    # --------------------------------------------------------- Долгая память
    _fn("memory_remember",
        "Запомнить факт о человеке, его проекте или договорённости — надолго, между чатами и перезапусками. Пиши факт одной короткой фразой от третьего лица: «Пользователь предпочитает тёмную тему». Категория: profile (имя, ник, город, язык, система), preference (вкусы и привычки), project (над чем работает), task (что осталось сделать), fact (всё остальное). Факт на ту же тему заменит старый — так «живу в Киеве» не будет спорить с «живу в Одессе».",
        {"text": _S, "category": {"type": "string",
                                  "enum": ["profile", "preference", "project", "task", "fact"]},
         "importance": _I}, ["text"]),
    _fn("memory_search",
        "Найти в долгой памяти то, что уже известно о человеке, его проектах и предпочтениях. Вызывай перед вопросами «а помнишь», перед продолжением большой работы и когда нужен контекст, которого нет в текущем чате.",
        {"query": _S, "limit": _I}, ["query"]),
    _fn("memory_list",
        "Показать всё, что лежит в долгой памяти, с категориями и идентификаторами. Идентификатор нужен для memory_forget или правки.",
        {"category": {"type": "string",
                      "enum": ["profile", "preference", "project", "task", "fact"]},
         "limit": _I}),
    _fn("memory_forget",
        "Удалить факт из долгой памяти по идентификатору. Сначала найди его через memory_list или memory_search. Без идентификатора удаляет всё — только по прямой просьбе человека.",
        {"id": _I}),

    # ------------------------------------------- Незавершённая задача агента
    _fn("task_status",
        "Показать незавершённую задачу: цель, список шагов с отметками, где работа встала и сколько действий уже сделано. Задача сохраняется сама, когда работа обрывается — из-за застоя, предохранителя, «стопа» или перезапуска приложения."),
    _fn("task_resume",
        "Получить подсказку для продолжения незавершённой задачи и продолжить её. Вызывай, когда человек пишет «продолжай», «доделай», «что там осталось» — особенно если чат новый и история работы в нём не видна. Сначала проверь сделанное на диске, потом доводи до конца."),
    _fn("task_clear",
        "Забыть незавершённую задачу: она больше не будет предлагаться к продолжению. Вызывай, когда человек говорит, что задача больше не нужна или уже сделана другим способом."),
]

# winget_search/install без обязательных параметров получают query явно.
for _definition in CAPABILITY_TOOL_DEFINITIONS:
    if _definition["function"]["name"] == "winget_search":
        _definition["function"]["parameters"]["properties"]["query"] = _S
        _definition["function"]["parameters"]["required"] = ["query"]
    if _definition["function"]["name"] == "winget_install":
        _definition["function"]["parameters"]["properties"]["id"] = _S
        _definition["function"]["parameters"]["required"] = ["id"]

CAPABILITY_TOOL_NAMES = {item["function"]["name"] for item in CAPABILITY_TOOL_DEFINITIONS}

CAPABILITY_PROMPT_LINES = [
    "- Blender: blender_info (найден/версия) → blender_script (код bpy в фоне; "
    "blend=файл, save_as=сохранить) → blender_open (окно). Для живого "
    "управления открытым Blender: blender_bridge action=install один раз, "
    "затем blender_live с кодом. Не отвечай «не умею в Blender»: код bpy "
    "исполняется через blender_script.",
    "- Автоматизация: automation_save (имя + шаги), automation_list, "
    "automation_run, automation_delete; task_schedule / task_list / "
    "task_delete — планировщик Windows. Повторяющуюся работу оформляй "
    "сценарием, а не проси пользователя нажимать самому.",
    "- Игры: game_status (можно ли вводить), game_macro_save / "
    "game_macro_list / game_macro_play. Ввод идёт через pc_script; сначала "
    "screen_watch, потом макрос. Игры с античитом запрещены — это "
    "безопасность, а не отговорка.",
    "- Код: git_run (status/diff/log/commit/…), project_detect (что за "
    "проект), project_run (install/run/test/build/lint). Сначала "
    "project_detect, потом запускай нужную задачу.",
    "- Программы: app_find (найти путь), app_help (версия, издатель), "
    "winget_search → winget_install (установка через winget с "
    "подтверждением).",
    "- Голосовые команды: command_save (имя + фразы активации + шаги), "
    "command_list, command_run, command_hear (проверить фразу), "
    "command_delete. Команда исполняется без тебя: человек сказал — "
    "сделалось. Если пользователь просит «сделай так, чтобы по слову "
    "запускалось», оформляй голосовой командой, а не сценарием.",
    "- Личность и кошелёк: identity_show / identity_set (имя, номер, почта, "
    "лимиты), wallet_balance / wallet_topup / wallet_pay / wallet_history, "
    "outreach_draft (письмо, сообщение, звонок). Говори честно: это визитка и "
    "учёт расходов RenikAI. Реальных звонков, писем и платежей нет — "
    "outreach_draft готовит текст, который отправляет пользователь. Не "
    "обещай «позвоню» или «оплачу» и не выдумывай, что платёж ушёл.",
    "- Постоянные агенты («точки»): dots_save (цель + расписание), dots_list, "
    "dots_show, dots_run (запустить сейчас), dots_pause / dots_resume, "
    "dots_delete, dots_note (заметка или отзыв). Точка работает сама по "
    "расписанию, пока открыто приложение, и на той модели, что выбрана у "
    "пользователя — provider и model оставляй пустыми. Когда человек просит "
    "«следи», «напоминай», «делай регулярно», «работай над этим постоянно» — "
    "оформляй точкой. Говори честно: облачного компьютера у RenikAI нет, "
    "точка работает на этом компьютере и только при открытом приложении; "
    "«учится на отзывах» — это память в подсказке, а не обучение модели.",
    "- Долгая память: memory_remember (запомнить факт надолго), "
    "memory_search (что уже известно), memory_list (всё содержимое), "
    "memory_forget (удалить по id). Память живёт между чатами и "
    "перезапусками и подмешивается в подсказку сама. Когда человек говорит "
    "«запомни», «на будущее», «я всегда так делаю» — вызывай "
    "memory_remember, а не полагайся на текущий чат. Перед большой работой "
    "проверяй memory_search: возможно, половина контекста уже известна.",
    "- Незавершённая задача: task_status (что осталось), task_resume "
    "(продолжить с того же места), task_clear (забыть). Задача сохраняется "
    "сама, когда работа обрывается. Если человек пишет «продолжай» или "
    "«доделай» в новом чате, сначала вызови task_resume — иначе придётся "
    "начинать заново то, что уже сделано. Когда задача действительно "
    "доведена до конца, вызывай task_clear.",
]

CAPABILITY_PROMPT_LINES.append(
    "- Общее правило: у тебя теперь есть инструменты почти на любую задачу с "
    "компьютером — Blender, автоматизация, игры, код, программы. Прежде чем "
    "сказать «не могу», проверь список и вызови подходящий инструмент.")


# --------------------------------------------------------------------------
# Мост-аддон для живого Blender
#
# Аддон поднимает TCP-сервер внутри Blender. Код от RenikAI выполняется в
# главном потоке через bpy.app.timers — иначе обращение к bpy из чужого
# потока роняет Blender. Протокол: 4 байта длины (big-endian) + UTF-8 JSON.
# --------------------------------------------------------------------------
BRIDGE_ADDON_SOURCE = r'''# RenikAI Blender Bridge — аддон для живого управления Blender.
# Ставится автоматически из RenikAI (инструмент blender_bridge).
bl_info = {
    "name": "RenikAI Bridge",
    "author": "RenikAI",
    "version": (1, 0, 0),
    "blender": (2, 90, 0),
    "location": "View3D > Sidebar > RenikAI",
    "description": "Позволяет RenikAI выполнять Python внутри Blender в реальном времени",
    "category": "Development",
}

import json
import queue
import socket
import struct
import threading
import traceback

import bpy

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876
_STATE = {"server": None, "thread": None, "running": False, "host": DEFAULT_HOST, "port": DEFAULT_PORT}
_JOBS = queue.Queue()
_RESULTS = {}


def _send(sock, payload):
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sock.sendall(struct.pack(">I", len(raw)) + raw)


MAX_BRIDGE_BYTES = 16 * 1024 * 1024


def _recv(sock):
    header = _recv_exact(sock, 4)
    if not header:
        return None
    (length,) = struct.unpack(">I", header)
    if length <= 0 or length > MAX_BRIDGE_BYTES:
        raise ValueError("bridge frame too large")
    body = _recv_exact(sock, length)
    if body is None:
        return None
    return json.loads(body.decode("utf-8"))


def _recv_exact(sock, count):
    chunks = b""
    while len(chunks) < count:
        part = sock.recv(count - len(chunks))
        if not part:
            return None
        chunks += part
    return chunks


def _client_loop(conn):
    try:
        while True:
            message = _recv(conn)
            if message is None:
                break
            expected_token = os.environ.get("RENIK_BRIDGE_TOKEN", "").strip()
            if expected_token and str(message.get("token") or "") != expected_token:
                _send(conn, {"ok": False, "out": "", "err": "unauthorized"})
                continue
            job_id = message.get("id") or str(id(message))
            code = message.get("code", "")
            _JOBS.put((job_id, code))
            deadline = time.time() + float(message.get("timeout", 60))
            while time.time() < deadline:
                if job_id in _RESULTS:
                    break
                time.sleep(0.02)
            result = _RESULTS.pop(job_id, {"ok": False, "out": "", "err": "timeout"})
            _send(conn, result)
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _accept_loop(server):
    while _STATE["running"]:
        try:
            conn, _ = server.accept()
        except OSError:
            break
        threading.Thread(target=_client_loop, args=(conn,), daemon=True).start()


def _pump():
    """Выполняет накопленные задания в главном потоке Blender."""
    while True:
        try:
            job_id, code = _JOBS.get_nowait()
        except queue.Empty:
            break
        namespace = {"bpy": bpy}
        try:
            exec(compile(code, "<renikai>", "exec"), namespace)
            _RESULTS[job_id] = {"ok": True, "out": str(namespace.get("RESULT", "")), "err": ""}
        except Exception:
            _RESULTS[job_id] = {"ok": False, "out": "", "err": traceback.format_exc(limit=6)}
    return 0.05


def start_bridge(port=DEFAULT_PORT, host=DEFAULT_HOST):
    if _STATE["running"]:
        return _STATE["port"]
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((host, int(port)))
    server.listen(4)
    _STATE.update({"server": server, "running": True, "port": int(port), "host": host})
    _STATE["thread"] = threading.Thread(target=_accept_loop, args=(server,), daemon=True)
    _STATE["thread"].start()
    if not bpy.app.timers.is_registered(_pump):
        bpy.app.timers.register(_pump, persistent=True)
    return int(port)


def stop_bridge():
    _STATE["running"] = False
    server = _STATE.get("server")
    if server is not None:
        try:
            server.close()
        except Exception:
            pass
    _STATE["server"] = None
    if bpy.app.timers.is_registered(_pump):
        try:
            bpy.app.timers.unregister(_pump)
        except Exception:
            pass


class RENIKAI_OT_bridge_start(bpy.types.Operator):
    bl_idname = "renikai.bridge_start"
    bl_label = "Запустить мост RenikAI"

    def execute(self, context):
        port = start_bridge()
        self.report({"INFO"}, "RenikAI bridge on 127.0.0.1:%d" % port)
        return {"FINISHED"}


class RENIKAI_OT_bridge_stop(bpy.types.Operator):
    bl_idname = "renikai.bridge_stop"
    bl_label = "Остановить мост RenikAI"

    def execute(self, context):
        stop_bridge()
        self.report({"INFO"}, "RenikAI bridge остановлен")
        return {"FINISHED"}


class RENIKAI_PT_panel(bpy.types.Panel):
    bl_label = "RenikAI Bridge"
    bl_idname = "RENIKAI_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "RenikAI"

    def draw(self, context):
        layout = self.layout
        layout.label(text="Порт: %d" % _STATE["port"])
        layout.label(text="Состояние: %s" % ("включён" if _STATE["running"] else "выключен"))
        layout.operator("renikai.bridge_start")
        layout.operator("renikai.bridge_stop")


_CLASSES = (RENIKAI_OT_bridge_start, RENIKAI_OT_bridge_stop, RENIKAI_PT_panel)


def register():
    import time  # noqa: F401  (нужен внутри аддона для таймаутов)
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    try:
        start_bridge()
    except OSError:
        pass


def unregister():
    stop_bridge()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
'''

# Аддон использует time.time() в _client_loop, поэтому time импортируется
# на уровне модуля (после строки bl_info его видно и в register/unregister).
BRIDGE_ADDON_SOURCE = BRIDGE_ADDON_SOURCE.replace(
    "import json\nimport queue", "import json\nimport queue\nimport time")


# --------------------------------------------------------------------------
# Вспомогательное
# --------------------------------------------------------------------------

class _Result(dict):
    """Результат запуска процесса с удобным доступом к полям."""

    @property
    def ok(self):
        return self.get("code") == 0


def _exec(cmd, timeout=60, cwd=None, text_input=None, env=None):
    """Запустить процесс и вернуть {code, out, err, found}.

    ``found=False`` — исполняемого файла нет вовсе (не ошибка запуска).
    """
    kwargs = {"capture_output": True, "timeout": max(1, int(timeout)), "cwd": cwd}
    if env:
        merged = dict(os.environ)
        merged.update({str(k): str(v) for k, v in env.items()})
        kwargs["env"] = merged
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if text_input is not None:
        kwargs["input"] = str(text_input).encode("utf-8", "replace")
    try:
        proc = subprocess.run(cmd, **kwargs)
    except FileNotFoundError:
        return _Result(code=127, out="", err="не найдено: %s" % (cmd[0] if cmd else ""),
                       found=False)
    except subprocess.TimeoutExpired:
        return _Result(code=124, out="", err="таймаут %s с" % int(timeout), found=True)
    except OSError as exc:
        return _Result(code=126, out="", err=str(exc), found=False)
    return _Result(
        code=proc.returncode,
        out=proc.stdout.decode("utf-8", "replace") if proc.stdout else "",
        err=proc.stderr.decode("utf-8", "replace") if proc.stderr else "",
        found=True,
    )


def _tail(text, limit=4000):
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return "…\n" + text[-limit:]


def slugify(value, fallback="item"):
    """Безопасное имя файла: латиница, цифры, дефис, подчёркивание."""
    text = re.sub(r"[^\w\-. ]+", "", str(value or "").strip(), flags=re.UNICODE)
    text = re.sub(r"[\s]+", "-", text).strip("-._")
    return text[:60] or fallback


def _loose_name(value):
    """Имя для поиска записи: без различий в регистре и разделителях."""
    return re.sub(r"[\s_\-]+", "-", str(value or "").casefold()).strip("-")


def resolve_key(data, name):
    """Найти ключ в словаре: точное совпадение, затем без учёта регистра.

    Имена сценариев и макросов сохраняют регистр (``slugify`` не приводит к
    нижнему регистру), поэтому модель или пользователь может набрать
    «утренний-запуск» вместо «Утренний-запуск». Возвращаем фактический ключ,
    чтобы поиск не зависел от регистра.

    Третий проход — по разделителям. ``slugify`` заменяет пробелы дефисом, а
    имя человек набирает обычно с пробелом: «Мониторинг цен» и «Мониторинг-цен»
    — одна и та же запись. Без этого прохода только что созданное имя было бы
    не найдено по своему же естественному написанию, и это касалось бы и
    сценариев, и макросов, и голосовых команд.
    """
    if not isinstance(data, dict) or not name:
        return name
    if name in data:
        return name
    folded = str(name).casefold()
    for key in data:
        if str(key).casefold() == folded:
            return key
    loose = _loose_name(name)
    for key in data:
        if _loose_name(key) == loose:
            return key
    return name


def _data_dir(workspace=None) -> Path:
    """Папка для сценариев и макросов: внутри проекта, если он выбран."""
    if workspace:
        return Path(workspace) / ".renikai"
    env = os.environ.get("RENIKAI_DATA")
    if env:
        return Path(env)
    try:
        from platformdirs import user_data_dir
        return Path(user_data_dir("RenikAI"))
    except Exception:
        return Path.home() / ".renikai"


def _load_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return default


def _save_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with open(temp, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
    os.replace(temp, path)


# --------------------------------------------------------------------------
# Blender
# --------------------------------------------------------------------------

_BLENDER_ENV_VARS = ("RENIKAI_BLENDER", "BLENDER_PATH")


def _registry_blender():
    """Пути Blender из реестра Windows (ключи Uninstall)."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:                                        # pragma: no cover
        return []
    found = []
    roots = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, path in roots:
        try:
            with winreg.OpenKey(hive, path) as root:
                count = winreg.QueryInfoKey(root)[0]
                for index in range(count):
                    try:
                        sub = winreg.EnumKey(root, index)
                        with winreg.OpenKey(root, sub) as key:
                            name = str(winreg.QueryValueEx(key, "DisplayName")[0])
                            if "blender" not in name.lower():
                                continue
                            try:
                                location = str(winreg.QueryValueEx(key, "InstallLocation")[0])
                            except OSError:
                                location = ""
                            if location:
                                exe = Path(location) / "blender.exe"
                                if exe.is_file():
                                    found.append(exe)
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _folder_blender():
    """Обход стандартных папок установки Blender."""
    roots = []
    for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            roots.append(Path(base) / "Blender Foundation")
            roots.append(Path(base) / "Programs" / "Blender Foundation")
    found = []
    for root in roots:
        try:
            if not root.is_dir():
                continue
            children = sorted((item for item in root.iterdir() if item.is_dir()),
                              key=lambda item: item.name, reverse=True)
        except OSError:
            continue
        for child in children:
            exe = child / "blender.exe"
            if exe.is_file():
                found.append(exe)
    return found


def find_blender() -> Path | None:
    """Найти blender.exe: переменная окружения → PATH → реестр → папки."""
    for env_name in _BLENDER_ENV_VARS:
        raw = os.environ.get(env_name)
        if raw:
            candidate = Path(raw)
            if candidate.is_dir():
                candidate = candidate / "blender.exe"
            if candidate.is_file():
                return candidate
    which = shutil.which("blender") or shutil.which("blender.exe")
    if which:
        return Path(which)
    for getter in (_registry_blender, _folder_blender):
        items = getter()
        if items:
            return items[0]
    return None


def _blender_version(exe: Path) -> str:
    result = _exec([str(exe), "--version"], timeout=25)
    if not result.get("found"):
        return ""
    match = re.search(r"Blender\s+([\d.]+)", result.get("out", ""))
    return match.group(1) if match else ""


def _blender_running() -> bool:
    if sys.platform != "win32":
        return False
    result = _exec(["tasklist", "/fi", "imagename eq blender.exe", "/nh"], timeout=15)
    return "blender.exe" in (result.get("out", "") or "").lower()


# --------------------------------------------------------------------------
# Основной класс
# --------------------------------------------------------------------------

class CapabilityPack:
    """Выполняет инструменты набора. Один экземпляр на сессию агента."""

    def __init__(self, workspace=None, config=None, confirm=None, memory=None,
                 task_store=None):
        self.workspace = Path(workspace).expanduser().resolve() if workspace else None
        self.config = config
        self.confirm = confirm or (lambda title, text: False)
        # Склад долгой памяти. Окно передаёт свой, чтобы модель и интерфейс
        # работали с одним и тем же файлом; если не передали — создадим сами.
        self.memory = memory
        # Карточка незавершённой задачи — тем же порядком.
        self.task_store = task_store
        self._pc = None
        self._blender_cache = None
        self._bridge_server = None
        self._book_obj = None
        self._identity_obj = None
        self._dots_obj = None

    # ------------------------------------------------------------- утилиты
    def _flag(self, name, default=False):
        if self.config is None:
            return default
        try:
            return self.config.get(name, default)
        except Exception:                                      # pragma: no cover
            return default

    def _path(self, value=".", must_exist=False) -> Path:
        raw = str(value or ".").strip() or "."
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            base = self.workspace or Path.cwd()
            candidate = base / candidate
        candidate = candidate.resolve()
        if self.workspace is not None:
            try:
                candidate.relative_to(self.workspace)
            except ValueError as exc:
                raise PermissionError(
                    "Доступ разрешён только внутри рабочей папки агента") from exc
        if must_exist and not candidate.exists():
            raise FileNotFoundError(str(candidate))
        return candidate

    def _ask(self, title, text) -> bool:
        try:
            return bool(self.confirm(title, text))
        except Exception:                                      # pragma: no cover
            return False

    def _pc_control(self):
        if self._pc is None:
            from core.pc_control import PCControl
            self._pc = PCControl(config=self.config)
        return self._pc

    def _automation_file(self) -> Path:
        return _data_dir(self.workspace) / "automations.json"

    def _macro_file(self) -> Path:
        return _data_dir(self.workspace) / "game_macros.json"

    # -------------------------------------------------------------- вызов
    def call(self, name, args):
        handler = getattr(self, "_tool_" + name, None)
        if handler is None:
            raise ValueError("Неизвестный инструмент набора: %s" % name)
        return handler(dict(args or {}))

    # ------------------------------------------------------------- Blender
    def _blender(self) -> Path | None:
        if self._blender_cache is None or not Path(self._blender_cache).is_file():
            self._blender_cache = find_blender()
        return self._blender_cache

    def _tool_blender_info(self, args):
        exe = self._blender()
        if exe is None:
            return ("Blender не найден на этом компьютере.\n"
                    "Установи его с blender.org (или укажи путь в переменной "
                    "RENIKAI_BLENDER / BLENDER_PATH), после чего вызови "
                    "blender_info снова.")
        version = _blender_version(exe)
        rows = ["Blender найден.",
                "Путь: %s" % exe,
                "Версия: %s" % (version or "не удалось определить"),
                "Сейчас запущен: %s" % ("да" if _blender_running() else "нет"),
                "Мост: %s" % ("включён на порту %d" % BRIDGE_DEFAULT_PORT
                              if self._bridge_server else "не запущен")]
        return "\n".join(rows)

    def _tool_blender_script(self, args):
        exe = self._blender()
        if exe is None:
            return ("Blender не найден — код выполнить негде. Установи Blender "
                    "или укажи путь в переменной RENIKAI_BLENDER.")
        code = str(args.get("code", ""))
        if not code.strip():
            raise ValueError("Пустой код для Blender.")
        blend = str(args.get("blend", "") or "").strip()
        save_as = str(args.get("save_as", "") or "").strip()
        timeout = int(args.get("timeout", 240) or 240)
        if save_as:
            code += ("\n\nimport bpy as _bpy\n"
                     "_bpy.ops.wm.save_as_mainfile(filepath=%r)\n" % save_as)
        handle, script_path = tempfile.mkstemp(prefix="renikai_blender_", suffix=".py")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(code)
            cmd = [str(exe), "-b"]
            if args.get("factory_startup"):
                cmd.append("--factory-startup")
            if blend:
                if not Path(blend).is_file():
                    return "Файл .blend не найден: %s" % blend
                cmd.append(blend)
            cmd += ["--python", script_path]
            result = _exec(cmd, timeout=timeout)
            if not result.get("found"):
                return "Не удалось запустить Blender: %s" % result.get("err")
            out = _tail(result.get("out", ""), 6000)
            err = _tail(result.get("err", ""), 3000)
            header = "Blender завершился с кодом %s." % result.get("code")
            parts = [header]
            if out:
                parts.append("Вывод:\n" + out)
            if err:
                parts.append("Ошибки:\n" + err)
            if result.get("code") == 0 and not err:
                parts.append("Код выполнен без ошибок.")
            return "\n".join(parts)
        finally:
            try:
                os.unlink(script_path)
            except OSError:
                pass

    def _tool_blender_open(self, args):
        exe = self._blender()
        if exe is None:
            return "Blender не найден — открывать нечего."
        blend = str(args.get("blend", "") or "").strip()
        cmd = [str(exe)]
        if blend:
            if not Path(blend).is_file():
                return "Файл .blend не найден: %s" % blend
            cmd.append(blend)
        try:
            if sys.platform == "win32":
                subprocess.Popen(cmd, creationflags=0x00000008)   # DETACHED
            else:
                subprocess.Popen(cmd, start_new_session=True)
        except OSError as exc:
            return "Не удалось открыть Blender: %s" % exc
        return "Blender открыт" + (" с файлом %s" % blend if blend else "") + "."

    def _tool_blender_bridge(self, args):
        action = str(args.get("action", "status") or "status")
        port = int(args.get("port", BRIDGE_DEFAULT_PORT) or BRIDGE_DEFAULT_PORT)
        if action == "status":
            state = "запущен" if self._bridge_server else "остановлен"
            exe = self._blender()
            return ("Мост RenikAI: %s (порт %d).\nBlender: %s\n"
                    "Для живого управления: blender_bridge action=install, "
                    "затем открой Blender — мост поднимется сам."
                    % (state, port, exe or "не найден"))
        if action == "install":
            return self._install_bridge(port)
        if action == "start":
            return ("Мост поднимается внутри Blender, а не в RenikAI. "
                    "Установи аддон (action=install) и открой Blender — "
                    "сервер запустится автоматически. Проверить: "
                    "blender_bridge action=status.")
        if action == "stop":
            return ("Чтобы остановить мост, выключи аддон RenikAI Bridge в "
                    "Blender или вызови blender_live с кодом "
                    "'import renikai_bridge; renikai_bridge.stop_bridge()'.")
        raise ValueError("Неизвестное действие моста: %s" % action)

    def _install_bridge(self, port):
        exe = self._blender()
        if exe is None:
            return "Blender не найден — аддон ставить некуда."
        probe = _exec(
            [str(exe), "-b", "--python-expr",
             "import bpy;print('ADDONDIR='+bpy.utils.user_resource('SCRIPTS', path='addons', create=True))"],
            timeout=90)
        text = (probe.get("out", "") or "") + "\n" + (probe.get("err", "") or "")
        match = re.search(r"ADDONDIR=(.+)", text)
        if not match:
            return ("Не удалось определить папку аддонов Blender.\n"
                    "Вывод Blender:\n" + _tail(text, 1500))
        addons = Path(match.group(1).strip())
        target = addons / "renikai_bridge.py"
        try:
            addons.mkdir(parents=True, exist_ok=True)
            with open(target, "w", encoding="utf-8") as stream:
                stream.write(BRIDGE_ADDON_SOURCE)
        except OSError as exc:
            return "Не удалось записать аддон: %s" % exc
        enable = _exec(
            [str(exe), "-b", "--python-expr",
             "import addon_utils,bpy;addon_utils.enable('renikai_bridge',"
             "default_set=True,persistent=True);bpy.ops.wm.save_userpref()"],
            timeout=90)
        if enable.get("code") != 0:
            return ("Аддон скопирован в %s, но включить не удалось.\n"
                    "Включи его вручную: Blender → Preferences → Add-ons → "
                    "RenikAI Bridge.\n%s" % (target, _tail(enable.get("err", ""), 1200)))
        return ("Аддон-мост RenikAI установлен и включён:\n%s\n"
                "Открой Blender — мост поднимется на 127.0.0.1:%d, после чего "
                "можно вызывать blender_live с кодом bpy." % (target, port))

    def _tool_blender_live(self, args):
        code = str(args.get("code", ""))
        if not code.strip():
            raise ValueError("Пустой код для Blender.")
        port = int(args.get("port", BRIDGE_DEFAULT_PORT) or BRIDGE_DEFAULT_PORT)
        timeout = float(args.get("timeout", 60) or 60)
        payload = json.dumps({"id": "r%d" % int(time.time() * 1000),
                              "code": code, "timeout": timeout},
                             ensure_ascii=False).encode("utf-8")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=min(timeout, 8)) as sock:
                sock.settimeout(timeout)
                sock.sendall(struct.pack(">I", len(payload)) + payload)
                header = self._recv_exact(sock, 4)
                if not header:
                    return "Мост не ответил (соединение закрыто)."
                (length,) = struct.unpack(">I", header)
                body = self._recv_exact(sock, length)
        except (OSError, socket.timeout) as exc:
            return ("Не удалось связаться с Blender на 127.0.0.1:%d (%s).\n"
                    "Проверь: Blender открыт, аддон RenikAI Bridge включён "
                    "(blender_bridge action=install)." % (port, exc))
        if not body:
            return "Мост вернул пустой ответ."
        try:
            answer = json.loads(body.decode("utf-8"))
        except ValueError:
            return "Мост вернул нечитаемый ответ."
        if answer.get("ok"):
            out = _tail(answer.get("out", ""), 6000)
            return "Blender выполнил код." + ("\nРезультат:\n" + out if out else "")
        return "Blender вернул ошибку:\n" + _tail(answer.get("err", ""), 3000)

    @staticmethod
    def _recv_exact(sock, count):
        chunks = b""
        while len(chunks) < count:
            part = sock.recv(count - len(chunks))
            if not part:
                return None
            chunks += part
        return chunks

    # -------------------------------------------------------- Автоматизация
    def _tool_automation_save(self, args):
        name = slugify(args.get("name"), "automation")
        steps = args.get("steps")
        if not isinstance(steps, list) or not steps:
            text = str(args.get("steps_text", "") or "")
            if not text.strip():
                raise ValueError(
                    "Нужен непустой steps (список) или steps_text (текст, "
                    "одна строка — один шаг).")
            steps = parse_scenario_text(text)
        if not steps:
            raise ValueError("Сценарий не содержит ни одного шага.")
        if len(steps) > AUTOMATION_LIMIT:
            raise ValueError("Слишком много шагов: максимум %d." % AUTOMATION_LIMIT)
        normalized = [self._normalize_step(step) for step in steps]
        path = self._automation_file()
        data = _load_json(path, {})
        if not isinstance(data, dict):
            data = {}
        data[name] = {"name": name,
                      "description": str(args.get("description", "") or ""),
                      "steps": normalized,
                      "updated": time.strftime("%Y-%m-%d %H:%M")}
        _save_json(path, data)
        return ("Сценарий «%s» сохранён (%d шагов).\nФайл: %s\nЗапуск: "
                "automation_run name=%s" % (name, len(normalized), path, name))

    @staticmethod
    def _normalize_step(step):
        if isinstance(step, str):
            return {"pc": step}
        if isinstance(step, dict):
            if "pc" in step or "run" in step or "app" in step or "blender" in step or "wait" in step:
                return dict(step)
            if "tool" in step:                                  # совместимость
                tool = str(step.get("tool"))
                payload = step.get("args") or {}
                if tool == "pc_script":
                    return {"pc": str(payload.get("script", ""))}
                if tool == "run_command":
                    return {"run": str(payload.get("command", ""))}
                if tool == "app_open":
                    return {"app": str(payload.get("name", ""))}
                if tool == "blender_script":
                    return {"blender": str(payload.get("code", ""))}
        raise ValueError("Непонятный шаг: %r" % (step,))

    def _tool_automation_list(self, args):
        data = _load_json(self._automation_file(), {})
        if not isinstance(data, dict) or not data:
            return ("Сценариев пока нет. Создай: automation_save name=... "
                    "steps=[...].")
        rows = ["Сохранённые сценарии:"]
        for name, item in sorted(data.items()):
            steps = item.get("steps") or []
            note = item.get("description") or ""
            rows.append("· %s — %d шагов%s" % (name, len(steps),
                                               (" · " + note) if note else ""))
        return "\n".join(rows)

    def _tool_automation_run(self, args):
        name = slugify(args.get("name"), "automation")
        data = _load_json(self._automation_file(), {})
        name = resolve_key(data, name)
        item = data.get(name) if isinstance(data, dict) else None
        if not item:
            return "Сценарий «%s» не найден. Список: automation_list." % name
        steps = item.get("steps") or []
        if args.get("dry_run"):
            lines = ["План сценария «%s»:" % name]
            lines += ["%d. %s" % (index, self._describe_step(step))
                      for index, step in enumerate(steps, 1)]
            return "\n".join(lines)
        return self._run_steps(name, steps)

    @staticmethod
    def _describe_step(step):
        if "pc" in step:
            return "ввод: " + str(step["pc"])
        if "run" in step:
            return "команда: " + str(step["run"])
        if "app" in step:
            return "запуск программы: " + str(step["app"])
        if "blender" in step:
            return "код Blender (%d символов)" % len(str(step["blender"]))
        if "wait" in step:
            return "пауза %s мс" % step["wait"]
        return str(step)

    def run_steps(self, name, steps):
        """Публичная обёртка над ``_run_steps`` для смежных модулей.

        Нужна голосовым командам: они хранят шаги в том же формате, что и
        сценарии, и не должны дублировать исполнитель.
        """
        return self._run_steps(name, steps)

    def ask(self, title, text):
        """Публичная обёртка над ``_ask``: спросить подтверждение."""
        return self._ask(title, text)

    def _run_steps(self, name, steps):
        needs_command = any("run" in step for step in steps)
        needs_input = any("pc" in step for step in steps)
        if needs_command or needs_input:
            preview = "\n".join("%d. %s" % (index, self._describe_step(step))
                                for index, step in enumerate(steps, 1))
            if not self._ask("Запустить сценарий «%s»" % name,
                             "Будут выполнены шаги:\n%s" % preview):
                return "Запуск сценария «%s» отменён пользователем." % name
        done = []
        for index, step in enumerate(steps, 1):
            try:
                if "pc" in step:
                    try:
                        self._pc_control().run(str(step["pc"]))
                    except Exception as exc:
                        return ("Сценарий «%s» остановлен на шаге %d: %s"
                                % (name, index, exc))
                elif "app" in step:
                    self._pc_control().open_app(str(step["app"]))
                elif "wait" in step:
                    time.sleep(max(0.0, min(float(step["wait"]) / 1000.0, 30.0)))
                elif "run" in step:
                    result = _exec(self._shell_command(str(step["run"])),
                                   timeout=int(step.get("timeout", 180) or 180))
                    if result.get("code") != 0:
                        return ("Сценарий «%s» остановлен на шаге %d (код %s):\n%s"
                                % (name, index, result.get("code"),
                                   _tail(result.get("err") or result.get("out"), 1500)))
                elif "blender" in step:
                    answer = self._tool_blender_script({"code": step["blender"]})
                    if "кодом" not in answer and "ошибку" in answer.lower():
                        return "Сценарий «%s» остановлен на шаге %d:\n%s" % (name, index, answer)
                done.append(index)
            except Exception as exc:
                return ("Сценарий «%s» упал на шаге %d: %s\nВыполнено шагов: %d"
                        % (name, index, exc, len(done)))
        return "Сценарий «%s» выполнен: %d шагов." % (name, len(done))

    @staticmethod
    def _shell_command(command):
        text = str(command or "").strip()
        if not text:
            raise ValueError("Пустая команда сценария.")
        if any(ch in text for ch in ("\x00", "\r", "\n")):
            raise ValueError("Недопустимые управляющие символы в команде.")
        if sys.platform == "win32":
            return ["cmd.exe", "/c", text]
        return ["/bin/sh", "-c", text]

    def _tool_automation_delete(self, args):
        name = slugify(args.get("name"), "automation")
        path = self._automation_file()
        data = _load_json(path, {})
        name = resolve_key(data, name)
        if not isinstance(data, dict) or name not in data:
            return "Сценарий «%s» не найден." % name
        data.pop(name)
        _save_json(path, data)
        return "Сценарий «%s» удалён." % name

    # ------------------------------------------------------------ Задания
    def _tool_task_schedule(self, args):
        if sys.platform != "win32":
            return "Планировщик заданий доступен только в Windows."
        name = slugify(args.get("name"), "renikai-task")
        command = str(args.get("command", "") or "").strip()
        schedule = str(args.get("schedule", "") or "").lower()
        if not command:
            raise ValueError("Не указана команда задания.")
        mapping = {"once": "ONCE", "daily": "DAILY", "weekly": "WEEKLY",
                   "onlogon": "ONLOGON", "onstart": "ONSTART"}
        if schedule not in mapping:
            raise ValueError("schedule: once|daily|weekly|onlogon|onstart")
        cmd = ["schtasks", "/create", "/tn", name, "/tr", command,
               "/sc", mapping[schedule], "/f"]
        when = str(args.get("time", "") or "").strip()
        date = str(args.get("date", "") or "").strip()
        if schedule in {"once", "daily", "weekly"}:
            cmd += ["/st", when or "09:00"]
        if schedule in {"once", "weekly"} and date:
            cmd += ["/sd", date]
        if not self._ask("Задание планировщика",
                         "Создать задание «%s»?\n\nКоманда: %s\nРасписание: %s %s %s"
                         % (name, command, schedule, date, when)):
            return "Создание задания отменено пользователем."
        result = _exec(cmd, timeout=60)
        if result.get("code") != 0:
            return ("Не удалось создать задание (нужны права администратора для "
                    "onlogon/onstart):\n%s" % _tail(result.get("err") or result.get("out"), 1200))
        return "Задание «%s» создано (%s). Проверить: task_list." % (name, schedule)

    def _tool_task_list(self, args):
        if sys.platform != "win32":
            return "Планировщик заданий доступен только в Windows."
        needle = str(args.get("filter", "") or "").lower()
        result = _exec(["schtasks", "/query", "/fo", "CSV", "/nh"], timeout=60)
        if result.get("code") != 0:
            return "Не удалось прочитать задания: %s" % _tail(result.get("err"), 800)
        rows = []
        reader = csv.reader(io.StringIO(result.get("out", "")))
        for row in reader:
            if len(row) < 3:
                continue
            task_name, next_run, status = row[0], row[1], row[2]
            if needle and needle not in task_name.lower():
                continue
            rows.append("· %s — %s (%s)" % (task_name, next_run, status))
        if not rows:
            return "Заданий не найдено" + (" по фильтру «%s»." % needle if needle else ".")
        return "Задания планировщика:\n" + "\n".join(rows[:80])

    def _tool_task_delete(self, args):
        if sys.platform != "win32":
            return "Планировщик заданий доступен только в Windows."
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя задания.")
        if not self._ask("Удаление задания", "Удалить задание «%s»?" % name):
            return "Удаление отменено пользователем."
        result = _exec(["schtasks", "/delete", "/tn", name, "/f"], timeout=60)
        if result.get("code") != 0:
            return "Не удалось удалить задание: %s" % _tail(result.get("err"), 800)
        return "Задание «%s» удалено." % name

    # --------------------------------------------------------- Расписания
    def _schedule_runner(self):
        from core import schedule as _schedule
        return _schedule.ScheduleRunner(self.config, str(self.workspace or ""))

    def _tool_schedule_create(self, args):
        """Создать расписание внутри RenikAI.

        Фразу разбирает тот же модуль, что и страница настроек: если человек и
        модель понимают «по будням в 9:00» по-разному, это выяснится здесь, а не
        через сутки молчания.
        """
        from core import schedule as _schedule
        phrase = str(args.get("when", "") or "").strip()
        text = str(args.get("text", "") or "").strip()
        if not phrase:
            raise ValueError("Не указан график (when).")
        if not text:
            raise ValueError("Не указано, что делать (text).")
        parsed = _schedule.parse_when(phrase)
        if parsed is None:
            raise ValueError(
                "График не разобран: «%s». Примеры: «каждые 20 минут», «каждый "
                "час», «каждый день в 9:00», «по будням в 9:00», «по вт, чт в "
                "9:00», «через 2 часа», «завтра в 15:00»." % phrase)
        action = str(args.get("action", "remind") or "remind").strip().lower()
        if action not in _schedule.ACTIONS:
            raise ValueError("action: remind|prompt|command")
        rule = _schedule.default_rule()
        rule.update(parsed)
        rule.update({
            "name": str(args.get("name", "") or "").strip(),
            "action": action,
            "text": text,
            "idle_only": bool(args.get("idle_only", False)),
            "enabled": True,
        })
        saved, code, detail = self._schedule_runner().add(rule)
        if saved is None:
            raise ValueError(_schedule.problem_text(code, detail))
        moment = _schedule.next_run(saved)
        return ("Расписание «%s» создано (%s). Следующее срабатывание: %s. "
                "Работает, пока RenikAI открыт."
                % (saved["name"], _schedule.humanize(saved),
                   time.strftime("%d.%m.%Y %H:%M", time.localtime(moment))
                   if moment else "не сработает"))

    def _tool_schedule_list(self, args):
        from core import schedule as _schedule
        runner = self._schedule_runner()
        rules = runner.rules()
        problems = runner.problems()
        if not rules and not problems:
            return "Расписаний нет."
        lines = []
        for rule in rules:
            moment = _schedule.next_run(rule)
            lines.append("· %s — %s%s" % (
                rule["name"], _schedule.describe(rule),
                "" if not moment else " | следующее: " +
                time.strftime("%d.%m.%Y %H:%M", time.localtime(moment))))
        if problems:
            lines.append("Кривые записи:")
            for index, code, detail in problems:
                lines.append("· запись %d: %s"
                             % (index + 1, _schedule.problem_text(code, detail)))
        return "Расписания:\n" + "\n".join(lines)

    def _tool_schedule_delete(self, args):
        runner = self._schedule_runner()
        needle = str(args.get("name", "") or "").strip()
        if not needle:
            raise ValueError("Не указано имя расписания.")
        for rule in runner.rules():
            if needle == rule["id"] or needle.lower() in rule["name"].lower():
                runner.remove(rule["id"])
                return "Расписание «%s» удалено." % rule["name"]
        return "Расписание «%s» не найдено." % needle

    # --------------------------------------------------------------- Игры
    def _tool_game_macro_save(self, args):
        name = slugify(args.get("name"), "macro")
        macro = str(args.get("macro", "") or "")
        if not macro.strip():
            raise ValueError("Пустой макрос.")
        if len(macro) > 4000:
            raise ValueError("Макрос слишком длинный.")
        # Приводим к каноническому виду (переводы строк сохраняются — их нельзя
        # склеивать) и разбираем тем же parse_script, что и при проигрывании,
        # чтобы опечатка всплывала при сохранении, а не при запуске.
        try:
            from core.pc_control import normalize_macro, parse_script
        except ImportError:                                    # pragma: no cover
            macro = macro.strip()
        else:
            macro = normalize_macro(macro)
            try:
                parse_script(macro)
            except Exception as exc:
                raise ValueError("Макрос не разбирается: %s" % exc) from exc
        path = self._macro_file()
        data = _load_json(path, {})
        if not isinstance(data, dict):
            data = {}
        data[name] = {"name": name, "macro": macro,
                      "note": str(args.get("note", "") or ""),
                      "updated": time.strftime("%Y-%m-%d %H:%M")}
        _save_json(path, data)
        return ("Макрос «%s» сохранён.\nПроиграть: game_macro_play name=%s"
                % (name, name))

    def _tool_game_macro_list(self, args):
        data = _load_json(self._macro_file(), {})
        if not isinstance(data, dict) or not data:
            return "Макросов пока нет. Создай: game_macro_save name=... macro=..."
        rows = ["Сохранённые макросы:"]
        for name, item in sorted(data.items()):
            note = item.get("note") or ""
            macro = str(item.get("macro", ""))
            if "\n" in macro:
                # Многострочный макрос одной строкой выглядел бы как одно
                # действие — показываем начало и число действий.
                try:
                    from core.pc_control import macro_action_count
                    count = macro_action_count(macro)
                except Exception:                              # pragma: no cover
                    count = len([line for line in macro.splitlines() if line.strip()])
                preview = "%s … (действий: %d)" % (macro.splitlines()[0].strip(), count)
            else:
                preview = _tail(macro, 80)
            rows.append("· %s — %s%s" % (name, preview,
                                         (" · " + note) if note else ""))
        return "\n".join(rows)

    def _tool_game_macro_play(self, args):
        name = slugify(args.get("name"), "macro")
        data = _load_json(self._macro_file(), {})
        name = resolve_key(data, name)
        item = data.get(name) if isinstance(data, dict) else None
        if not item:
            return "Макрос «%s» не найден. Список: game_macro_list." % name
        repeat = max(1, min(int(args.get("repeat", 1) or 1), 20))
        pc = self._pc_control()
        for _ in range(repeat):
            try:
                answer = pc.run(str(item.get("macro", "")))
            except Exception as exc:
                return "Макрос «%s» не проигран: %s" % (name, exc)
            if not answer.get("ok"):
                return ("Макрос «%s» не проигран: %s"
                        % (name, answer.get("error", "неизвестная ошибка")))
        return "Макрос «%s» проигран (%d раз)." % (name, repeat)

    def _tool_game_status(self, args):
        from core.pc_control import classify_game
        rows = []
        rows.append("Управление мышью и клавиатурой: %s"
                    % ("включено" if self._flag("pc_control_enabled", False) else "выключено"))
        rows.append("Запуск программ: %s"
                    % ("разрешён" if self._flag("pc_control_launch", True) else "запрещён"))
        rows.append("Строгий режим: %s"
                    % ("да" if self._flag("pc_control_strict", False) else "нет"))
        try:
            processes = self._pc_control().backend.running_processes()
        except Exception as exc:                               # pragma: no cover
            return "\n".join(rows + ["Не удалось получить список процессов: %s" % exc])
        blocked = []
        games = []
        for proc in processes:
            kind, label = classify_game(proc)
            if kind == "blocked":
                blocked.append(label or proc)
            elif kind == "allowed":
                games.append(label or proc)
        rows.append("Игры с античитом запущены: %s"
                    % (", ".join(sorted(set(blocked))) if blocked else "нет"))
        rows.append("Дружелюбные игры запущены: %s"
                    % (", ".join(sorted(set(games))) if games else "нет"))
        if blocked:
            rows.append("Ввод в игры с античитом запрещён — это защита аккаунта.")
        return "\n".join(rows)

    # ---------------------------------------------------------------- Код
    _GIT_ACTIONS = {
        "status": ["status", "--short", "--branch"],
        "diff": ["diff"],
        "log": ["log", "--oneline", "-20"],
        "branch": ["branch", "-a"],
        "add": ["add"],
        "commit": ["commit"],
        "push": ["push"],
        "pull": ["pull"],
        "stash": ["stash"],
        "checkout": ["checkout"],
        "remote": ["remote", "-v"],
        "init": ["init"],
    }
    _GIT_NEEDS_CONFIRM = {"push", "pull", "init", "checkout", "commit", "stash"}

    def _tool_git_run(self, args):
        action = str(args.get("action", "") or "").lower()
        if action not in self._GIT_ACTIONS:
            raise ValueError("action: " + "|".join(sorted(self._GIT_ACTIONS)))
        if shutil.which("git") is None:
            return "Git не установлен или не в PATH."
        cwd = str(self._path(args.get("path", ".")).resolve())
        extra = [str(item) for item in (args.get("args") or [])]
        cmd = ["git"] + list(self._GIT_ACTIONS[action]) + extra
        if action in self._GIT_NEEDS_CONFIRM:
            if not self._ask("Git: %s" % action, "Выполнить в %s:\n%s"
                             % (cwd, " ".join(cmd))):
                return "Git-%s отменён пользователем." % action
        result = _exec(cmd, timeout=120, cwd=cwd)
        if not result.get("found"):
            return "Git недоступен: %s" % result.get("err")
        body = _tail((result.get("out") or "") + "\n" + (result.get("err") or ""), 5000)
        if result.get("code") != 0:
            return "git %s — код %s:\n%s" % (action, result.get("code"), body or "(пусто)")
        return "git %s:\n%s" % (action, body or "(нет вывода)")

    def _tool_project_detect(self, args):
        info = detect_project(self._path(args.get("path", ".")))
        if not info["kinds"]:
            return ("Не удалось определить тип проекта в %s. Известные маркеры "
                    "(pyproject.toml, package.json, Cargo.toml, go.mod, "
                    "Dockerfile) не найдены." % info["path"])
        rows = ["Проект: %s" % info["path"],
                "Типы: " + ", ".join(info["kinds"])]
        for task in ("install", "run", "test", "build", "lint"):
            command = info["commands"].get(task)
            if command:
                rows.append("%s: %s" % (task, " ".join(command)))
        return "\n".join(rows)

    def _tool_project_run(self, args):
        task = str(args.get("task", "") or "").lower()
        if task not in {"install", "run", "test", "build", "lint"}:
            raise ValueError("task: install|run|test|build|lint")
        info = detect_project(self._path(args.get("path", ".")))
        command = info["commands"].get(task)
        if not command:
            return ("Для задачи «%s» в %s не нашлось подходящей команды. "
                    "Типы проекта: %s." % (task, info["path"],
                                           ", ".join(info["kinds"]) or "неизвестно"))
        if args.get("dry_run"):
            return "Будет выполнено в %s:\n%s" % (info["path"], " ".join(command))
        if not self._ask("Запуск проекта: %s" % task,
                         "Выполнить в %s:\n%s" % (info["path"], " ".join(command))):
            return "Запуск отменён пользователем."
        result = _exec(command, timeout=int(args.get("timeout", 600) or 600),
                       cwd=str(info["path"]))
        if not result.get("found"):
            return "Команда недоступна: %s" % result.get("err")
        body = _tail((result.get("out") or "") + "\n" + (result.get("err") or ""), 6000)
        state = "успешно" if result.get("code") == 0 else "с кодом %s" % result.get("code")
        return "project_run %s завершился %s:\n%s" % (task, state, body or "(нет вывода)")

    # ----------------------------------------------------------- Программы
    def _tool_app_find(self, args):
        query = str(args.get("query", "") or "").strip()
        if not query:
            raise ValueError("Укажи, что искать.")
        limit = max(1, min(int(args.get("limit", 20) or 20), 60))
        matches = find_apps(query, limit)
        if not matches:
            return ("Программа «%s» не найдена ни в меню «Пуск», ни в PATH, ни "
                    "среди установленных. Уточни название или дай путь к .exe."
                    % query)
        rows = ["Найденные программы:"]
        for item in matches:
            rows.append("· %s — %s" % (item["name"], item["path"]))
        rows.append("Запуск: app_open name=<путь> или pc_script open <имя>.")
        return "\n".join(rows)

    def _tool_app_help(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Укажи программу.")
        matches = find_apps(name, 5)
        if not matches:
            return "Программа «%s» не найдена на этом компьютере." % name
        best = matches[0]
        rows = ["Программа: %s" % best["name"],
                "Путь: %s" % best["path"]]
        meta = _installed_program_meta(name)
        if meta:
            if meta.get("version"):
                rows.append("Версия: %s" % meta["version"])
            if meta.get("publisher"):
                rows.append("Издатель: %s" % meta["publisher"])
        if len(matches) > 1:
            rows.append("Другие совпадения: " + "; ".join(m["path"] for m in matches[1:]))
        rows.append("Запустить: app_open name=%s" % best["path"])
        return "\n".join(rows)

    def _tool_winget_search(self, args):
        query = str(args.get("query", "") or "").strip()
        if not query:
            raise ValueError("Укажи, что искать в winget.")
        if shutil.which("winget") is None:
            return "winget не найден. Установи «App Installer» из Microsoft Store."
        result = _exec(["winget", "search", "--accept-source-agreements", query],
                       timeout=90)
        if not result.get("found"):
            return "winget недоступен."
        body = _tail(result.get("out") or result.get("err"), 4000)
        return "winget search «%s»:\n%s" % (query, body or "(пусто)")

    def _tool_winget_install(self, args):
        package = str(args.get("id", "") or "").strip()
        if not package:
            raise ValueError("Укажи id пакета (из winget_search).")
        if shutil.which("winget") is None:
            return "winget не найден. Установи «App Installer» из Microsoft Store."
        if not self._ask("Установка программы",
                         "Установить через winget пакет:\n%s" % package):
            return "Установка отменена пользователем."
        result = _exec(["winget", "install", "--id", package, "-e",
                        "--accept-package-agreements", "--accept-source-agreements",
                        "--silent"], timeout=900)
        body = _tail((result.get("out") or "") + "\n" + (result.get("err") or ""), 5000)
        if result.get("code") != 0:
            return "winget install завершился с кодом %s:\n%s" % (result.get("code"), body)
        return "Пакет %s установлен.\n%s" % (package, body)

    # ------------------------------------------------------ Голосовые команды
    def _command_book(self):
        """Книга голосовых команд, подключённая к исполнителю сценариев.

        Исполнитель передаётся ссылкой на ``run_steps``: голосовые команды
        хранят шаги в том же формате, что сценарии, и не должны дублировать
        логику запуска.
        """
        if getattr(self, "_book_obj", None) is None:
            from core.command_book import VoiceCommandBook
            self._book_obj = VoiceCommandBook(
                workspace=self.workspace, runner=self.run_steps, ask=self._ask)
        return self._book_obj

    def _tool_command_save(self, args):
        book = self._command_book()
        phrases = args.get("phrases")
        if isinstance(phrases, str):
            phrases = [part.strip() for part in phrases.split(";") if part.strip()]
        if not isinstance(phrases, list) or not phrases:
            raise ValueError("Нужен непустой список phrases — фразы активации.")
        optional = args.get("optional")
        if isinstance(optional, str):
            optional = [part.strip() for part in optional.split(";") if part.strip()]
        steps = args.get("steps")
        if not isinstance(steps, list) or not steps:
            text = str(args.get("steps_text", "") or "")
            if not text.strip():
                raise ValueError(
                    "Нужны шаги: steps (список) или steps_text (одна строка — "
                    "один шаг).")
            steps = parse_scenario_text(text)
        if not steps:
            raise ValueError("Команда не содержит ни одного шага.")
        if len(steps) > AUTOMATION_LIMIT:
            raise ValueError("Слишком много шагов: максимум %d." % AUTOMATION_LIMIT)
        normalized = [self._normalize_step(step) for step in steps]
        entry = book.save(
            args.get("name"), phrases, normalized,
            folder=args.get("folder"), confirm=bool(args.get("confirm")),
            bind=bool(args.get("bind", True)), optional=optional,
            description=args.get("description"),
            old_name=str(args.get("old_name") or "").strip() or None)
        return ("Голосовая команда «%s» сохранена.\nФразы: %s\nШагов: %d\n"
                "Проверить: command_hear phrase=%s"
                % (entry["name"], ", ".join(entry["phrases"]), len(normalized),
                   entry["phrases"][0]))

    def _tool_command_list(self, args):
        book = self._command_book()
        folder_filter = str(args.get("folder", "") or "").strip().lower()
        grouped = book.folders()
        if not grouped:
            return ("Голосовых команд пока нет. Создай: command_save name=... "
                    "phrases=[...] steps_text=...")
        data = book.all()
        lines = []
        for folder, names in grouped.items():
            if folder_filter and folder_filter not in folder.lower():
                continue
            lines.append("%s:" % folder)
            for name in names:
                item = data.get(name, {})
                lines.append("  · %s — фразы: %s; шагов: %d%s"
                             % (name, ", ".join(item.get("phrases") or []) or "нет",
                                len(item.get("steps") or []),
                                "; подтверждение" if item.get("confirm") else ""))
        if not lines:
            return "В папке «%s» команд нет." % args.get("folder")
        return "Голосовые команды:\n" + "\n".join(lines)

    def _tool_command_run(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя команды.")
        return self._command_book().run(name, dry_run=bool(args.get("dry_run")))

    def _tool_command_hear(self, args):
        phrase = str(args.get("phrase", "") or "").strip()
        if not phrase:
            raise ValueError("Не указана фраза.")
        return self._command_book().hear(phrase, dry_run=bool(args.get("dry_run")))

    def _tool_command_delete(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя команды.")
        if not self._command_book().delete(name):
            return "Голосовая команда «%s» не найдена." % name
        return "Голосовая команда «%s» удалена." % name

    # --------------------------------------------- Личность агента и кошелёк
    def _language(self):
        """Язык интерфейса из настроек. Пустая строка — «не знаю»."""
        if self.config is None:
            return ""
        try:
            return str(self.config.get("language", "") or "").strip().lower()
        except Exception:                                      # pragma: no cover
            return ""

    def _identity(self):
        """Визитка и кошелёк агента. Подтверждение — то же, что у сценариев.

        Валюта по умолчанию берётся из языка интерфейса: человек с украинским
        интерфейсом должен увидеть гривну, а не рубль. Явно заданная в визитке
        валюта остаётся главнее — язык её не перебивает.
        """
        if getattr(self, "_identity_obj", None) is None:
            from core.agent_identity import AgentIdentity, default_currency
            self._identity_obj = AgentIdentity(
                workspace=self.workspace, confirm=self._ask,
                currency=default_currency(self._language()))
        return self._identity_obj

    def _tool_identity_show(self, args):
        return self._identity().describe()

    def _tool_identity_set(self, args):
        fields = {}
        for key in ("name", "number", "email", "note", "currency"):
            if args.get(key) is not None:
                fields[key] = args.get(key)
        if args.get("card") is not None:
            fields["card_hint"] = args.get("card")
        for key in ("txn_limit", "period_limit"):
            if args.get(key) is not None:
                fields[key] = args.get(key)
        if not fields:
            raise ValueError("Не указано ни одного поля для изменения.")
        card = self._identity().update(**fields)
        from core.agent_identity import format_money
        rows = ["Данные агента обновлены.",
                "Имя: %s" % card["name"],
                "Номер: %s" % card["number"],
                "Почта: %s" % card["email"]]
        if card.get("card_hint"):
            rows.append("Кошелёк: %s (хранится только маска)" % card["card_hint"])
        rows.append("Лимиты: операция %s, период %s"
                    % (format_money(card["txn_limit"], card["currency"]),
                       format_money(card["period_limit"], card["currency"])))
        # Непонятный лимит молча заменяется значением по умолчанию. Молчать
        # об этом нельзя: пользователь думал, что поставил свой предел.
        for key, label in (("txn_limit", "лимит одной операции"),
                           ("period_limit", "лимит на период")):
            if key in fields and _as_float(fields[key]) != card[key]:
                rows.append("Внимание: %s «%s» не распознан — оставлено %s."
                            % (label, fields[key],
                               format_money(card[key], card["currency"])))
        return "\n".join(rows)

    def _tool_wallet_balance(self, args):
        from core.agent_identity import format_money
        state = self._identity().balance()
        return ("Кошелёк агента (учёт RenikAI, не банковский счёт)\n"
                "Остаток: %s\nПотрачено за %s: %s из %s\n"
                "Лимит одной операции: %s\nОпераций в журнале: %d"
                % (format_money(state["balance"], state["currency"]),
                   state["period"],
                   format_money(state["spent_period"], state["currency"]),
                   format_money(state["period_limit"], state["currency"]),
                   format_money(state["txn_limit"], state["currency"]),
                   state["operations"]))

    def _tool_wallet_topup(self, args):
        return self._identity().topup(args.get("amount"), args.get("note"))

    def _tool_wallet_pay(self, args):
        return self._identity().pay(args.get("amount"), args.get("to"),
                                    args.get("purpose"),
                                    dry_run=bool(args.get("dry_run")))

    def _tool_wallet_history(self, args):
        return self._identity().history(args.get("limit", 20))

    def _tool_outreach_draft(self, args):
        return self._identity().outreach(args.get("kind") or "письмо",
                                         args.get("to"), args.get("subject"),
                                         args.get("body"))

    # --------------------------------------------- Постоянные агенты («точки»)
    def _dots(self):
        """Точки, подключённые к исполнителю шагов.

        Исполнитель передаётся ссылкой: действия точки — тот же формат шагов,
        что у сценариев, и дублировать запуск нельзя. ``complete`` здесь
        намеренно **не** задан: набор возможностей не имеет доступа к модели.
        Точки выполняет приложение, а инструменты только создают их и просят
        запустить — так запуск работает независимо от того, откуда его позвали.
        """
        if getattr(self, "_dots_obj", None) is None:
            from core.dots import Dots
            self._dots_obj = Dots(workspace=self.workspace,
                                  runner=self.run_steps, ask=self._ask)
        return self._dots_obj

    def _tool_dots_save(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Нужно имя точки.")
        entry = self._dots().save(
            name, args.get("goal"),
            instructions=args.get("instructions"),
            mode=args.get("mode"),
            interval_minutes=args.get("interval_minutes"),
            provider=args.get("provider"),
            model=args.get("model"),
            may_act=bool(args.get("may_act")),
            confirm_actions=bool(args.get("confirm_actions", True)),
            max_runs_per_day=args.get("max_runs_per_day"),
            enabled=bool(args.get("enabled", True)),
            old_name=str(args.get("old_name") or "").strip() or None)
        rows = ["Точка «%s» сохранена." % entry["name"],
                "Цель: %s" % entry["goal"],
                "Режим: %s, пауза %d мин" % (entry["mode"],
                                             entry["interval_minutes"]),
                "Предел: %d запусков в сутки" % entry["max_runs_per_day"],
                "Действия: %s" % ("разрешены" if entry["may_act"] else "только отчёт")]
        if not entry["enabled"]:
            rows.append("Сейчас на паузе — включи через dots_resume.")
        else:
            rows.append("Работает, пока открыто приложение RenikAI. "
                        "Проверить: dots_show name=%s" % entry["name"])
        return "\n".join(rows)

    def _tool_dots_list(self, args):
        return self._dots().summary()

    def _tool_dots_show(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя точки.")
        return self._dots().describe(name)

    def _tool_dots_run(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя точки.")
        dots = self._dots()
        if args.get("dry_run"):
            return dots.run(name, dry_run=True)
        dot = dots.request_run(name)
        if dot is None:
            return "Точка «%s» не найдена." % name
        return ("Точка «%s» поставлена на запуск — приложение выполнит её в "
                "ближайшие секунды. Результат смотри в окне «Точки»."
                % dot["name"])

    def _tool_dots_pause(self, args):
        return self._dots_state(args, False, "поставлена на паузу",
                                "перестанет просыпаться")

    def _tool_dots_resume(self, args):
        return self._dots_state(args, True, "снова работает",
                                "запустится в ближайшие секунды")

    def _dots_state(self, args, enabled, done, note):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя точки.")
        dot = self._dots().set_enabled(name, enabled)
        if dot is None:
            return "Точка «%s» не найдена." % name
        return "Точка «%s» %s — %s." % (dot["name"], done, note)

    def _tool_dots_delete(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя точки.")
        if not self._dots().delete(name):
            return "Точка «%s» не найдена." % name
        return ("Точка «%s» удалена вместе с заметками и историей." % name)

    def _tool_dots_note(self, args):
        name = str(args.get("name", "") or "").strip()
        if not name:
            raise ValueError("Не указано имя точки.")
        text = str(args.get("text", "") or "").strip()
        if not text:
            raise ValueError("Пустая заметка — нечего запоминать.")
        rating = args.get("rating")
        dots = self._dots()
        if rating is None or rating == "":
            dots.note(name, text)
            return ("Заметка добавлена точке «%s». Она попадёт в подсказку "
                    "при следующих запусках." % name)
        dots.feedback(name, text, rating=rating)
        return ("Отзыв добавлен точке «%s». Он попадёт в подсказку при "
                "следующих запусках — это память о том, что важно человеку, "
                "а не обучение модели." % name)

    # ------------------------------------------------------- Долгая память
    def _memory_store(self):
        """Склад фактов. Один и тот же файл, что и у окна, — память общая."""
        if self.memory is None:
            from core.memory import LongMemory
            base = None
            try:
                from platformdirs import user_data_dir
                base = Path(user_data_dir("RenikAI"))
            except Exception:
                base = _data_dir(self.workspace)
            self.memory = LongMemory(base / "memory.sqlite3")
        return self.memory

    def _require_memory(self):
        """Долгая память не выключена человеком в настройках.

        Галочка «Помнить факты между чатами» гасит память целиком: окно
        перестаёт и подмешивать факты в подсказку, и записывать новые. Если бы
        инструменты её игнорировали, выключенная память продолжала бы тихо
        наполняться — то есть галочка была бы обманом.
        """
        if not self._flag("long_memory_enabled", True):
            raise ValueError(
                "Долгая память выключена в настройках («Помнить факты между "
                "чатами»). Ответь человеку без неё.")
        return self._memory_store()

    def _tool_memory_remember(self, args):
        from core.memory import CATEGORIES

        text = str(args.get("text") or "").strip()
        if len(text) < 3:
            raise ValueError("Нечего запоминать: текст факта пуст.")
        category = str(args.get("category") or "").strip().lower() or None
        if category is not None and category not in CATEGORIES:
            raise ValueError(
                "Неизвестная категория «%s». Допустимые: %s."
                % (category, ", ".join(CATEGORIES)))
        importance = args.get("importance")
        try:
            importance = int(importance) if importance is not None else None
        except (TypeError, ValueError):
            importance = None
        if importance is not None:
            importance = max(1, min(3, importance))
        memory = self._require_memory()
        created = memory.add(text, source="model", category=category,
                             importance=importance)
        row = None
        for item in memory.list_all():
            if item["text"] == text[:300]:
                row = item
                break
        if row is None:
            raise ValueError("Не удалось записать факт в долгую память.")
        if not created:
            return ("Этот факт уже был в памяти (id %d) — ничего не изменилось."
                    % row["id"])
        return ("Запомнил (%s, важность %d, id %d): %s"
                % (row["category"], row["importance"], row["id"], row["text"]))

    def _tool_memory_search(self, args):
        query = str(args.get("query") or "").strip()
        if not query:
            raise ValueError("Нужен запрос: что именно вспомнить.")
        limit = _as_float(args.get("limit"))
        limit = max(1, min(30, int(limit))) if limit else 8
        memory = self._require_memory()
        hits = memory.search(query, limit=limit)
        if not hits:
            return "В долгой памяти нет ничего по запросу «%s»." % query
        return "Из долгой памяти:\n" + "\n".join("- " + item for item in hits)

    def _tool_memory_list(self, args):
        from core.memory import CATEGORY_TITLES

        category = str(args.get("category") or "").strip().lower() or None
        limit = _as_float(args.get("limit"))
        limit = max(1, min(500, int(limit))) if limit else 100
        memory = self._require_memory()
        rows = memory.list_all(limit=limit)
        if category:
            rows = [row for row in rows if row["category"] == category]
        if not rows:
            return ("Долгая память пуста." if not category
                    else "В категории «%s» пока ничего нет." % category)
        lines = ["Долгая память (всего %d):" % memory.count()]
        for row in rows:
            lines.append("- [%s | %s | важность %d | id %d] %s"
                         % (CATEGORY_TITLES.get(row["category"], row["category"]),
                            row["source"], row["importance"], row["id"], row["text"]))
        return "\n".join(lines)

    def _tool_memory_forget(self, args):
        memory = self._require_memory()
        raw = args.get("id")
        if raw in (None, "", []):
            raise ValueError(
                "Нужен id факта (возьми его из memory_list). Удалять всю память "
                "сразу можно только по прямой просьбе человека.")
        try:
            fact_id = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("id факта должен быть числом.") from exc
        known = {row["id"] for row in memory.list_all(limit=500)}
        if fact_id not in known:
            raise ValueError("Факта с id %d в памяти нет." % fact_id)
        memory.forget(fact_id)
        return "Факт id %d удалён из долгой памяти." % fact_id

    # ----------------------------------------------- Незавершённая задача
    def _task_store(self):
        """Хранилище карточки задачи. Тот же файл, что и у окна."""
        if self.task_store is None:
            from core.agent_task import TaskStore
            base = None
            try:
                from platformdirs import user_data_dir
                base = Path(user_data_dir("RenikAI"))
            except Exception:
                base = _data_dir(self.workspace)
            self.task_store = TaskStore(base / "agent_task.json")
        return self.task_store

    def _tool_task_status(self, args):
        from core.agent_task import REASON_TITLES, format_steps

        task = self._task_store().load()
        if task is None or not task.is_meaningful():
            return ("Незавершённых задач нет: последняя работа доведена до "
                    "ответа либо ничего не запускалось.")
        lines = [task.describe(), "",
                 "Цель: %s" % task.goal,
                 "Где остановились: %s"
                 % REASON_TITLES.get(task.reason, task.reason)]
        if task.note:
            lines.append("Пояснение: %s" % task.note)
        if task.workspace:
            lines.append("Рабочая папка: %s" % task.workspace)
        if task.steps:
            lines.append("")
            lines.append("Шаги:")
            lines.append(format_steps(task.steps))
        return "\n".join(lines)

    def _tool_task_resume(self, args):
        task = self._task_store().load()
        if task is None or not task.is_meaningful():
            return ("Продолжать нечего: незавершённых задач нет. Просто "
                    "выполни текущую просьбу человека.")
        return task.to_prompt()

    def _tool_task_clear(self, args):
        store = self._task_store()
        task = store.load()
        if task is None:
            return "Незавершённых задач и не было."
        store.clear()
        return ("Незавершённая задача «%s» забыта — она больше не будет "
                "предлагаться к продолжению." % " ".join(task.goal.split())[:80])


# --------------------------------------------------------------------------
# Чистые функции: определение проекта и поиск программ
# --------------------------------------------------------------------------

def detect_project(path) -> dict:
    """Определить тип проекта и команды задач по файлам-маркерам."""
    root = Path(path).expanduser().resolve()
    result = {"path": str(root), "kinds": [], "commands": {}}
    if not root.is_dir():
        return result
    names = {item.name.lower() for item in root.iterdir()}
    kinds = result["kinds"]
    commands = result["commands"]
    python_runner = "python" if os.name == "nt" else "python3"

    if "pyproject.toml" in names or "requirements.txt" in names or "setup.py" in names:
        kinds.append("python")
        commands.setdefault("install", [python_runner, "-m", "pip", "install", "-r", "requirements.txt"]
                            if "requirements.txt" in names else [python_runner, "-m", "pip", "install", "-e", "."])
        commands.setdefault("test", [python_runner, "-m", "pytest", "-q"])
        commands.setdefault("lint", [python_runner, "-m", "ruff", "check", "."])
        main_py = root / "main.py"
        if main_py.is_file():
            commands.setdefault("run", [python_runner, "main.py"])
    if "package.json" in names:
        kinds.append("node")
        npm = "npm.cmd" if os.name == "nt" else "npm"
        commands.setdefault("install", [npm, "install"])
        commands.setdefault("test", [npm, "test"])
        commands.setdefault("build", [npm, "run", "build"])
        commands.setdefault("run", [npm, "start"])
    if "cargo.toml" in names:
        kinds.append("rust")
        commands.setdefault("build", ["cargo", "build"])
        commands.setdefault("test", ["cargo", "test"])
        commands.setdefault("run", ["cargo", "run"])
    if "go.mod" in names:
        kinds.append("go")
        commands.setdefault("build", ["go", "build", "./..."])
        commands.setdefault("test", ["go", "test", "./..."])
        commands.setdefault("run", ["go", "run", "."])
    if "dockerfile" in names or "docker-compose.yml" in names or "compose.yaml" in names:
        kinds.append("docker")
        commands.setdefault("build", ["docker", "build", "-t", root.name.lower() or "app", "."])
    if "bl_info" in "".join(p.name.lower() for p in root.glob("*.py")):
        kinds.append("blender-addon")
    return result


def _start_menu_shortcuts():
    """Ярлыки из меню «Пуск» и с рабочего стола (только Windows)."""
    if sys.platform != "win32":
        return []
    roots = []
    for env in ("APPDATA", "ProgramData"):
        base = os.environ.get(env)
        if base:
            roots.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    for env in ("USERPROFILE", "PUBLIC"):
        base = os.environ.get(env)
        if base:
            roots.append(Path(base) / "Desktop")
    items = []
    for root in roots:
        try:
            if not root.is_dir():
                continue
            for file in root.rglob("*.lnk"):
                items.append({"name": file.stem, "path": str(file)})
        except OSError:
            continue
    return items


def find_apps(query, limit=20):
    """Найти программы по подстроке: «Пуск», PATH, установленные (реестр)."""
    needle = str(query or "").strip().lower()
    if not needle:
        return []
    results = []
    seen = set()

    def push(name, path):
        key = str(path).lower()
        if key in seen or not path:
            return
        seen.add(key)
        results.append({"name": str(name), "path": str(path)})

    for item in _start_menu_shortcuts():
        if needle in item["name"].lower():
            push(item["name"], item["path"])
    for exe in ("", ".exe"):
        found = shutil.which(needle + exe)
        if found:
            push(Path(found).stem, found)
    for item in _installed_programs():
        if needle in item["name"].lower():
            push(item["name"], item.get("path") or item["name"])
    return results[:max(1, int(limit))]


def _installed_programs():
    """Установленные программы из реестра Windows."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:                                        # pragma: no cover
        return []
    rows = []
    roots = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, path in roots:
        try:
            with winreg.OpenKey(hive, path) as root:
                count = winreg.QueryInfoKey(root)[0]
                for index in range(count):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                            name = str(winreg.QueryValueEx(key, "DisplayName")[0])
                            try:
                                location = str(winreg.QueryValueEx(key, "InstallLocation")[0])
                            except OSError:
                                location = ""
                            rows.append({"name": name, "path": location})
                    except OSError:
                        continue
        except OSError:
            continue
    return rows


def _installed_program_meta(query):
    """Версия и издатель программы из реестра."""
    needle = str(query or "").strip().lower()
    if not needle or sys.platform != "win32":
        return {}
    try:
        import winreg
    except ImportError:                                        # pragma: no cover
        return {}
    roots = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, path in roots:
        try:
            with winreg.OpenKey(hive, path) as root:
                count = winreg.QueryInfoKey(root)[0]
                for index in range(count):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                            name = str(winreg.QueryValueEx(key, "DisplayName")[0])
                            if needle not in name.lower():
                                continue
                            meta = {"name": name}
                            for field, key_name in (("version", "DisplayVersion"),
                                                    ("publisher", "Publisher")):
                                try:
                                    meta[field] = str(winreg.QueryValueEx(key, key_name)[0])
                                except OSError:
                                    pass
                            return meta
                    except OSError:
                        continue
        except OSError:
            continue
    return {}


def parse_schedule(text):
    """Разобрать расписание в подсказку (используется в тестах и справке)."""
    mapping = {"once": "ONCE", "daily": "DAILY", "weekly": "WEEKLY",
               "onlogon": "ONLOGON", "onstart": "ONSTART"}
    key = str(text or "").strip().lower()
    return mapping.get(key)


# Префиксы мини-языка сценариев: «run: команда», «app: блокнот», «wait: 800».
_STEP_PREFIXES = (
    ("run:", "run"), ("cmd:", "run"), ("shell:", "run"),
    ("app:", "app"), ("open:", "app"),
    ("wait:", "wait"), ("pause:", "wait"),
    ("blender:", "blender"), ("bpy:", "blender"),
    ("pc:", "pc"), ("input:", "pc"),
)


# Многострочное значение оформляется блоком: «blender: <<», код, «>>».
# Блоком считается только ровно «<<»: «run: <<EOF» остаётся обычным heredoc.
_BLOCK_OPEN = "<<"
_BLOCK_CLOSE = ">>"


def _parse_wait(value, number):
    """Строка → число миллисекунд. Ошибки формулируются для человека."""
    try:
        milliseconds = int(float(value))
    except ValueError as exc:
        raise ValueError(
            "строка %d: пауза должна быть числом в миллисекундах, "
            "а не %r" % (number, value)) from exc
    if milliseconds < 0:
        raise ValueError("строка %d: пауза не может быть отрицательной" % number)
    return milliseconds


def _read_block(lines, index, number, prefix):
    """Собрать строки до ``>>``. Возвращает ``(текст, следующий index)``."""
    collected = []
    while index < len(lines):
        raw = lines[index]
        index += 1
        if raw.strip() == _BLOCK_CLOSE:
            if not collected:
                raise ValueError("строка %d: блок «%s %s» пуст"
                                 % (number, prefix, _BLOCK_OPEN))
            return "\n".join(collected), index
        collected.append(raw.rstrip())
    raise ValueError("строка %d: блок «%s %s» не закрыт — нужна строка %s"
                     % (number, prefix, _BLOCK_OPEN, _BLOCK_CLOSE))


def parse_scenario_text(text):
    """Многострочный текст → список шагов сценария.

    Одна строка — один шаг. Строка без известного префикса считается
    командой ввода (как в pc_script). Пустые строки и строки, начинающиеся
    с ``#``, пропускаются.

    Если после префикса идёт ровно ``<<``, значение собирается построчно до
    строки ``>>`` — так в сценарий попадает многострочный код (обычно Blender).
    Отступы внутри блока сохраняются как есть. Ошибки формулируются для
    человека.
    """
    steps = []
    lines = str(text or "").splitlines()
    index = 0
    while index < len(lines):
        number = index + 1
        line = lines[index].strip()
        index += 1
        if not line or line.startswith("#"):
            continue
        lowered = line.lower()
        for prefix, key in _STEP_PREFIXES:
            if not lowered.startswith(prefix):
                continue
            value = line[len(prefix):].strip()
            if not value:
                raise ValueError("строка %d: после «%s» пусто" % (number, prefix))
            if key == "wait":
                steps.append({"wait": _parse_wait(value, number)})
                break
            if value == _BLOCK_OPEN:
                block, index = _read_block(lines, index, number, prefix)
                steps.append({key: block})
                break
            steps.append({key: value})
            break
        else:
            steps.append({"pc": line})
    return steps


# Порядок проверки совпадает с _describe_step и _run_steps: если в шаге
# случайно оказалось несколько ключей, выбирается тот же, что и при запуске.
_STEP_ORDER = ("pc", "run", "app", "blender", "wait")


def step_to_text(step):
    """Один шаг → текст мини-языка. Пустая строка, если шаг непонятен.

    Многострочное значение оформляется блоком ``key: <<`` … ``>>``: иначе
    мини-язык его не выразит и отступы кода потеряются.
    """
    if not isinstance(step, dict):
        return "pc: " + " ".join(str(step).split())
    for key in _STEP_ORDER:
        if key not in step:
            continue
        value = step[key]
        if key == "wait":
            return "wait: %s" % value
        text = str(value)
        if "\n" in text:
            return "%s: %s\n%s\n%s" % (key, _BLOCK_OPEN, text, _BLOCK_CLOSE)
        return "%s: %s" % (key, " ".join(text.split()))
    return ""


def scenario_to_text(steps):
    """Список шагов → текст мини-языка: обратное к ``parse_scenario_text``.

    Каждый шаг получает явный префикс, поэтому результат разбирается обратно в
    тот же список: ``parse_scenario_text(scenario_to_text(steps)) == steps`` для
    шагов с одним ключом. Многострочные значения (код Blender, длинные команды)
    сохраняются блоком ``<<`` … ``>>`` вместе с отступами, поэтому правка
    сценария в редакторе ничего не теряет.
    """
    lines = []
    for step in steps or []:
        line = step_to_text(step)
        if line:
            lines.append(line)
    return "\n".join(lines)


def has_multiline_steps(steps):
    """True, если в шагах есть многострочное значение (блок ``<<`` … ``>>``)."""
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        for key in ("pc", "run", "app", "blender"):
            if key in step and "\n" in str(step[key]):
                return True
    return False
