# -*- coding: utf-8 -*-
"""Права администратора: спросить один раз и запомнить на сессию.

Правила:

* инструменту, которому нужны права администратора, разрешение выдаётся
  **один раз за сессию** — дальше он работает молча;
* если в настройках выбрано «разрешать всё», вопрос задаётся **один раз
  на всё** сразу после полной загрузки окна, и больше не повторяется.

Важно различать две разные вещи:

1. **Согласие пользователя.** Это то, что спрашивает RenikAI. Оно нужно
   всегда — даже когда процесс уже запущен от администратора.
2. **Реальные права Windows.** Их нельзя выдать работающему процессу:
   токен выдаётся один раз, на старте. Поэтому если RenikAI запущен
   без прав, а операция их требует, мы выполняем именно эту операцию
   в отдельном процессе через ``ShellExecuteEx("runas")`` — тогда окно UAC
   покажет сама Windows. Запуск ``run_windows.bat`` от администратора
   снимает этот шаг совсем.

Спрашивать можно из любого потока: инструменты модели живут в ``to_thread``,
а диалоги Qt — только в главном потоке, поэтому вопрос кладётся в
очередь главного потока, а рабочий ждёт на ``threading.Event``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field

__all__ = ["ADMIN_TOOLS", "MODES", "is_admin", "ElevationGuard", "guard",
           "ask_on_main_thread", "relaunch_as_admin", "run_elevated_python"]

# Инструмент -> зачем ему администратор. Список намеренно короткий:
# спрашивать разрешение там, где оно не нужно, — это одно раздражение.
ADMIN_TOOLS = {
    "ram_optimize": "очистить standby-память и сбросить рабочие наборы "
                     "чужих процессов",
    "pc_script": "отправлять нажатия и клики в окна, запущенные от "
                 "администратора — без прав Windows молча их отбрасывает",
    "sys_optimize": "освободить память системным вызовом",
}

# ask — спрашивать один раз на инструмент; all — один раз на всё
# после загрузки; off — никогда не давать и не спрашивать.
MODES = ("ask", "all", "off")
_WAIT_SECONDS = 180.0


def is_admin() -> bool:
    """Запущен ли текущий процесс с правами администратора."""
    if sys.platform != "win32":
        getter = getattr(os, "geteuid", None)
        return bool(getter and getter() == 0)
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def ask_on_main_thread(title: str, text: str) -> bool:
    """Спросить разрешение диалогом. Безопасно из рабочего потока."""
    try:
        from PySide6.QtCore import QThread, QTimer
        from PySide6.QtWidgets import QApplication, QMessageBox
    except Exception:
        return False
    app = QApplication.instance()
    if app is None:
        return False

    def show() -> bool:
        box = QMessageBox(QMessageBox.Question, title, text,
                          QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        box.button(QMessageBox.Yes).setText("Разрешить")
        box.button(QMessageBox.No).setText("Отказать")
        return box.exec() == QMessageBox.Yes

    if QThread.currentThread() is app.thread():
        return show()
    answer: dict = {}
    ready = threading.Event()

    def run():
        try:
            answer["value"] = show()
        except Exception:
            answer["value"] = False
        finally:
            ready.set()

    QTimer.singleShot(0, app, run)
    if not ready.wait(_WAIT_SECONDS):
        return False  # вопрос висит слишком долго — считаем отказом
    return bool(answer.get("value"))


@dataclass
class ElevationGuard:
    """Помнит решения пользователя до конца сессии."""

    config: object = None
    asker: object = None
    granted: set = field(default_factory=set)
    refused: set = field(default_factory=set)
    all_granted: bool = False
    all_asked: bool = False

    def mode(self) -> str:
        value = "ask"
        getter = getattr(self.config, "get", None)
        if callable(getter):
            try:
                value = str(self.config.get("admin_mode", "ask") or "ask")
            except Exception:
                value = "ask"
        return value if value in MODES else "ask"

    def needs(self, tool: str) -> bool:
        return tool in ADMIN_TOOLS

    def reset(self) -> None:
        """Забыть все решения — как будто сессия только началась."""
        self.granted.clear()
        self.refused.clear()
        self.all_granted = False
        self.all_asked = False

    def _ask(self, title: str, text: str) -> bool:
        asker = self.asker or ask_on_main_thread
        try:
            return bool(asker(title, text))
        except Exception:
            return False

    def _uac_note(self) -> str:
        if is_admin():
            return ""
        return ("\n\nRenikAI запущен без прав администратора, поэтому Windows "
                "покажет своё окно UAC. Чтобы этого шага не было, "
                "запускайте run_windows.bat от имени администратора.")

    # ----------------------------------------------------------- запросы
    def ensure(self, tool: str) -> tuple[bool, str]:
        """Можно ли выполнять инструмент. Спрашивает не больше раза."""
        if not self.needs(tool):
            return True, ""
        mode = self.mode()
        if mode == "off":
            return False, ("Права администратора отключены в настройках "
                           "(«Настройки → Интерфейс и агент → Права администратора»).")
        if self.all_granted or tool in self.granted:
            return True, ""
        if tool in self.refused:
            return False, ("В этой сессии вы уже отказали этому инструменту "
                           "в правах администратора.")
        reason = ADMIN_TOOLS.get(tool, "выполнить системную операцию")
        text = ("Инструменту «%s» нужны права администратора, чтобы %s.\n\n"
                "Спрошу только один раз за эту сессию." % (tool, reason))
        if not self._ask("Права администратора", text + self._uac_note()):
            self.refused.add(tool)
            return False, "Пользователь не дал права администратора."
        self.granted.add(tool)
        return True, ""

    def preflight(self) -> bool:
        """Режим «разрешать всё»: один вопрос на всё после загрузки."""
        if self.mode() != "all" or self.all_asked or self.all_granted:
            return self.all_granted
        self.all_asked = True
        names = ", ".join(sorted(ADMIN_TOOLS))
        text = ("В настройках выбрано «разрешать всё». Выдать RenikAI права "
                "администратора сразу на всю сессию?\n\nЭто касается "
                "инструментов: %s.\n\nБольше в этой сессии спрашивать не буду."
                % names)
        self.all_granted = self._ask("Права администратора", text + self._uac_note())
        return self.all_granted

    def status(self) -> dict:
        return {"mode": self.mode(), "admin": is_admin(),
                "all_granted": self.all_granted,
                "granted": sorted(self.granted),
                "refused": sorted(self.refused)}


_GUARD: ElevationGuard | None = None


def guard(config=None, asker=None) -> ElevationGuard:
    """Один охранник на всё приложение: решения живут в нём."""
    global _GUARD
    if _GUARD is None:
        _GUARD = ElevationGuard()
    if config is not None:
        _GUARD.config = config
    if asker is not None:
        _GUARD.asker = asker
    return _GUARD


# ----------------------------------------------------- выполнение с правами
def _shell_execute_wait(exe: str, params: str, cwd: str, timeout: float) -> None:
    """ShellExecuteEx("runas") с ожиданием: одно окно UAC на операцию."""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS — даёт hProcess
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = params
    info.lpDirectory = cwd
    info.nShow = 0  # SW_HIDE
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        raise RuntimeError("Windows не дала повысить права (UAC отклонён).")
    if info.hProcess:
        ctypes.windll.kernel32.WaitForSingleObject(info.hProcess,
                                                   int(timeout * 1000))
        ctypes.windll.kernel32.CloseHandle(info.hProcess)


def run_elevated_python(code: str, timeout: float = 60.0) -> dict:
    """Выполнить короткий Python-код с правами администратора.

    Код должен положить результат в переменную ``RESULT``. Если RenikAI
    уже запущен от администратора, окна UAC не будет вовсе.
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = tempfile.mkdtemp(prefix="renik_elev_")
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    script = os.path.join(folder, "task.py")
    answer = os.path.join(folder, "out.json")
    body = (
        "import json, os, sys, traceback\n"
        "sys.path.insert(0, %r)\n"
        "os.chdir(%r)\n"
        'data = {"ok": True, "output": "", "error": ""}\n'
        "try:\n"
        "    scope = {}\n"
        "    exec(compile(%r, 'renik_elevated', 'exec'), scope)\n"
        '    data["output"] = str(scope.get("RESULT", ""))\n'
        "except Exception:\n"
        '    data["ok"] = False\n'
        '    data["error"] = traceback.format_exc(limit=3)\n'
        "with open(%r, 'w', encoding='utf-8') as handle:\n"
        "    json.dump(data, handle)\n"
        % (root, root, code, answer))
    try:
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(body)
        try:
            os.chmod(script, 0o600)
        except OSError:
            pass
        if is_admin() or sys.platform != "win32":
            subprocess.run([sys.executable, script], timeout=timeout,
                           capture_output=True)
        else:
            _shell_execute_wait(sys.executable, '"%s"' % script, root, timeout)
        if os.path.isfile(answer) and not os.path.islink(answer):
            with open(answer, encoding="utf-8") as handle:
                return json.load(handle)
        return {"ok": False, "output": "",
                "error": "Процесс с правами администратора не вернул ответ."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "",
                "error": "Операция не успела за %d с." % int(timeout)}
    except Exception as exc:
        return {"ok": False, "output": "", "error": str(exc)}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def relaunch_as_admin() -> bool:
    """Перезапустить RenikAI от администратора: одно окно UAC на всё."""
    if sys.platform != "win32" or is_admin():
        return False
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    entry = os.path.join(root, "main.py")
    try:
        import ctypes
        code = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, '"%s"' % entry, root, 1)
        return int(code) > 32
    except Exception:
        return False
