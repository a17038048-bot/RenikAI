import asyncio
import html
import inspect
import json
import re
import secrets
import tempfile
import threading
import time
from uuid import uuid4
from pathlib import Path

from PySide6.QtCore import (Qt, Signal, QTimer, QRect, QRectF, QPoint, QPointF, QProcess, QSize,
                            QProcessEnvironment, QObject, QElapsedTimer, QAbstractAnimation, QEvent)
from PySide6.QtGui import (QKeyEvent, QImage, QIcon, QPixmap, QPainterPath, QRegion, QTextCursor,
                           QPainter, QKeySequence, QShortcut, QColor, QRadialGradient, QPen)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QToolButton, QLineEdit, QListWidget,
    QListWidgetItem, QComboBox, QDoubleSpinBox, QTextEdit, QVBoxLayout, QHBoxLayout,
    QMessageBox, QFileDialog, QMenu, QInputDialog, QProgressDialog, QStackedLayout, QDialog,
    QStackedWidget, QTabBar, QSizePolicy, QSplitter
)
from providers.registry import PROVIDERS, create_provider, configured_model, is_local
from agents.presets import AGENTS
from core import access
from core import context_compaction
from core import hooks
from core import idle
from core.local_model_manager import LocalModelManager
from core import links
from core import agent_modes
from core import project_instructions
from core import schedule
from core import subagents
from core import ui_sounds
from core import voice_language
from core import voice_quality
from core import workflows
from core.attachments import AttachmentStore
from core.agent_run import (
    CEILING, STALLED, RunState, DEFAULT_TOTAL_CEILING,
)
from core.agent_task import (
    CEILING as CEILING_TASK, CP_INTERNAL, ERROR as ERROR_TASK,
    RUNNING as RUNNING_TASK, STOPPED as STOPPED_TASK,
    STALLED as STALLED_TASK, AgentTask, Checkpoint, CheckpointStore,
    TaskStore, card_problem, checkpoint_problem, parse_steps,
)
from core.effects import (
    EffectError, EffectLedger, MATCH, RESUME_BAD_STEP, RESUME_NOTHING,
    RESUME_UNREADABLE, ResumePlan, effect_key, effect_title, merge_steps,
    merge_title, plan_resume, resume_prompt, resume_title,
)
from core.tool_executor import (ToolExecutor, TOOL_SYSTEM_PROMPT, TOOL_DEFINITIONS,
                                CONSOLE_TOOL_DEFINITIONS, plan_round_batch)
from core.video_mcp import VIDEO_TOOL_DEFINITIONS, LocalVideoMCPClient
from core.console_manager import ConsoleHub
from core.update_manager import UpdateAuthError, UpdateManager, locked_update_manager
from core.api_load_balancer import ApiLoadBalancer
from core.skill_manager import SkillManager
from core.text_cleanup import clip_tool_result
from core.model_memory import busy_models
from core.version import __version__
from .chat_view import ChatFindBar, ChatView, StreamState
from .settings_dialog import SettingsDialog
from .prompt_dialog import PromptDialog
from .console_dialog import ConsoleDialog
from .load_balancer_dialog import LoadBalancerDialog
from .effects import NeonTrailOverlay, AmbientHudOverlay
from .core_field import CoreField, STATE_COMPUTING, STATE_ERROR, STATE_IDLE
from .cyber_button import CyberButton, HexButton, OrbSendButton
from .antigravity_right_panel import AntigravityRightPanel
from .cursor import MagneticCursorOverlay
from .sounds import install as install_ui_sounds
from .media_background import MediaBackground
from . import anim
from .local_models_dialog import LocalModelsDialog
from .model_setup_dialog import ModelSetupDialog
from .skills_dialog import SkillsDialog
from .capabilities_dialog import CapabilitiesDialog
from .quick_switcher import QuickSwitcher
from .cinematic import StatusTicker, LetterboxGlow
from .keybindings_dialog import KeybindingsDialog
from .voice_button import VoiceButton
from core.opencode_client import OpenCodeServerClient
from .icons import decorate, icon
from .flow_layout import FlowLayout
from .theme_engine import apply_to_application, build_theme, ui_mode_is_tactical
from . import panel_registry
from .hud_chrome import (HudCorners, HudDivider, HudPulse, HudToolbar,
                         ShineOverlay, GlowHoverOverlay, ListHoverGlowOverlay,
                         AuraBorderOverlay)
from .smooth_scroll import install_smooth_scroll
from core.extensions import ExtensionManager
from core.keybindings import KeybindingController, ACTIONS as KEYBINDING_ACTIONS
from i18n import tr, set_language
from core.plugin_system import PluginRuntime
from .plugins_dialog import PluginsDialog
from .controllers.chat_controller import ChatController
from .controllers.voice_controller import VoiceController
from .controllers.agent_controller import AgentController
from .controllers.menu_controller import MenuController


# --------------------------------------------------------------------------
# Ленивые модули.
#
# Редактор видео и голосовой стек тянут Qt Multimedia, opencode-клиент и
# numpy — вместе это ~350 мс на старте, хотя нужны они только когда
# пользователь реально открывает редактор или включает микрофон. Поэтому
# импортируем их при первом обращении, а не при загрузке окна.
# --------------------------------------------------------------------------
_LAZY_MODULES: dict = {}


def _lazy_module(key, importer):
    module = _LAZY_MODULES.get(key)
    if module is None:
        module = importer()
        _LAZY_MODULES[key] = module
    return module


def video_editor():
    """Модуль редактора видео (Qt Multimedia + opencode-клиент)."""
    return _lazy_module("video_editor", lambda: __import__(
        "ui.video_editor", fromlist=["video_editor"]))


def voice_module():
    """Модуль голосового ввода (numpy + faster-whisper)."""
    return _lazy_module("voice", lambda: __import__(
        "core.voice", fromlist=["voice"]))


def apply_voice_migrations(config):
    """Разовые правки настроек голоса. Зовётся один раз, из GUI-потока.

    Живёт отдельной функцией, а не строчками в ``MainWindow.__init__``,
    ровно по одной причине: разовую правку надо **проверять**. В конструкторе
    окна её нельзя ни позвать, ни покормить нарочным конфигом, а непроверяемая
    правка живёт по слухам — и следующая такая же её тихо переписывает.

    Здесь же, а не в ``build_transcriber``: тот зовётся из worker-потока
    Whisper, а ``config.set`` пишет ``settings.json`` без блокировки — гонка
    портила файл.

    Возвращает список того, что **изменилось** (для теста и для лога): пустой
    список — «ничего не трогали». Правки, которые ничего не пишут, в него не
    попадают: отметка «миграция сделана» — не изменение настройки.
    """
    changed = []
    # Модель распознавания base → small. «Баланс» по умолчанию совпадал с
    # ``DEFAULTS`` только на бумаге: и ``build_transcriber``, и страница
    # настроек, и оверлей читали ``small``, а ``config_manager`` объявлял
    # ``base``. Кто ставил настройку заново, получал ``base``.
    if not config.get("voice_model_migrated", False):
        if str(config.get("voice_model", "") or "") in ("", "base"):
            config.set("voice_model", "small")
            changed.append("voice_model")
        config.set("voice_model_migrated", True)
    # Раньше здесь язык **угадывался за человека**: при «Определять
    # автоматически» принудительно ставился ``uk``, потому что авто-детект на
    # коротком клипе (0.5-2 с) выдавал случайный язык. Угадывание убрано:
    # язык короткой фразы берётся из явного выбора человека, а если его нет —
    # из языка, который Whisper уже услышал у него самого (``core.voice_language``).
    # Отметка остаётся на месте, но ничего не пишет: отличить «человек выбрал
    # uk» от «за него выбрали» уже нельзя, и переписывать чужую настройку —
    # тем более при ``0`` в ней — мы не станем. Отметка нужна, чтобы более
    # старые сборки, где угадывание ещё живо, не вернулись к нему на этой
    # машине.
    if not config.get("voice_language_migrated", False):
        config.set("voice_language_migrated", True)
    # Модель озвучки Groq переехала: ``playai-tts`` Groq отключил 31.12.25.
    # Сохранённое значение ведёт в никуда — синтез падает, а человек ищет
    # причину в ключе. Переводим **только** отключённые id: чужой выбор,
    # даже странный, не переписываем.
    if not config.get("voice_tts_model_migrated", False):
        try:
            from core import cloud_voice
            retired = cloud_voice.RETIRED_TTS_MODELS
        except Exception:  # noqa: BLE001 - правка не должна ронять запуск
            retired = {}
        current = str(config.get("voice_tts_cloud_model", "") or "").strip()
        if current in retired:
            config.set("voice_tts_cloud_model", retired[current])
            changed.append("voice_tts_cloud_model")
        config.set("voice_tts_model_migrated", True)
    return changed


THINKING_LEVELS = {
    "off": "Мысли: выкл",
    "low": "Мысли: low",
    "normal": "Мысли: normal",
    "high": "Мысли: high",
    "max": "Мысли: max",
}

# Старые значения из settings.json продолжают работать.
THINKING_ALIASES = {"maximum": "max", "minimal": "low", "": "normal"}


def normalize_thinking_level(value):
    """Привести уровень мышления к одному из THINKING_LEVELS."""
    key = str(value or "").strip().lower()
    key = THINKING_ALIASES.get(key, key)
    return key if key in THINKING_LEVELS else "normal"

# UI refresh coalescing for streaming responses (ms). Re-rendering the whole
# bubble on every SSE chunk is O(n²) over the answer length and was the main
# cause of interface freezes during long generations.
STREAM_RENDER_INTERVAL_MS = 120

# Надзор за процессами: опрос раз в пять секунд. Чаще незачем — команда из
# файла и так доедет за один оборот, а перезапуск измеряется не миллисекундами.
SUPERVISOR_TICK_MS = 5000

TOOL_STATUS = {
    "list_files": "Просматриваю рабочую папку…",
    "read_file": "Читаю нужный файл…",
    "create_directory": "Создаю папку…",
    "write_file": "Сохраняю изменения в файл…",
    "append_file": "Дополняю файл…",
    "replace_in_file": "Точечно изменяю файл…",
    "search_files": "Ищу по файлам проекта…",
    "run_command": "Проверяю результат командой…",
    "web_search": "Ищу информацию в интернете…",
    "fetch_url": "Читаю веб-страницу…",
    "screen_watch": "Смотрю на экран пользователя…",
    "console_send": "Отправляю команду в выбранную консоль…",
    "console_read": "Читаю ответ выбранной консоли…",
    "probe_video": "Анализирую видео через ffprobe…",
    "execute_ffmpeg": "Выполняю монтаж FFmpeg…",
    "transcribe_audio": "Проверяю транскрипцию аудио…",
}

THINKING_INSTRUCTIONS = {
    "off": "",
    "low": "Отвечай коротко и по делу. План составляй только если задача из нескольких шагов, и тогда одной строкой в <plan>...</plan>.",
    "normal": "Перед сложным ответом дай короткий проверяемый план в <plan>...</plan>. Затем выполни задачу и обязательно дай финальный ответ.",
    "high": "Тщательно разбери задачу, дай структурированный проверяемый план в <plan>...</plan>, проверь важные предположения и результат. Не раскрывай скрытую цепочку внутренних рассуждений.",
    "maximum": "Работай максимально тщательно: составь проверяемый план в <plan>...</plan>, изучи доступные данные, выполни необходимые инструменты, протестируй результат и сделай финальную самопроверку. Не раскрывай скрытую цепочку внутренних рассуждений.",
}


# One source of truth for the composer hint. It is swapped out while the
# microphone is live and must always be restored afterwards.
# Псевдонимы: «max» — то же, что старый «maximum».
THINKING_INSTRUCTIONS.setdefault("max", THINKING_INSTRUCTIONS["maximum"])
THINKING_INSTRUCTIONS.setdefault("minimal", THINKING_INSTRUCTIONS["low"])


COMPOSER_PLACEHOLDER = "Сообщение RenikAI · @ файлы · / команды"


class VoiceBridge(QObject):
    """Thread-safe hop from the Whisper worker thread back to the GUI."""
    partial = Signal(str, int)
    finished = Signal(str, int)
    error = Signal(str, int)


class _DictationBars(QWidget):
    """Animated live level bars inside DictationStrip."""

    def __init__(self, accent_hex: str = "#38bdf8", parent=None):
        super().__init__(parent)
        self._bars = [0.12] * 16
        self._accent = QColor(accent_hex)
        self.setFixedSize(78, 16)

    def push_level(self, level: float):
        v = max(0.08, min(1.0, float(level or 0.0) * 1.45))
        self._bars.pop(0)
        self._bars.append(v)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        bw = 2.5
        gap = 2.3
        x = 1.0
        cy = self.height() / 2.0
        for val in self._bars:
            h = max(3.0, val * (self.height() - 2.0))
            col = QColor(self._accent)
            col.setAlpha(int(120 + 135 * val))
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x, cy - h / 2.0, bw, h), 1.2, 1.2)
            x += bw + gap
        p.end()


class DictationStrip(QFrame):
    """Inline Obsidian dictation strip inside `#composer` for live speech-to-text."""

    finishRequested = Signal()
    cancelRequested = Signal()

    def __init__(self, accent_hex: str = "#38bdf8", parent=None):
        super().__init__(parent)
        self.setObjectName("dictationStrip")
        self.setStyleSheet(
            "QFrame#dictationStrip {"
            "background: rgba(14, 20, 30, 225);"
            "border: 1px solid rgba(148, 163, 184, 0.22);"
            "border-radius: 8px;"
            "}"
        )
        self.setFixedHeight(32)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 8, 4)
        lay.setSpacing(8)

        self.dot_lbl = QLabel("●")
        self.dot_lbl.setStyleSheet("color:#ef4444;font-size:10px;background:transparent;")
        lay.addWidget(self.dot_lbl)

        self.status_lbl = QLabel(tr("Слушаю…"))
        self.status_lbl.setStyleSheet("color:#e2e8f0;font-size:11.5px;font-weight:600;background:transparent;")
        lay.addWidget(self.status_lbl)

        self.bars = _DictationBars(accent_hex, self)
        lay.addWidget(self.bars)

        self.timer_lbl = QLabel("00:00")
        self.timer_lbl.setStyleSheet("color:#94a3b8;font-size:11px;font-family:'Cascadia Mono',Consolas,monospace;background:transparent;")
        lay.addWidget(self.timer_lbl)

        lay.addStretch(1)

        done_btn_css = (
            "QPushButton { background: rgba(56,189,248,0.16); border: 1px solid rgba(56,189,248,0.34);"
            "border-radius: 6px; color: #e0f2fe; font-size: 11px; font-weight: 600; padding: 0 10px; }"
            "QPushButton:hover { background: rgba(56,189,248,0.28); color: #ffffff; }"
        )
        self.done_btn = decorate(QPushButton(tr("Готово")), "check", 11)
        self.done_btn.setFixedHeight(22)
        self.done_btn.setCursor(Qt.PointingHandCursor)
        self.done_btn.setStyleSheet(done_btn_css)
        self.done_btn.clicked.connect(self.finishRequested.emit)
        lay.addWidget(self.done_btn)

        self.cancel_btn = QToolButton()
        self.cancel_btn.setText("✕")
        self.cancel_btn.setFixedSize(22, 22)
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setToolTip(tr("Отменить диктовку"))
        self.cancel_btn.setStyleSheet(
            "QToolButton { background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08);"
            "border-radius: 6px; color: #94a3b8; font-size: 11px; padding: 0; }"
            "QToolButton:hover { background: rgba(248,113,113,0.16); border-color: rgba(248,113,113,0.35); color: #fca5a5; }"
        )
        self.cancel_btn.clicked.connect(self.cancelRequested.emit)
        lay.addWidget(self.cancel_btn)

        self._secs = 0
        self._sec_timer = QTimer(self)
        self._sec_timer.setInterval(1000)
        self._sec_timer.timeout.connect(self._tick_sec)
        self.hide()

    def _tick_sec(self):
        self._secs += 1
        self.timer_lbl.setText(f"{self._secs // 60:02d}:{self._secs % 60:02d}")

    def start(self, mic_label: str = ""):
        self._secs = 0
        self.timer_lbl.setText("00:00")
        if mic_label:
            self.status_lbl.setText(tr("Слушаю…"))
            self.status_lbl.setToolTip(mic_label)
        self._sec_timer.start()
        self.show()

    def stop(self):
        self._sec_timer.stop()
        self.hide()

    def set_level(self, level: float):
        self.bars.push_level(level)


class ObsidianToast(QFrame):
    """Subtle floating status toast anchored top-right inside MainWindow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("obsidianToast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            "QFrame#obsidianToast {"
            "background: rgba(14, 18, 28, 240);"
            "border: 1px solid rgba(56, 189, 248, 0.34);"
            "border-radius: 9px;"
            "}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 14, 7)
        lay.setSpacing(8)
        self.ico_lbl = QLabel()
        self.ico_lbl.setPixmap(icon("check").pixmap(14, 14))
        lay.addWidget(self.ico_lbl)
        self.msg_lbl = QLabel("")
        self.msg_lbl.setStyleSheet("color:#f1f5f9;font-size:12px;font-weight:600;background:transparent;")
        lay.addWidget(self.msg_lbl)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(2600)
        self._hide_timer.timeout.connect(self.hide)
        self.hide()

    def popup(self, message: str, kind: str = "ok"):
        colors = {
            "ok": ("rgba(34, 197, 94, 0.40)", "check"),
            "warn": ("rgba(245, 158, 11, 0.42)", "info"),
            "error": ("rgba(239, 68, 68, 0.45)", "info"),
            "info": ("rgba(56, 189, 248, 0.38)", "bolt"),
        }
        bcol, iname = colors.get(kind, colors["info"])
        self.setStyleSheet(
            f"QFrame#obsidianToast {{ background: rgba(14, 18, 28, 242); border: 1px solid {bcol}; border-radius: 9px; }}"
        )
        self.ico_lbl.setPixmap(icon(iname).pixmap(14, 14))
        self.msg_lbl.setText(str(message or ""))
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self._hide_timer.start()

    def reposition(self):
        p = self.parentWidget()
        if p is not None:
            rp = getattr(p, "right_panel", None)
            right_reserve = (rp.width() + 18) if (rp is not None and rp.isVisible()) else 22
            self.move(max(12, p.width() - self.width() - right_reserve), 96)


class PromptEdit(QTextEdit):
    submit = Signal()
    imagePasted = Signal(object)
    filesPasted = Signal(object)

    def __init__(self, config=None, parent=None):
        super().__init__(parent)
        self._config = config
        self._plain_enter_send = False
        self._completer = None
        self._min_height = 64
        self._max_auto_height = 176
        self._history: list[str] = []
        self._hist_index: int = -1
        self._hist_draft: str = ""
        self._drop_target = None
        self._saved_drop_ss = None
        self.setAcceptDrops(True)
        self._workspace_getter = lambda: str((self._config.get("workspace", "") if self._config else "") or "")
        self.textChanged.connect(self._on_prompt_text_changed)
        self.refresh_bindings(config)

    def push_history(self, text: str):
        clean = str(text or "").strip()
        if not clean:
            return
        if not self._history or self._history[-1] != clean:
            self._history.append(clean)
            if len(self._history) > 40:
                self._history = self._history[-40:]
        self._hist_index = -1
        self._hist_draft = ""

    def set_drop_target(self, widget):
        self._drop_target = widget

    def _set_drop_glow(self, active: bool):
        target = self._drop_target
        if target is None:
            return
        try:
            if active:
                if self._saved_drop_ss is None:
                    self._saved_drop_ss = target.styleSheet()
                target.setStyleSheet(
                    (self._saved_drop_ss or "")
                    + "\nQFrame#composer { border: 1px solid rgba(56, 189, 248, 0.72); background: rgba(14, 24, 38, 228); }"
                )
            elif self._saved_drop_ss is not None:
                target.setStyleSheet(self._saved_drop_ss)
                self._saved_drop_ss = None
        except Exception:
            pass

    def set_base_height(self, height: int):
        self._min_height = max(44, min(480, int(height or 64)))
        self.auto_fit_height()

    def auto_fit_height(self):
        try:
            doc_h = int(self.document().size().height() + 14)
        except Exception:
            doc_h = self._min_height
        target = max(self._min_height, min(max(self._min_height, self._max_auto_height), doc_h))
        if target != self.height():
            self.setFixedHeight(target)

    def _on_prompt_text_changed(self):
        self.auto_fit_height()
        self._notify_completer()

    def set_completer(self, popup, workspace_getter=None):
        self._completer = popup
        if workspace_getter is not None:
            self._workspace_getter = workspace_getter

    def _notify_completer(self):
        if self._completer is None:
            return
        try:
            anchor = self.parentWidget() or self
            ws = self._workspace_getter()
            self._completer.update_for_prompt(
                self.toPlainText(),
                self.textCursor().position(),
                ws,
                anchor,
            )
        except Exception:
            pass

    def refresh_bindings(self, config=None):
        """Re-read the send_message binding (called after rebinding too)."""
        cfg = config or self._config
        self._config = cfg
        if cfg is None:
            self._plain_enter_send = False
            return
        try:
            from core.keybindings import user_bindings
            sequences = user_bindings(cfg).get("send_message", [])
            # Пользователь может перебиндить отправку на голый Enter.
            self._plain_enter_send = any(
                str(s).strip().lower() in ("return", "enter") for s in sequences
            )
        except Exception:
            self._plain_enter_send = False

    def insertFromMimeData(self, source):
        if source.hasImage():
            self.imagePasted.emit(source.imageData())
            return
        if source.hasUrls():
            files = [url.toLocalFile() for url in source.urls() if url.isLocalFile()]
            if files:
                self.filesPasted.emit(files)
                return
        super().insertFromMimeData(source)

    def dragEnterEvent(self, event):
        mime = event.mimeData() if hasattr(event, "mimeData") else None
        if mime is not None and (mime.hasImage() or (mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()))):
            self._set_drop_glow(True)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        mime = event.mimeData() if hasattr(event, "mimeData") else None
        if mime is not None and (mime.hasImage() or (mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()))):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self._set_drop_glow(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_drop_glow(False)
        mime = event.mimeData() if hasattr(event, "mimeData") else None
        if mime is not None:
            if mime.hasUrls():
                files = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
                if files:
                    self.filesPasted.emit(files)
                    event.acceptProposedAction()
                    return
            if mime.hasImage():
                self.imagePasted.emit(mime.imageData())
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if self._completer is not None and self._completer.isVisible():
            k = event.key()
            if k == Qt.Key_Up:
                self._completer.move_selection(-1)
                return
            if k == Qt.Key_Down:
                self._completer.move_selection(1)
                return
            if k in (Qt.Key_Tab, Qt.Key_Return, Qt.Key_Enter):
                if not (event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)):
                    if self._completer.accept_current():
                        return
            if k == Qt.Key_Escape:
                self._completer.hide()
                return
        if not event.modifiers():
            k = event.key()
            if k == Qt.Key_Up and self._history:
                cur = self.textCursor()
                if cur.blockNumber() == 0 or not self.toPlainText():
                    if self._hist_index == -1:
                        self._hist_draft = self.toPlainText()
                        self._hist_index = len(self._history) - 1
                    elif self._hist_index > 0:
                        self._hist_index -= 1
                    self.setPlainText(self._history[self._hist_index])
                    end_c = self.textCursor()
                    end_c.movePosition(QTextCursor.End)
                    self.setTextCursor(end_c)
                    return
            elif k == Qt.Key_Down and self._hist_index >= 0:
                cur = self.textCursor()
                if cur.blockNumber() >= max(0, self.document().blockCount() - 1):
                    if self._hist_index < len(self._history) - 1:
                        self._hist_index += 1
                        self.setPlainText(self._history[self._hist_index])
                    else:
                        self._hist_index = -1
                        self.setPlainText(self._hist_draft)
                    end_c = self.textCursor()
                    end_c.movePosition(QTextCursor.End)
                    self.setTextCursor(end_c)
                    return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            mods = event.modifiers()
            if mods & Qt.ShiftModifier:
                super().keyPressEvent(event)  # новий рядок
                return
            if mods & Qt.ControlModifier:
                super().keyPressEvent(event)  # новий рядок (Ctrl+Enter)
                return
            # Обычный Enter всегда отправляет сообщение.
            self.submit.emit()
            return
        super().keyPressEvent(event)


class ComposerResizeHandle(QWidget):
    """Стильная ручка изменения размера поля ввода (drag to resize height)."""

    def __init__(self, target_input=None, config=None, parent=None):
        super().__init__(parent)
        self.target = target_input
        self.config = config
        self.setFixedHeight(10)
        self.setCursor(Qt.SizeVerCursor)
        self._dragging = False
        self._drag_start_y = 0
        self._drag_start_h = 0
        self.setToolTip(tr("Изменить размер поля ввода"))
        self.setMouseTracking(True)
        self._hovered = False

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.target is not None:
            self._dragging = True
            pos = event.globalPosition() if hasattr(event, "globalPosition") else event.globalPos()
            self._drag_start_y = pos.y()
            self._drag_start_h = self.target.height()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging and self.target is not None:
            pos = event.globalPosition() if hasattr(event, "globalPosition") else event.globalPos()
            delta = int(self._drag_start_y - pos.y())
            new_h = max(44, min(480, self._drag_start_h + delta))
            self.target.setFixedHeight(new_h)
            if self.config:
                self.config.set("composer_input_height", new_h)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = False
            self.update()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if self.target is not None:
            self.target.setFixedHeight(64)
            if self.config:
                self.config.set("composer_input_height", 64)
            self.update()
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        bar_w = 44
        bar_h = 3
        x = (w - bar_w) / 2.0
        y = (h - bar_h) / 2.0
        from PySide6.QtGui import QColor
        color = QColor("#7dd3fc" if self._hovered or self._dragging else "#232a3a")
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(x, y, bar_w, bar_h), 1.5, 1.5)


class StatusPill(QPushButton):
    """Cockpit status pill with a living organic breathing halo."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._pulse = 1.0
        self._busy = False
        self._last_drawn_pulse = None

    def set_pulse_alpha(self, val: float, busy: bool = False):
        prev_busy = self._busy
        self._pulse = float(val)
        self._busy = bool(busy)
        if (
            self._busy != prev_busy
            or self._last_drawn_pulse is None
            or abs(self._pulse - self._last_drawn_pulse) >= 0.05
        ):
            self._last_drawn_pulse = self._pulse
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        color = QColor(96, 165, 250) if self._busy else QColor(82, 183, 136)
        cy = self.height() / 2.0
        cx = 14.0
        center = QPointF(cx, cy)

        # Smooth organic breathing aura + crisp center dot (single indicator, zero overlap)
        r_outer = 8.0 if self._busy else (6.0 + 1.6 * self._pulse)
        grad = QRadialGradient(center, r_outer)
        c_hot = QColor(color)
        c_hot.setAlpha(int((36 if self._busy else 22) + 42 * self._pulse))
        c_mid = QColor(color)
        c_mid.setAlpha(int(10 + 18 * self._pulse))
        c_fade = QColor(color)
        c_fade.setAlpha(0)
        grad.setColorAt(0.0, c_hot)
        grad.setColorAt(0.55, c_mid)
        grad.setColorAt(1.0, c_fade)
        painter.setPen(Qt.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(center, r_outer, r_outer)

        # Crisp core dot inside halo
        core_col = QColor(color).lighter(128)
        core_col.setAlpha(235)
        painter.setBrush(core_col)
        painter.drawEllipse(center, 2.8, 2.8)

        # Concentric ripple wave when actively processing tasks
        if self._busy:
            ripple_r = 7.0 + 4.5 * self._pulse
            ripple_color = QColor(color)
            ripple_color.setAlpha(int(52 * (1.0 - self._pulse * 0.6)))
            painter.setPen(QPen(ripple_color, 1.1))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(center, ripple_r, ripple_r)

        painter.end()


class TitleBar(QFrame):
    #: Горизонтальные поля у кнопок верхней панели (QSS: ``padding: 0 10px``).
    _BTN_PAD = 20

    @classmethod
    def _fit_text(cls, button, extra=6):
        """Не дать кнопке сжаться уже собственной подписи.

        У ``QPushButton`` минимальная ширина выводится из текста, но QSS-поля
        в неё не входят: при нехватке места ряд сжимал «Расширенный» до 67 px,
        и подпись обрезалась на 44 px. Считаем по метрикам шрифта — тогда
        раскладка забирает место у распорок, а не у букв.
        """
        metrics = button.fontMetrics()
        need = metrics.horizontalAdvance(button.text().strip()) + cls._BTN_PAD + extra
        if not button.icon().isNull():
            need += button.iconSize().width() + 6
        button.setMinimumWidth(max(button.minimumWidth(), need))
        return button

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.drag = None
        self.setObjectName("topbar")
        self.setFixedHeight(48)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 6, 0)
        lay.setSpacing(10)
        # Brand mark: brackets-icon + name + version chip (gaming style).
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)

        self.sidebar_toggle_btn = decorate(QPushButton(""), "sidebar", 14)
        self.sidebar_toggle_btn.setObjectName("windowButton")
        self.sidebar_toggle_btn.setFixedSize(28, 28)
        self.sidebar_toggle_btn.setToolTip(tr("Боковая панель") + " · Ctrl+B")
        self.sidebar_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.sidebar_toggle_btn.setCheckable(True)
        self.sidebar_toggle_btn.setChecked(not bool(window.config.get("sidebar_collapsed", False)))
        self.sidebar_toggle_btn.clicked.connect(lambda: self.window.toggle_sidebar())
        self.sidebar_toggle_btn.setVisible(True)
        brand_row.addWidget(self.sidebar_toggle_btn)

        mark = QLabel()
        mark.setPixmap(icon("brackets").pixmap(18, 18))
        mark.setFixedSize(20, 20)
        brand_row.addWidget(mark)
        brand = QLabel("RenikAI")
        brand.setObjectName("brand")
        brand_row.addWidget(brand)
        self.subtitle = QLabel(f"v{__version__}")
        self.subtitle.setObjectName("brandSub")
        self.subtitle.setToolTip(f"RenikAI v{__version__} · task {window.task_number:02d}")
        brand_row.addWidget(self.subtitle)
        brand_row.addSpacing(6)
        self.route_chip = QLabel("all models")
        self.route_chip.setObjectName("hudBadge")
        self.route_chip.hide()
        brand_row.addWidget(self.route_chip)
        brand_wrap = QWidget()
        brand_wrap.setLayout(brand_row)
        lay.addWidget(brand_wrap)
        lay.addStretch(1)

        # Center: Breadcrumb + Workspace pill + Obsidian Command Palette trigger
        center_row = QHBoxLayout()
        center_row.setSpacing(10)
        self.breadcrumb = QLabel(tr("Главная"))
        self.breadcrumb.setObjectName("hudBreadcrumb")
        self.breadcrumb.setToolTip(tr("Текущий диалог"))
        center_row.addWidget(self.breadcrumb)

        ws_path = str(window.config.get("workspace", "") or "")
        ws_label = ws_path.replace("\\", "/").rstrip("/").split("/")[-1] if ws_path else tr("Проект")
        self.workspace_pill = decorate(QPushButton(ws_label), "folder", 12)
        self.workspace_pill.setObjectName("windowButton")
        self.workspace_pill.setFixedHeight(28)
        self.workspace_pill.setStyleSheet("padding: 0 10px;")
        self._fit_text(self.workspace_pill)
        self.workspace_pill.setCursor(Qt.PointingHandCursor)
        self.workspace_pill.setToolTip(ws_path or tr("Выбрать рабочую папку"))
        self.workspace_pill.clicked.connect(self.window.choose_workspace)
        center_row.addWidget(self.workspace_pill)

        self.cmd_pill = decorate(QPushButton(tr("Палитра команд") + " · Ctrl+K"), "search", 13)
        self.cmd_pill.setObjectName("topCmdPill")
        self.cmd_pill.setCursor(Qt.PointingHandCursor)
        self.cmd_pill.setFixedHeight(28)
        self.cmd_pill.setFixedWidth(256)
        self.cmd_pill.clicked.connect(self.window.open_command_palette)
        center_row.addWidget(self.cmd_pill)

        center_wrap = QWidget()
        center_wrap.setLayout(center_row)
        lay.addWidget(center_wrap)

        lay.addStretch()

        # Правый блок быстрых действий рабочей области (Obsidian Studio)
        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        self.ide_env_btn = decorate(QPushButton(tr("Среда") + " ▾"), "code", 13)
        self.ide_env_btn.setObjectName("windowButton")
        self.ide_env_btn.setFixedHeight(28)
        self.ide_env_btn.setMinimumWidth(84)
        self._fit_text(self.ide_env_btn)
        self.ide_env_btn.setStyleSheet("padding: 0 10px;")
        self.ide_env_btn.setToolTip(tr("Открыть проект во внешней IDE или окружении"))
        self.ide_env_btn.setCursor(Qt.PointingHandCursor)
        self.ide_env_btn.clicked.connect(lambda: self.window.open_ide_env_menu(self.ide_env_btn))
        actions_row.addWidget(self.ide_env_btn)

        self.extended_mode_btn = decorate(QPushButton(tr("Расширенный")), "sparkles", 12)
        self.extended_mode_btn.setObjectName("windowButton")
        self.extended_mode_btn.setCheckable(True)
        self.extended_mode_btn.setChecked(bool(window.config.get("extended_mode", False)))
        self.extended_mode_btn.setFixedHeight(28)
        self.extended_mode_btn.setToolTip(tr("Переключить компактный и расширенный режим интерфейса"))
        self.extended_mode_btn.setCursor(Qt.PointingHandCursor)
        self.extended_mode_btn.setStyleSheet(
            "QPushButton { padding: 0 10px; border-radius: 10px; font-size: 11px; font-weight: 600; color: #94a3b8; border: 1px solid rgba(255,255,255,0.08); background: rgba(255,255,255,0.03); }"
            "QPushButton:checked { color: #e0f9ff; border-color: rgba(0,240,255,0.50); background: rgba(0,240,255,0.14); }"
        )
        self.extended_mode_btn.toggled.connect(lambda on: self.window.set_extended_mode(bool(on), animate=True))
        self._fit_text(self.extended_mode_btn)
        actions_row.addWidget(self.extended_mode_btn)

        self.toolbar_toggle_btn = decorate(QPushButton(""), "brackets", 13)
        self.toolbar_toggle_btn.setObjectName("windowButton")
        self.toolbar_toggle_btn.setFixedSize(28, 28)
        self.toolbar_toggle_btn.setToolTip(tr("Верхняя панель"))
        self.toolbar_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.toolbar_toggle_btn.clicked.connect(self.window.toggle_toolbar)
        actions_row.addWidget(self.toolbar_toggle_btn)

        self.jarvis_hub_btn = decorate(QPushButton(""), "visual", 13)
        self.jarvis_hub_btn.setObjectName("windowButton")
        self.jarvis_hub_btn.setFixedSize(28, 28)
        self.jarvis_hub_btn.setToolTip(tr("Подключение программ и нейросеть") + " · Ctrl+Shift+J")
        self.jarvis_hub_btn.setCursor(Qt.PointingHandCursor)
        self.jarvis_hub_btn.clicked.connect(lambda: self.window.open_jarvis_hub())
        actions_row.addWidget(self.jarvis_hub_btn)

        self.right_panel_toggle_btn = decorate(QPushButton(""), "sidebar", 13)
        self.right_panel_toggle_btn.setObjectName("windowButton")
        self.right_panel_toggle_btn.setFixedSize(28, 28)
        self.right_panel_toggle_btn.setToolTip(tr("Правая панель (Браузер / Медиа)") + " · Ctrl+Shift+B")
        self.right_panel_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.right_panel_toggle_btn.setCheckable(True)
        self.right_panel_toggle_btn.setChecked(bool(window.config.get("right_panel_visible", False)))
        self.right_panel_toggle_btn.clicked.connect(lambda: self.window.toggle_right_panel())
        actions_row.addWidget(self.right_panel_toggle_btn)

        actions_wrap = QWidget()
        actions_wrap.setLayout(actions_row)
        lay.addWidget(actions_wrap)
        lay.addSpacing(8)

        try:
            _acc = window._accent_hex()
            GlowHoverOverlay(self.sidebar_toggle_btn, _acc, radius=6)
            GlowHoverOverlay(self.cmd_pill, _acc, radius=6)
            GlowHoverOverlay(self.ide_env_btn, _acc, radius=6)
            GlowHoverOverlay(self.toolbar_toggle_btn, _acc, radius=6)
            GlowHoverOverlay(self.jarvis_hub_btn, _acc, radius=6)
            GlowHoverOverlay(self.right_panel_toggle_btn, _acc, radius=6)
        except Exception:
            pass

        # Right cluster: window controls only.
        self._make_window_buttons(lay)

    def update_breadcrumb(self, title: str):
        display = str(title or "").strip()
        if not display or display == "Новый чат":
            display = tr("Новый чат")
        if len(display) > 36:
            display = display[:34] + "…"
        self.breadcrumb.setText(f"{display}")

    def retranslate_ui(self):
        if hasattr(self, "ide_env_btn"):
            self.ide_env_btn.setText(tr("Среда") + " ▾")
            self.ide_env_btn.setToolTip(tr("Открыть проект во внешней IDE или окружении"))
        if hasattr(self, "extended_mode_btn"):
            self.extended_mode_btn.setText(tr("Расширенный"))
            self.extended_mode_btn.setToolTip(tr("Переключить компактный и расширенный режим интерфейса"))
        if hasattr(self, "toolbar_toggle_btn"):
            self.toolbar_toggle_btn.setToolTip(tr("Верхняя панель"))
        if hasattr(self, "jarvis_hub_btn"):
            self.jarvis_hub_btn.setToolTip(tr("Подключение программ и нейросеть") + " · Ctrl+Shift+J")
        if hasattr(self, "right_panel_toggle_btn"):
            self.right_panel_toggle_btn.setToolTip(tr("Правая панель (Браузер / Медиа)") + " · Ctrl+Shift+B")
        self.update_breadcrumb(getattr(self.window, "chat_title", "") or "")
        # Перевод меняет длину подписи: «Среда» длиннее «Env», и кнопка
        # должна заново потребовать место, а не обрезаться на узком окне.
        for btn in (getattr(self, "workspace_pill", None),
                    getattr(self, "ide_env_btn", None),
                    getattr(self, "extended_mode_btn", None)):
            if btn is not None:
                self._fit_text(btn)

    def _make_window_buttons(self, lay):
        # SVG icons instead of unicode glyphs (renders consistently at any DPI).
        def add(icon_name, name, fn, size=14):
            b = QPushButton()
            b.setObjectName(name)
            b.setIcon(icon(icon_name))
            b.setIconSize(QSize(size, size))
            b.setFixedSize(34, 28)
            b.clicked.connect(fn)
            b.setCursor(Qt.PointingHandCursor)
            lay.addWidget(b)
            return b
        add("minimize", "windowButton", self.window.showMinimized)
        self.max_button = add("maximize", "windowButton", self.window.toggle_max)
        add("close", "closeButton", self.window.close)

    def update_max_icon(self, maximized: bool):
        self.max_button.setIcon(icon("restore" if maximized else "maximize"))

    def mouseDoubleClickEvent(self, event):
        self.window.toggle_max()

    def mousePressEvent(self, event):
        self.drag = event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self.drag and not self.window.isMaximized():
            self.window.move(event.globalPosition().toPoint() - self.drag)
            self.window.add_neon_trail(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event):
        self.drag = None


class MainWindow(QMainWindow):
    # Плагины регистрируют ui.action и ui.page из worker-потоков;
    # queued-сигнал доставляет список в GUI-поток (QTimer оттуда не
    # срабатывает).
    _pluginUiActions = Signal(list)
    _pluginUiPages = Signal(list)
    _discoveryReady = Signal(object)

    def __init__(self, config, db, api_balancer=None, window_group=None, task_number=1):
        super().__init__()
        self.chat_ctrl = ChatController(self)
        self.voice_ctrl = VoiceController(self)
        self.agent_ctrl = AgentController(self)
        self.menu_ctrl = MenuController(self)
        self._pluginUiActions.connect(self._apply_plugin_ui_actions)
        self._pluginUiPages.connect(self._apply_plugin_ui_pages)
        self._discoveryReady.connect(self._on_startup_discovery_done)
        self.config = config
        # UI language must be known before any widgets are built.
        set_language(self.config.get("language", "ru"))
        try:
            from i18n import install_auto_retranslate
            install_auto_retranslate()
        except Exception:
            pass
        # One-time migration: отправка теперь обычным Enter (Ctrl+Enter —
        # новый рядок). Старые сохранённые бинды Ctrl+Return обновляем.
        if not self.config.get("keybindings_migrated", False):
            stored = self.config.get("keybindings", {}) or {}
            if stored.get("send_message") in (["Ctrl+Return", "Ctrl+Enter"], ["Ctrl+Return"], ["Ctrl+Enter"]):
                stored["send_message"] = ["Return"]
                self.config.set("keybindings", stored)
            self.config.set("keybindings_migrated", True)
        # One-time: перебивание голосом по умолчанию ВЫКЛ — на колонках эхо
        # озвучки в микрофон убивало TTS. Кто хочет (наушники) — включит
        # галочку «Перебивание голосом» в настройках.
        if not self.config.get("voice_barge_in_migrated", False):
            self.config.set("voice_barge_in", False)
            self.config.set("voice_barge_in_migrated", True)
        # One-time: скриншот-картинка в тикере ВЫКЛ по умолчанию — не-vision
        # модель на ней «думает вечно» (API отвергает/тупит). OCR-текст идёт
        # всегда, картинку включают вручную для vision-моделей.
        if not self.config.get("screen_vision_migrated", False):
            self.config.set("screen_ticker_vision", False)
            self.config.set("screen_vision_migrated", True)
        # One-time правки настроек голоса — отдельной функцией: в конструкторе
        # окна их нельзя ни позвать, ни проверить, а непроверяемая разовая
        # правка живёт по слухам.
        apply_voice_migrations(self.config)
        self.db = db
        self.api_balancer = api_balancer or ApiLoadBalancer()
        self.window_group = window_group if window_group is not None else []
        self.task_number = task_number
        self.window_group.append(self)
        self.cid = None
        # Уровень доступа текущего чата. None — «взять из настроек»: так
        # смена настройки по умолчанию меняет и уже открытые такие чаты.
        self._chat_access_level = None
        self.generation = None
        # Buffered state of the running generation (see ui.chat_view.StreamState).
        # Survives chat switches so streams keep running and re-attach when
        # their chat is opened again.
        self.active_stream = None
        # Remote Control HTTP bridge. Сам сервер поднимается лениво
        # (см. свойство ``remote_bridge``): его импорт тянет aiohttp.web и
        # стоит ~90 мс на старте, хотя нужен только при работе с AIRI.
        # Токен ПОСТОЯННЫЙ (в конфиге) — клиенты настраиваются один раз.
        self._remote_bridge = None
        bridge_token = str(self.config.get("bridge_token", "") or "")
        if not bridge_token:
            import secrets as _secrets
            bridge_token = _secrets.token_urlsafe(20)
            self.config.set("bridge_token", bridge_token)
        self._remote_bridge_token = bridge_token
        self.pending_files = []
        self.temporary_pending = set()
        self.attachments = AttachmentStore(self.config)
        # Локальные модели: профили, очередь запусков и предел памяти. Менеджер
        # знает только настройки и клиент, а «какая модель сейчас отвечает»
        # спрашивает у окна — иначе он выгрузил бы модель посреди ответа.
        self.local_models = LocalModelManager(
            self.config, translate=tr, busy=self.busy_local_models)
        # Модель, которую мы подняли последней. Нужна, чтобы отпустить её на
        # минималки, когда человек выберет другую.
        self._active_local_model = ""
        # Долгосрочная память «как в ChatGPT»: локальный SQLite фактов.
        try:
            from platformdirs import user_data_dir
            from core.memory import LongMemory
            self.memory = LongMemory(Path(user_data_dir("RenikAI")) / "memory.sqlite3")
        except Exception:
            self.memory = None
        # Голосовые напоминания («напомни через 10 минут …»): свой TTS,
        # чтобы срабатывали даже при закрытом голосовом оверлее.
        # ReminderManager хранит их в JSON — переживают перезапуск,
        # просроченные (пока приложение было закрыто) срабатывают сразу.
        from core.tts import Speaker as _TtsSpeaker
        from core.reminders import ReminderManager
        self._reminder_speaker = _TtsSpeaker(self.config)
        self.reminders = ReminderManager(self, on_fire=self._fire_reminder)
        # Зрение экрана: тикер скриншотов по мотивам AIRI vision ticker.
        self._ticker_task = None
        self._ticker_state = {"path": "", "ocr": "", "ts": 0.0}
        # Планировщик точек создаётся при первом обращении: если точек нет,
        # он не тратит ни памяти, ни времени на старте.
        self._dots_runtime = None
        self.console_hub = ConsoleHub(config)
        self.skill_manager = SkillManager()
        # Хуки: команды на события агента. Живут рядом с окном; рабочую
        # папку им подтягивает _sync_hook_workspace перед запуском.
        self.hook_runner = hooks.HookRunner(
            self.config, str(self.config.get("workspace", "") or ""))
        # Расписания: работа по графику и напоминания. Считает время модуль,
        # окно только исполняет — поэтому арифметику можно проверить тестами,
        # не поднимая окно.
        self.schedules = schedule.ScheduleRunner(
            self.config, str(self.config.get("workspace", "") or ""))
        self.schedule_timer = None
        # Под-агенты: модель и исполнитель внедряются сюда, поэтому сам
        # `core/subagents.py` ничего не знает ни про окно, ни про сеть — и его
        # логику (права, предохранитель, формат возврата) можно проверить
        # тестом на подставном исполнителе.
        self.subagent_runner = subagents.SubAgentRunner(
            complete=self._subagent_complete,
            make_executor=self._make_subagent_executor,
            config=self.config,
            on_event=self._on_subagent_event,
            workspace=str(self.config.get("workspace", "") or ""),
            image_content=self._subagent_image_content)
        # Сценарии: шаги выполняет тот же под-агент, поэтому запускатель
        # берёт его же — права, предохранитель и формат возврата уже
        # проверены там, и второй экземпляр разошёлся бы с первым.
        self.workflow_runner = workflows.WorkflowRunner(
            self.subagent_runner, config=self.config,
            on_event=self._on_workflow_event,
            workspace=str(self.config.get("workspace", "") or ""))
        self.console_dialog = None
        self._internal_pages = {}
        self.local_models_dialog = None
        # Вход в чат: если выбрана локальная модель, она должна быть уже в
        # памяти — иначе первый ответ ждёт загрузку гигабайт. Таймер, а не
        # прямой вызов: окно ещё собирается, а сеть и runtime не должны
        # задерживать показ.
        QTimer.singleShot(1500, self, self._warm_local_route)
        self._closing_after_consoles = False
        self.frame_ticks = 0
        self.ui_fps = 0
        self.session_prompt_tokens = 0
        self.session_output_tokens = 0
        self.current_route_name = ""
        self.live_prompt_tokens = 0
        self.live_output_tokens = 0
        self.resize(1360, 860)
        self.setMinimumSize(800, 600)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        # Фон рисует САМ родитель контента, а не соседний виджет в
        # QStackedLayout. Qt гарантированно перерисовывает предков
        # полупрозрачного ребёнка, но не обязан перерисовывать соседей:
        # из-за этого полупрозрачная оболочка ложилась поверх прошлого
        # кадра и в чате оставались «призраки» старого текста.
        stage = MediaBackground(self.config)
        stage.setObjectName("backgroundStage")
        stage.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.media_background = stage
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(0, 0, 0, 0)
        stage_layout.setSpacing(0)
        root = QFrame()
        root.setObjectName("appShell")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.title_bar = TitleBar(self)
        outer.addWidget(self.title_bar)
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)
        self.activity_rail = self.build_activity_rail()
        self.activity_rail.setParent(root)
        self.activity_rail.hide()  # Its actions are exposed by the new navigation.
        self.main_splitter = QSplitter(Qt.Horizontal)
        self.main_splitter.setObjectName("mainSplitter")
        self.main_splitter.setHandleWidth(4)
        body_row.addWidget(self.main_splitter, 1)
        outer.addLayout(body_row, 1)
        stage_layout.addWidget(root)
        self.setCentralWidget(stage)
        self.build_sidebar(self.main_splitter)
        self.build_workspace(self.main_splitter)
        self.right_panel = AntigravityRightPanel(self.config, parent=self)
        self.main_splitter.addWidget(self.right_panel)
        self.right_panel.closed.connect(self._on_right_panel_closed)
        self.right_panel.hubRequested.connect(self.open_jarvis_hub)
        self.right_panel.mentionFileRequested.connect(self._insert_file_mention)

        saved_sidebar_w = int(self.config.get("sidebar_width", 260) or 260)
        saved_sidebar_w = max(180, min(550, saved_sidebar_w))
        saved_right_w = int(self.config.get("right_panel_width", 380) or 380)
        saved_right_w = max(260, min(650, saved_right_w))
        right_visible = bool(self.config.get("right_panel_visible", False))
        self.right_panel.setVisible(right_visible)

        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setCollapsible(0, False)  # Keep the compact navigation reachable.
        self.main_splitter.setCollapsible(1, False)
        self.main_splitter.setCollapsible(2, True)

        if right_visible:
            self.main_splitter.setSizes([saved_sidebar_w, max(400, 1080 - saved_sidebar_w - saved_right_w), saved_right_w])
        else:
            self.main_splitter.setSizes([saved_sidebar_w, 1080 - saved_sidebar_w, 0])
        # Qt numbers splitter handles from one, not zero.
        self.main_splitter.splitterMoved.connect(
            lambda pos, handle: self._on_sidebar_splitter_moved(pos, handle - 1))

        # Shortcuts for toggling sidebars & Jarvis overlays
        QShortcut(QKeySequence("Ctrl+B"), self, self.toggle_sidebar)
        QShortcut(QKeySequence("Ctrl+\\"), self, self.toggle_sidebar)
        QShortcut(QKeySequence("Ctrl+Shift+B"), self, self.toggle_right_panel)
        QShortcut(QKeySequence("Ctrl+Shift+J"), self, self.open_jarvis_hub)
        QShortcut(QKeySequence("Ctrl+Alt+C"), self, self.open_connect_studio)

        if bool(self.config.get("sidebar_collapsed", False)):
            if hasattr(self.title_bar, "sidebar_toggle_btn"):
                self.title_bar.sidebar_toggle_btn.setChecked(False)
        self.ambient_overlay = AmbientHudOverlay(self.config, root)
        self.ambient_overlay.setGeometry(root.rect())
        self.trail_overlay = NeonTrailOverlay(self.config, self)
        self.trail_overlay.setGeometry(self.rect())
        # Инициализируем контекст QQuickWidget до показа окна: в противном
        # случае добавление первого QQuickWidget (например, 3D-аватар в превью
        # настроек) заставляет Qt на Windows пересоздать HWND главного окна,
        # из-за чего окно на мгновение закрывается и появляется снова.
        try:
            from PySide6.QtQuickWidgets import QQuickWidget
            self._quick_warmup = QQuickWidget(self)
            self._quick_warmup.hide()
        except Exception:
            self._quick_warmup = None
        # Магнитный курсор бренда: точка с glowing-кольцом вместо системной
        # стрелки. Слой прозрачен для мыши и слушает указатель через фильтр на
        # самом окне — attach() обязателен, иначе он не узнает ни одного
        # движения и останется невидимым.
        self.cursor_overlay = MagneticCursorOverlay(self.config, self)
        self.cursor_overlay.setGeometry(self.rect())
        self.cursor_overlay.attach(self)
        self.provider_changed(self.provider_combo.currentText())
        self.api_pool_changed(self.api_pool.isChecked())
        # HUD corner brackets sit on top of every other widget, behind the
        # window controls. They give the gaming "command deck" framing.
        self.hud_corners = HudCorners(self.config, root)
        self.hud_corners.setGeometry(root.rect())
        self.hud_corners.lower()
        # Cinematic overlays: the status ticker and letterbox glow are
        # owned by build_workspace, so we do not pre-assign them here.
        # The "TAKE 000" counter used to sit in the title bar. It was
        # removed on request; every call site below is guarded, so
        # keeping the attribute as None is enough.
        self.take_indicator = None
        # Early apply is cheap: only a few widgets exist yet, so Qt polishes
        # almost nothing. The later call from ``apply_visual_settings`` then
        # matches this stylesheet and becomes a no-op.
        self.apply_theme()
        self._refresh_provider_label()
        self._refresh_model_label()
        # Apply the user's UI-mode choice so the cinematic overlays
        # (letterbox, ticker, hud_corners) are hidden from frame 0 if
        # the user previously selected "standard" mode.
        self.apply_visual_settings()
        self.frame_timer = QTimer(self)
        self.frame_timer.setInterval({"eco": 66, "balanced": 33, "maximum": 16}.get(self.config.get("visual_performance", "balanced"), 33))
        self.frame_timer.timeout.connect(self.frame_tick)
        self.fps_timer = QTimer(self)
        self.fps_timer.setInterval(1000)
        self.fps_timer.timeout.connect(self.commit_fps)
        # Счётчик FPS нужен только когда HUD метрик виден: иначе это
        # тридцать пробуждений в секунду ради скрытой надписи.
        self._sync_metrics_timers()

        # Calm meditative breathing rhythm for the readiness indicator (~4.2s inhale/exhale cycle).
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        self._status_pulse_anim = QVariantAnimation(self)
        self._status_pulse_anim.setDuration(4200)
        self._status_pulse_anim.setEasingCurve(QEasingCurve.InOutSine)
        self._status_pulse_anim.setStartValue(0.45)
        self._status_pulse_anim.setKeyValueAt(0.5, 0.95)
        self._status_pulse_anim.setEndValue(0.45)
        self._status_pulse_anim.setLoopCount(-1)
        self._status_pulse_anim.valueChanged.connect(self._on_status_pulse)
        if anim.enabled(self.config):
            self._status_pulse_anim.start()

        # Права администратора: в режиме «разрешать всё» спрашиваем
        # один раз и сразу после того, как окно полностью собрано,
        # а не посреди сборки — иначе диалог встанет поверх пустоты.
        QTimer.singleShot(1500, self, self._admin_preflight)

    def _admin_preflight(self):
        """Один вопрос про права администратора на всю сессию.

        Режим берётся из настроек: ``ask`` — спрашиваем по одному
        разу на инструмент в момент первого вызова, ``all`` — один
        раз на всё здесь, ``off`` — не спрашиваем и не даём.
        """
        try:
            from core.elevation import guard
            guard(config=self.config).preflight()
        except Exception:
            pass  # вопрос о правах не должен мешать запуску окна

    def _on_status_pulse(self, val):
        if not hasattr(self, "task_status_pill") or not self.isVisible():
            return
        is_busy = getattr(self, "generation", None) is not None
        if hasattr(self.task_status_pill, "set_pulse_alpha"):
            self.task_status_pill.set_pulse_alpha(float(val), busy=is_busy)

    def _accent_hex(self):
        """Акцент темы строкой — для кнопок, которые рисуют себя сами.

        Акцент берётся из одного места (``theme_engine.accent_rgb``), иначе
        скошенные модули остались бы прежнего цвета после смены акцента.
        """
        try:
            from .theme_engine import accent_rgb
            return "#%02x%02x%02x" % tuple(accent_rgb(self.config))
        except Exception:                                   # noqa: BLE001
            return "#00f0ff"

    @staticmethod
    def fit_button_text(button, pad=20):
        """Не дать Qt срезать подпись: минимум по тексту, а не по ``sizeHint``.

        ``sizeHint`` кнопки считает место по своей начинке и для части
        подписей выходит меньше, чем нужно буквам, — тогда Qt срезает
        последний пиксель («Управлени…»). Меряем текст сами и поднимаем
        минимум. Одно место на все ряды: строка агента и панель сверху
        ломались одинаково.
        """
        need = button.fontMetrics().horizontalAdvance(button.text()) + pad
        if not button.icon().isNull():
            need += button.iconSize().width() + 6
        button.setMinimumWidth(max(button.minimumWidth(), need))
        return button

    def build_sidebar(self, content):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setMinimumWidth(244)
        side.setMaximumWidth(550)
        self.sidebar = side
        lay = QVBoxLayout(side)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.setSpacing(6)

        # 0. Верхняя навигация и брендинг (в стиле Zcode / Antigravity)
        brand_nav = QHBoxLayout()
        brand_nav.setContentsMargins(4, 2, 4, 4)
        brand_nav.setSpacing(6)
        brand_logo = QLabel("RenikAI")
        brand_logo.setStyleSheet("font-weight:800;font-size:14px;color:#ffffff;letter-spacing:0.8px;")
        brand_nav.addWidget(brand_logo)
        brand_nav.addStretch(1)

        self.btn_history_back = QToolButton()
        self.btn_history_back.clicked.connect(self._nav_history_back)
        self.btn_history_fwd = QToolButton()
        self.btn_history_fwd.clicked.connect(self._nav_history_fwd)

        self.btn_collapse_sidebar = decorate(QToolButton(), "sidebar", 14)
        self.btn_collapse_sidebar.setFixedSize(26, 26)
        self.btn_collapse_sidebar.setObjectName("sidebarNav")
        self.btn_collapse_sidebar.setToolTip(tr("Скрыть панель") + " · Ctrl+B")
        self.btn_collapse_sidebar.setCursor(Qt.PointingHandCursor)
        self.btn_collapse_sidebar.clicked.connect(lambda: self.toggle_sidebar(False))
        brand_nav.addWidget(self.btn_collapse_sidebar)
        lay.addLayout(brand_nav)

        # 1. Верхняя главная кнопка создания задачи / чата
        self.new_btn = decorate(QPushButton(tr("Новый чат") + "  ·  Ctrl+N"), "new", 16)
        self.new_btn.setObjectName("primary")
        self.new_btn.setMinimumHeight(38)
        self.new_btn.clicked.connect(lambda: asyncio.create_task(self.new_chat()))
        lay.addWidget(self.new_btn)

        # Пробігаючий блік при наведенні
        try:
            self.new_btn_shine = ShineOverlay(
                self.new_btn, self._accent_hex(),
                radius=int(self.config.get("corner_radius", 8) or 8))
        except Exception:                                   # noqa: BLE001
            self.new_btn_shine = None

        # 2. Быстрая компактная навигация в стиле Zcode / Antigravity IDE
        multitask = decorate(QPushButton(tr("Новая вкладка")), "tasks", 13)
        multitask.setObjectName("sidebarNav")
        multitask.setToolTip(tr("Открыть новый чат во вкладке"))
        multitask.clicked.connect(self.open_multitask_window)
        lay.addWidget(multitask)

        self.nav_automations = decorate(QPushButton(tr("Автоматизации")), "automation", 13)
        self.nav_automations.setObjectName("sidebarNav")
        self.nav_automations.setCursor(Qt.PointingHandCursor)
        self.nav_automations.setToolTip(tr("Сценарии автоматизации и макросы"))
        self.nav_automations.clicked.connect(self.open_capabilities)
        lay.addWidget(self.nav_automations)

        self.nav_marketplace = decorate(QPushButton(tr("Каталог плагинов")), "skills", 13)
        self.nav_marketplace.setObjectName("sidebarNav")
        self.nav_marketplace.setCursor(Qt.PointingHandCursor)
        self.nav_marketplace.setToolTip(tr("Скиллы, плагины, MCP и инструменты"))
        self.nav_marketplace.clicked.connect(lambda: self.open_workspace_page("store"))
        lay.addWidget(self.nav_marketplace)

        self.nav_import_agy = decorate(QPushButton(tr("Импорт из Antigravity")), "link", 13)
        self.nav_import_agy.setObjectName("sidebarNav")
        self.nav_import_agy.setCursor(Qt.PointingHandCursor)
        self.nav_import_agy.setToolTip(tr("Прочитать и перенести чаты из Google Antigravity"))
        self.nav_import_agy.clicked.connect(self.open_antigravity_import_dialog)
        lay.addWidget(self.nav_import_agy)

        # Плавні неонові ефекти наведення
        try:
            accent_hex = self._accent_hex()
            GlowHoverOverlay(self.btn_collapse_sidebar, accent_hex, radius=6)
            GlowHoverOverlay(multitask, accent_hex, radius=6)
            GlowHoverOverlay(self.nav_automations, accent_hex, radius=6)
            GlowHoverOverlay(self.nav_marketplace, accent_hex, radius=6)
            GlowHoverOverlay(self.nav_import_agy, accent_hex, radius=6)
        except Exception:
            pass

        # 3. Строка поиска задач и диалогов
        self.search = QLineEdit()
        self.search.setFixedHeight(32)
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(tr("Поиск чатов…"))
        self.chat_filter_timer = QTimer(self)
        self.chat_filter_timer.setSingleShot(True)
        self.chat_filter_timer.setInterval(150)
        self.chat_filter_timer.timeout.connect(lambda: self.filter_chats(self.search.text()))
        self.search.textChanged.connect(lambda _text: self.chat_filter_timer.start())
        lay.addWidget(self.search)

        # 4. Список проектов и диалогов — ОСНОВНАЯ ЧАСТЬ САЙДБАРА (максимальный stretch)
        self.chats = QListWidget()
        self.chats.setTextElideMode(Qt.ElideRight)
        self.chats.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.chats.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chats.itemClicked.connect(lambda item: asyncio.create_task(self.load_chat(item.data(Qt.UserRole))))
        self.chats.setContextMenuPolicy(Qt.CustomContextMenu)
        self.chats.customContextMenuRequested.connect(self.chat_menu)
        self.chats.verticalScrollBar().valueChanged.connect(lambda _value: self._refresh_widget_surface(self.chats))
        install_smooth_scroll(self.chats, enable_drag=True, config=self.config)
        try:
            self._chats_glow = ListHoverGlowOverlay(self.chats, self._accent_hex(), radius=7, intensity=0.9)
        except Exception:
            self._chats_glow = None
        lay.addWidget(self.chats, 1)

        # 5. Сворачиваемая панель инструментов (ТЗ: компактность, приоритет чатам)
        panel_registry.register_builtin_sidebar_panels()
        self.sidebar_tool_buttons = []
        panels = panel_registry.sidebar_panels()

        self.tools_drawer = QWidget()
        tools_lay = QVBoxLayout(self.tools_drawer)
        tools_lay.setContentsMargins(0, 4, 0, 4)
        tools_lay.setSpacing(4)

        tool_rows = {}
        for panel in panels:
            button = decorate(CyberButton(panel.label, self._accent_hex()),
                              panel.icon, 14)
            button.setProperty("capsule", True)
            self.sidebar_tool_buttons.append(button)
            if panel.tooltip:
                button.setToolTip(panel.tooltip)
            if panel.page:
                if panel_registry.workspace_page(panel.page) is None:
                    button.setEnabled(False)                # pragma: no cover
                    button.setToolTip(tr("Страница недоступна: %s") % panel.page)
                else:
                    button.clicked.connect(
                        lambda _checked=False, key=panel.page:
                        self.open_workspace_page(key))
            else:
                action = getattr(self, panel.action, None)
                if callable(action):
                    button.clicked.connect(
                        lambda _checked=False, fn=action: fn())
                else:                                      # pragma: no cover
                    button.setEnabled(False)
                    button.setToolTip(tr("Действие недоступно: %s") % panel.action)
            if not panel.slot:
                tools_lay.addWidget(button)
                continue
            if panel.slot not in tool_rows:
                row = FlowLayout(spacing=4)
                tool_rows[panel.slot] = row
                tools_lay.addLayout(row)
            button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            _need = button.fontMetrics().horizontalAdvance(button.text()) + 12
            if not button.icon().isNull():
                _need += button.iconSize().width() + 6
            button.setMinimumWidth(max(button.sizeHint().width() + 6, _need))
            tool_rows[panel.slot].addWidget(button)

        self.plugin_tools_layout = tool_rows.get("plugin-row")
        if self.plugin_tools_layout is None:               # pragma: no cover
            self.plugin_tools_layout = FlowLayout(spacing=4)
            tools_lay.addLayout(self.plugin_tools_layout)

        # Кнопка-переключатель видимости инструментов
        self.tools_toggle = QPushButton(tr("Инструменты") + f" · {len(self.sidebar_tool_buttons)} ▸")
        self.tools_toggle.setObjectName("sidebarToggle")
        self.tools_toggle.setCursor(Qt.PointingHandCursor)
        self.tools_toggle.setFixedHeight(26)
        self.tools_toggle.setCheckable(True)
        initial_open = bool(self.config.get("sidebar_tools_open", False))
        self.tools_toggle.setChecked(initial_open)
        self.tools_drawer.setVisible(initial_open)

        def _toggle_tools(checked):
            self.tools_drawer.setVisible(checked)
            self.tools_toggle.setText(tr("Инструменты") + f" · {len(self.sidebar_tool_buttons)} " + ("▾" if checked else "▸"))
            self.config.set("sidebar_tools_open", checked)

        self.tools_toggle.toggled.connect(_toggle_tools)
        _toggle_tools(initial_open)

        lay.addWidget(self.tools_toggle)
        lay.addWidget(self.tools_drawer)

        try:
            _acc_hex = self._accent_hex()
            GlowHoverOverlay(self.tools_toggle, _acc_hex, radius=6)
            for _tb in self.sidebar_tool_buttons:
                GlowHoverOverlay(_tb, _acc_hex, radius=8, intensity=0.8)
        except Exception:
            pass

        # 6. Нижняя карточка профиля (без игровых рангов; бейдж «Власник» для создателя/владельца + статус Telegram/Antigravity)
        account = QFrame()
        account.setObjectName("settingsCard")
        self._account_card = account
        al = QHBoxLayout(account)
        al.setContentsMargins(10, 8, 8, 8)
        al.setSpacing(6)
        u_name = str(self.config.get("user_name", "") or "").strip() or "oreon_oreon66"
        u_initial = u_name[0].upper() if u_name else "O"
        avatar = QLabel(u_initial)
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setFixedSize(28, 28)
        from .theme_engine import ACCENTS, accent_quad
        accent_color = accent_quad(self.config)[0]
        avatar.setStyleSheet(
            f"background:{accent_color};border-radius:14px;"
            f"font-weight:700;font-size:12px;color:#04121a;font-family:'Cascadia Mono','Consolas',monospace;"
        )
        self._account_avatar = avatar
        al.addWidget(avatar)
        txt = QVBoxLayout()
        txt.setSpacing(1)
        lbl_uname = QLabel(u_name)
        lbl_uname.setMinimumWidth(0)
        lbl_uname.setStyleSheet("font-weight:600;font-size:11.5px;color:#e2e8f0;")
        self._account_name_lbl = lbl_uname
        txt.addWidget(lbl_uname)
        u_role = str(self.config.get("user_role", "") or "").strip().lower()
        is_owner = (
            u_name.lower() in ("oreon_oreon66", "oreon", "owner", "admin", "creator")
            or u_role in ("owner", "creator", "admin")
        )
        self._account_is_owner = is_owner
        self._account_base_name = u_name
        owner_lbl = QLabel(tr("Владелец") if is_owner else tr("Профиль"))
        owner_lbl.setObjectName("ownerBadge")
        owner_lbl.setMinimumWidth(0)
        owner_lbl.setStyleSheet("font-size:10.5px;font-weight:600;color:#60a5fa;")
        if not is_owner:
            owner_lbl.setStyleSheet("font-size:10.5px;font-weight:500;color:#8b9bb4;")
        self._account_sub_lbl = owner_lbl
        txt.addWidget(owner_lbl)
        al.addLayout(txt, 1)
        _acc_btn_css = (
            "QPushButton#accountIconBtn { background:rgba(255,255,255,0.05); border:1px solid rgba(255,255,255,0.09);"
            "border-radius:8px; padding:0px; margin:0px; text-align:center; }"
            "QPushButton#accountIconBtn:hover { background:rgba(255,255,255,0.12); border-color:rgba(255,255,255,0.20); }"
        )
        connect_btn = decorate(QPushButton(""), "link", 13)
        connect_btn.setObjectName("accountIconBtn")
        connect_btn.setFixedSize(28, 28)
        connect_btn.setCursor(Qt.PointingHandCursor)
        connect_btn.setToolTip(tr("Подключение Antigravity, IDE и вход через Telegram"))
        connect_btn.setStyleSheet(_acc_btn_css)
        connect_btn.clicked.connect(lambda _c=False: self.open_connect_studio(1))
        self._account_connect_btn = connect_btn
        al.addWidget(connect_btn)
        settings = decorate(QPushButton(""), "settings", 13)
        settings.setObjectName("accountIconBtn")
        settings.setFixedSize(28, 28)
        settings.setCursor(Qt.PointingHandCursor)
        settings.setToolTip(tr("Настройки"))
        settings.setStyleSheet(_acc_btn_css)
        settings.clicked.connect(self.open_settings)
        try:
            GlowHoverOverlay(account, self._accent_hex(), radius=10, intensity=0.45)
            GlowHoverOverlay(connect_btn, self._accent_hex(), radius=7)
            GlowHoverOverlay(settings, self._accent_hex(), radius=7)
        except Exception:
            pass
        al.addWidget(settings)
        # Reading the Telegram identity goes through the OS keychain, and the
        # first keyring call in a process spends ~0.3 s importing backends.
        # Let the window paint first, then fill the card.
        QTimer.singleShot(120, self, self._refresh_account_card)
        lay.addWidget(account)
        from .glass_sidebar import GlassSidebar
        self.glass_nav = GlassSidebar(self, side)
        self.sidebar = self.glass_nav
        content.addWidget(self.sidebar)

    def _use_suggestion(self, prompt):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._use_suggestion(prompt)

    def _open_link(self, href):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._open_link(href)

    def _tell_about_link(self, text):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._tell_about_link(text)

    def build_workspace(self, content):
        main = QWidget()
        layout = QVBoxLayout(main)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # HudToolbar, а не QFrame: панель сама обводит уголками каждый свой
        # блок — «тонкі кутові декоративні дужки» из ТЗ (раздел 4Б).
        toolbar = HudToolbar(self.config)
        toolbar.setObjectName("toolbar")
        # Поток, а не QHBoxLayout: в узком окне строка инструментов сжимала
        # кнопки до обрезки подписей («Custom OpenAI API» → «Custom Open»).
        # Лишние кнопки теперь переходят на вторую строку.
        tools = FlowLayout(toolbar, margin=0, spacing=8)
        tools.setContentsMargins(18, 10, 18, 10)

        # Provider and Model are now exposed as clickable QuickSwitchButtons
        # plus a hidden QComboBox for backward compatibility with the rest of
        # the app. The combobox stays the source of truth — the button just
        # drives a search-based popover that updates the combobox.
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(PROVIDERS)
        self.provider_combo.setCurrentText(self.config.get("provider", "OpenRouter"))
        self.provider_combo.currentTextChanged.connect(self.provider_changed)
        self.provider_combo.hide()

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(20)
        self.model_combo.hide()

        # Provider switcher — clickable, shows current value.
        self.provider = decorate(QPushButton(""), "pool", 16)
        self.provider.setObjectName("primary")
        self.provider.setMinimumWidth(230)
        self.provider.setCursor(Qt.PointingHandCursor)
        self.provider.setToolTip(tr("Быстрый выбор провайдера · Ctrl+Shift+P"))
        self.provider.clicked.connect(self.open_model_matrix)
        self.provider_combo.currentTextChanged.connect(lambda _t: self._refresh_provider_label())

        # Model switcher — clickable, shows current value.
        self.model = decorate(QPushButton(""), "prompt", 16)
        self.model.setMinimumWidth(220)
        self.model.setCursor(Qt.PointingHandCursor)
        self.model.setToolTip(tr("Быстрый выбор модели · Ctrl+Shift+M"))
        self.model.clicked.connect(self.open_model_matrix)
        self.model_combo.currentTextChanged.connect(lambda _t: self._refresh_model_label())

        refresh = decorate(QPushButton(""), "refresh")
        refresh.setToolTip(tr("Обновить список моделей"))
        refresh.setFixedWidth(42)
        refresh.clicked.connect(lambda: asyncio.create_task(self.refresh_models()))
        self.prompt_profile = QComboBox()
        self.prompt_profile.setMinimumWidth(165)
        self.refresh_prompt_profiles()
        self.prompt_profile.currentTextChanged.connect(lambda name: self.config.set("active_prompt", name))
        self.temp = QDoubleSpinBox()
        self.temp.setRange(0, 2)
        self.temp.setSingleStep(.1)
        self.temp.setValue(float(self.config.get("temperature", .7)))
        self.temp.setPrefix("T  ")
        self.temp.setFixedWidth(102)
        tools.addWidget(self.model)
        tools.addStretch()
        tools.addWidget(refresh)
        # Провайдер — у правого края, а не в общем ряду слева: это выбор
        # «кто отвечает», и глаз ищет его там, где нет действий.
        self.api_pool = decorate(QPushButton("API Pool"), "pool")
        self.api_pool.setCheckable(True)
        self.api_pool.setChecked(bool(self.config.get("api_pool_enabled", False)))
        self.api_pool.toggled.connect(self.api_pool_changed)
        pool_settings = decorate(QPushButton(""), "settings", 16)
        pool_settings.setToolTip(tr("Настройки пула ключей"))
        pool_settings.setFixedWidth(36)
        pool_settings.clicked.connect(self.open_api_pool)
        tools.addSpacing(8)
        tools.addWidget(self.prompt_profile)
        tools.addWidget(self.temp)
        # Master switch for the agent/console rows below. They are dense and
        # rarely both needed, so the cockpit starts clean and remembers the
        # user's choice in ``show_tool_panels``.
        self.panels_btn = decorate(QPushButton(tr("Инструменты")), "settings")
        self.panels_btn.setCheckable(True)
        self.panels_btn.setToolTip(tr("Показать/скрыть панели агента и консоли"))
        tools.addWidget(self.panels_btn)
        tools.addWidget(self.provider)
        # Подписи этих двух кнопок длиннее, чем считает sizeHint, и Qt
        # срезал последний пиксель. Добавляем запас по тексту вручную.
        for _btn in (self.provider, self.panels_btn):
            self.fit_button_text(_btn)
        self.toolbar = toolbar
        self.toolbar.setVisible(bool(self.config.get("show_top_toolbar", False)))
        layout.addWidget(toolbar)
        agentbar = QFrame()
        agentbar.setObjectName("agentbar")
        # Поток, а не QHBoxLayout: в ряду агента полтора десятка кнопок, и на
        # узком окне обычный ряд сжимал каждую до ~66px — подписи обрезались
        # («Агентский режим» в 44px). Поток переносит лишние на вторую строку.
        agent_tools = FlowLayout(agentbar, margin=0, spacing=8)
        agent_tools.setContentsMargins(18, 7, 18, 7)
        self.agent_mode = decorate(QPushButton(tr("Агентский режим")), "agent")
        self.agent_mode.setCheckable(True)
        self.agent_mode.setChecked(bool(self.config.get("agent_mode", False)))
        self.agent_mode.toggled.connect(self.toggle_agent_mode)
        self.agent_mode.setText(tr("Агент включён") if self.agent_mode.isChecked() else tr("Агентский режим"))
        agent_tools.addWidget(self.agent_mode)
        # Режим плана — отдельная ось: не «что позволено чату», а «что
        # позволено на этом шаге». Стоит рядом с агентским режимом, потому
        # что включается так же — на одну задачу.
        # Один переключатель на все режимы: билд, план, грилинг, мульти,
        # авто. Меню, а не флажок: состояний больше двух, и «план» больше не
        # единственный особый случай.
        self.mode_button = decorate(QPushButton(""), "prompt")
        self.mode_button.setObjectName("chip")
        self.mode_button.setFixedHeight(28)
        # Меню собирается при первом открытии, а не в конструкторе. Окно
        # создаётся сотни раз за прогон, и каждое таскало бы с собой popup-окно
        # меню, которого человек может ни разу не открыть.
        self.mode_menu = None
        self.mode_button.clicked.connect(self.open_mode_menu)
        self._retitle_mode()
        # В ряд «инструментов» кнопку не ставим: этот ряд спрятан за
        # переключателем панелей, а режим человеку нужен на виду — он стоит
        # рядом с композером, как модель и уровень мышления.
        # Уровень доступа ЭТОГО чата. Не путать с режимом подтверждений: тот
        # про «спрашивать ли разрешение», этот — про «доступен ли инструмент
        # вообще».
        self.access_box = self._make_access_box()
        agent_tools.addWidget(self.access_box)
        self._sync_access_box(self._access_level_for_chat())
        self.thinking = QComboBox()
        for key, label in THINKING_LEVELS.items():
            self.thinking.addItem(tr(label), key)
        self.thinking.setCurrentIndex(max(0, self.thinking.findData(normalize_thinking_level(self.config.get("thinking_level", "normal")))))
        self.thinking.currentIndexChanged.connect(lambda _index: self.config.set("thinking_level", self.thinking.currentData()))
        agent_tools.addWidget(self.thinking)
        agent_tools.addWidget(self.api_pool)
        agent_tools.addWidget(pool_settings)
        prompt_button = decorate(QPushButton(tr("Промпты")), "prompt")
        prompt_button.clicked.connect(self.open_prompt)
        agent_tools.addWidget(prompt_button)
        self.folder_button = decorate(QPushButton("Workspace"), "folder")
        self.folder_button.clicked.connect(self.choose_workspace)
        agent_tools.addWidget(self.folder_button)
        self.video_button = decorate(QPushButton(tr("Видео")), "visual")
        self.video_button.clicked.connect(self.choose_chat_video)
        agent_tools.addWidget(self.video_button)
        local_ai = decorate(QPushButton("Local AI"), "local")
        local_ai.clicked.connect(self.open_local_models)
        agent_tools.addWidget(local_ai)
        my_pc = decorate(QPushButton(tr("Мой ПК")), "remote")
        my_pc.setToolTip(tr("Виртуальный ПК: модели считаются на вашей машине, "
                            "а бот может читать файлы проекта с неё"))
        my_pc.clicked.connect(self.open_virtual_pc)
        agent_tools.addWidget(my_pc)
        skills = decorate(QPushButton("Skills"), "skills")
        skills.clicked.connect(self.open_skills)
        agent_tools.addWidget(skills)
        capabilities = decorate(QPushButton(tr("Возможности")), "sparkles")
        capabilities.setToolTip(tr("Центр возможностей: Blender, автоматизация, игры, код, программы"))
        capabilities.clicked.connect(self.open_capabilities)
        agent_tools.addWidget(capabilities)
        dots = decorate(QPushButton(tr("Точки")), "loop")
        dots.setToolTip(tr("Постоянные агенты: цель, расписание, заметки и отзывы — "
                           "работают, пока приложение открыто"))
        dots.clicked.connect(self.open_dots)
        agent_tools.addWidget(dots)
        memory_button = decorate(QPushButton(tr("Память")), "tasks")
        memory_button.setToolTip(tr("Долгая память: что RenikAI знает о тебе и твоих "
                                    "проектах. Факты можно посмотреть и почистить"))
        memory_button.clicked.connect(self.open_memory)
        agent_tools.addWidget(memory_button)
        # Кнопка появляется только тогда, когда есть незавершённая задача:
        # пустая кнопка в панели — это шум, а не возможность.
        self.resume_task_button = decorate(QPushButton(tr("Продолжить задачу")), "loop")
        self.resume_task_button.clicked.connect(self.resume_agent_task)
        self.resume_task_button.hide()
        agent_tools.addWidget(self.resume_task_button)
        # Задачу, оборвавшуюся в прошлый раз, показываем сразу после запуска:
        # человек должен видеть, что работа не потерялась, а не искать её.
        QTimer.singleShot(0, self, self._refresh_task_button)
        # The selected workspace/video used to be printed as two long labels
        # that got clipped on narrow windows. The text now lives in the
        # buttons' tooltips; the labels stay (hidden) so the rest of the app
        # and older tests can keep reading them.
        self.workspace_label = QLabel(self.workspace_text())
        self.workspace_label.setProperty("muted", True)
        self.workspace_label.hide()
        self.video_label = QLabel(self.video_text())
        self.video_label.setProperty("muted", True)
        self.video_label.hide()
        self._sync_path_tooltips()
        # Каждой кнопке ряда — минимум по её тексту: поток переносит лишние,
        # но не растягивает уже стоящие, поэтому без этого подписи снова
        # срезались бы.
        for _btn in agentbar.findChildren(QPushButton):
            if _btn.text().strip():
                self.fit_button_text(_btn)
        agent_tools.addStretch(1)
        layout.addWidget(agentbar)
        consolebar = QFrame()
        consolebar.setObjectName("consolebar")
        # Тот же поток, что и у ряда агента: «Управление», «Привязать AI к
        # консоли» и «Запустить сервер» в обычном ряду сжимались до 92px при
        # нужных 144/317/230. Поток переносит их на вторую строку.
        console_tools = FlowLayout(consolebar, margin=0, spacing=8)
        console_tools.setContentsMargins(18, 6, 18, 6)
        console_tools.addWidget(QLabel("CONSOLE  →"))
        self.console_selector = QComboBox()
        self.console_selector.setMinimumWidth(230)
        self.console_selector.currentIndexChanged.connect(self.console_selected)
        console_tools.addWidget(self.console_selector)
        manage_consoles = QPushButton(tr("Управление"))
        manage_consoles.clicked.connect(self.open_consoles)
        console_tools.addWidget(manage_consoles)
        self.console_bound = QPushButton(tr("Привязать AI к консоли"))
        self.console_bound.setCheckable(True)
        self.console_bound.setChecked(bool(self.config.get("console_bound_mode", False)))
        self.console_bound.setText(tr("AI привязан к консоли") if self.console_bound.isChecked() else tr("Привязать AI к консоли"))
        self.console_bound.toggled.connect(self.console_bound_changed)
        console_tools.addWidget(self.console_bound)
        self.console_status = QLabel(tr("Консоль не выбрана"))
        self.console_status.setProperty("muted", True)
        console_tools.addWidget(self.console_status)
        sep = QLabel("•")
        sep.setProperty("muted", True)
        sep.setStyleSheet("font-size:16px")
        console_tools.addWidget(sep)
        console_tools.addWidget(QLabel("OPENCODE  →"))
        self.gateway_status = QLabel(tr("сервер не запущен"))
        self.gateway_status.setProperty("muted", True)
        console_tools.addWidget(self.gateway_status)
        self.gateway_btn = QPushButton(tr("Запустить сервер"))
        self.gateway_btn.setToolTip(tr("Запустить/остановить локальный opencode serve для провайдера «OpenCode Gateway»"))
        self.gateway_btn.clicked.connect(self.toggle_gateway)
        console_tools.addWidget(self.gateway_btn)
        for _btn in consolebar.findChildren(QPushButton):
            if _btn.text().strip():
                self.fit_button_text(_btn)
        console_tools.addStretch(1)
        self.gateway_process = None
        self.gateway_poll_attempts = 0
        self.gateway_log = ""
        #: Сервер поднимают руками (кнопкой) или автоматически (перед ответом).
        #: От этого зависит, показывать ли модальное окно с логом.
        self.gateway_manual = False
        self.gateway_poll = QTimer(self)
        self.gateway_poll.setInterval(700)
        self.gateway_poll.timeout.connect(lambda: asyncio.create_task(self._poll_gateway()))
        layout.addWidget(consolebar)
        self.agentbar = agentbar
        self.consolebar = consolebar
        initial_panels = bool(self.config.get("show_tool_panels", False))
        agentbar.setVisible(initial_panels)
        consolebar.setVisible(initial_panels)
        self.panels_btn.toggled.connect(self._toggle_panels)
        self.panels_btn.setChecked(initial_panels)
        self.refresh_console_profiles()
        self.console_hub.stateChanged.connect(self.console_state_changed)
        self.chat = ChatView(self.config.get("message_width", 860), self.config)
        self.chat.suggestionChosen.connect(self._use_suggestion)
        self.chat.linkClicked.connect(self._open_link)
        self.chat.editRequested.connect(self._on_edit_user_message)
        self.chat.jarvisHubRequested.connect(self.open_jarvis_hub)
        self.chat.retryRequested.connect(self._retry_last_prompt)
        self.chat.codeCopied.connect(lambda _c: self.show_toast(tr("Код скопирован в буфер"), "ok"))
        self.chat.saveCodeRequested.connect(self._save_code_block)
        self.chat.speakRequested.connect(self._speak_bubble_text)
        self.chat.followupChosen.connect(self._use_suggestion)
        self.chat.branchRequested.connect(self._branch_from_bubble)
        self.chat.undoRequested.connect(self._undo_to_bubble)
        self.chat.pinChanged.connect(self._sync_chat_pins)
        self.chat.openInboxRequested.connect(lambda: self.open_workspace_page("inbox"))
        self.chat.openTasksRequested.connect(lambda: self.open_workspace_page("tasks"))
        self.chat.openSetupRequested.connect(self.open_setup_chat)
        chat_page = QWidget()
        chat_layout = QVBoxLayout(chat_page)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(0)

        # Верхняя карточка голосового режима в стиле Google Antigravity
        from .antigravity_voice_card import AntigravityVoiceCard
        self.voice_card = AntigravityVoiceCard(self.config, parent=chat_page)
        self.voice_card.hide()
        self.voice_card.end_requested.connect(self._stop_voice_recording)
        self.voice_card.hub_requested.connect(self.open_jarvis_hub)
        self.voice_card.mic_toggled.connect(
            lambda muted: self._toggle_voice_recording()
            if (muted and getattr(self, "_voice_recorder", None) and getattr(self._voice_recorder, "is_recording", False))
            else None
        )
        self.voice_card.audio_toggled.connect(lambda _m: self.toggle_mute_voice())
        voice_card_box = QHBoxLayout()
        voice_card_box.setContentsMargins(16, 6, 16, 4)
        voice_card_box.addStretch(1)
        voice_card_box.addWidget(self.voice_card)
        voice_card_box.addStretch(1)
        chat_layout.addLayout(voice_card_box)

        # Верхня панель контексту активного чату та папки проекту (Zcode Chat Header)
        from .chat_header_bar import ChatHeaderBar
        self.chat_header_bar = ChatHeaderBar(self.config, parent=chat_page)
        self.chat_header_bar.workspaceClicked.connect(self.choose_workspace)
        self.chat_header_bar.renameRequested.connect(
            lambda: asyncio.create_task(self.rename_chat(self.cid, getattr(self, "chat_title", "")))
        )
        self.chat_header_bar.searchClicked.connect(self.toggle_chat_find)
        self.chat_header_bar.pinsClicked.connect(self._open_pins_menu)
        self.chat_header_bar.zenToggled.connect(self.toggle_zen_mode)
        self.chat_header_bar.exportClicked.connect(
            lambda: asyncio.create_task(self.export_html(self.cid, getattr(self, "chat_title", "")))
        )
        self.chat_header_bar.cloudClicked.connect(self._open_cloud_menu)
        chat_layout.addWidget(self.chat_header_bar)

        self.chat_find_bar = ChatFindBar(self.chat, parent=chat_page)
        self.chat_find_bar.closed.connect(lambda: self.input.setFocus() if getattr(self, "input", None) else None)
        find_wrap = QHBoxLayout()
        find_wrap.setContentsMargins(28, 4, 28, 2)
        find_wrap.addWidget(self.chat_find_bar)
        chat_layout.addLayout(find_wrap)
        QShortcut(QKeySequence("Ctrl+F"), self, self.toggle_chat_find)

        chat_layout.addWidget(self.chat, 1)
        # Объёмное ядро — фоном под чатом, а не рядом с ним: панели выше
        # полупрозрачные, поэтому ядро видно сквозь них и текст не страдает.
        self.core_field = CoreField(self.config, chat_page)
        # Рамка — сам чат, а не вся страница: композер полупрозрачный, и во всю
        # высоту страницы гексагон просвечивал сквозь поле ввода.
        self.core_field.mount(chat_page, frame=self.chat)
        self.chat.hasMessagesChanged.connect(self.core_field.set_ambient_dim)
        bottom = QWidget()
        bottom_outer = QHBoxLayout(bottom)
        bottom_outer.setContentsMargins(20, 4, 20, 12)
        bottom_outer.setSpacing(0)
        # Парящая центрированная колонка ввода в стиле Google Antigravity
        bottom_column = QWidget()
        bottom_column.setMaximumWidth(940)
        bottom_lay = QVBoxLayout(bottom_column)
        bottom_lay.setContentsMargins(0, 0, 0, 0)
        bottom_lay.setSpacing(5)
        bottom_outer.addStretch(1)
        bottom_outer.addWidget(bottom_column, 12)
        bottom_outer.addStretch(1)
        self.pending_bar = QFrame()
        pending_layout = QHBoxLayout(self.pending_bar)
        pending_layout.setContentsMargins(8, 0, 8, 0)
        self.pending_previews = QWidget()
        self.pending_previews_layout = QHBoxLayout(self.pending_previews)
        self.pending_previews_layout.setContentsMargins(0, 0, 0, 0)
        self.pending_previews_layout.setSpacing(6)
        pending_layout.addWidget(self.pending_previews)
        self.pending_label = QLabel()
        self.pending_label.setProperty("muted", True)
        pending_layout.addWidget(self.pending_label, 1)
        clear_files = QPushButton(tr("Убрать вложения"))
        clear_files.clicked.connect(self.clear_attachments)
        pending_layout.addWidget(clear_files)
        self.pending_bar.hide()
        bottom_lay.addWidget(self.pending_bar)

        # Верхняя панель статуса выполнения и окна контекста (Zcode floating status pills)
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 4)
        status_row.setSpacing(6)
        status_row.addStretch(1)

        _pill_css_status = (
            "QPushButton#chip { background: rgba(255, 255, 255, 0.045); "
            "border: 1px solid rgba(255, 255, 255, 0.11); border-radius: 13px; "
            "min-height: 26px; color: #cbd5e1; padding: 0 13px 0 26px; }"
            "QPushButton#chip:hover { background: rgba(255, 255, 255, 0.09); "
            "border-color: rgba(255, 255, 255, 0.20); color: #f8fafc; }"
        )
        _pill_css_ctx = (
            "QPushButton#chip { background: rgba(255, 255, 255, 0.045); "
            "border: 1px solid rgba(255, 255, 255, 0.11); border-radius: 13px; "
            "min-height: 26px; color: #cbd5e1; padding: 0 13px; }"
            "QPushButton#chip:hover { background: rgba(255, 255, 255, 0.09); "
            "border-color: rgba(255, 255, 255, 0.20); color: #f8fafc; }"
        )

        self.task_status_pill = StatusPill(tr("Готов к работе"))
        self.task_status_pill.setObjectName("chip")
        self.task_status_pill.setCursor(Qt.PointingHandCursor)
        self.task_status_pill.setFixedHeight(28)
        self.task_status_pill.setStyleSheet(_pill_css_status)
        self.task_status_pill.setToolTip(tr("Статус готовности агента RenikAI (кликните для панели управления)"))
        _f = self.task_status_pill.font(); _f.setPointSize(9); self.task_status_pill.setFont(_f)
        self.task_status_pill.clicked.connect(self.open_agent_status_popover)
        self.fit_button_text(self.task_status_pill, pad=38)
        status_row.addWidget(self.task_status_pill)

        self.tasks_progress_pill = QPushButton("● In progress 1/1")
        self.tasks_progress_pill.setObjectName("chip")
        self.tasks_progress_pill.setCursor(Qt.PointingHandCursor)
        self.tasks_progress_pill.setFixedHeight(28)
        self.tasks_progress_pill.setStyleSheet(_pill_css_ctx)
        _f = self.tasks_progress_pill.font(); _f.setPointSize(9); self.tasks_progress_pill.setFont(_f)
        self.tasks_progress_pill.hide()
        status_row.addWidget(self.tasks_progress_pill)

        self.active_workers_pill = QPushButton("Active 1")
        self.active_workers_pill.setObjectName("chip")
        self.active_workers_pill.setCursor(Qt.PointingHandCursor)
        self.active_workers_pill.setFixedHeight(28)
        self.active_workers_pill.setStyleSheet(_pill_css_ctx)
        _f = self.active_workers_pill.font(); _f.setPointSize(9); self.active_workers_pill.setFont(_f)
        self.active_workers_pill.hide()
        status_row.addWidget(self.active_workers_pill)

        self.context_status_pill = QPushButton(tr("Окно контекста"))
        self.context_status_pill.setObjectName("chip")
        self.context_status_pill.setCursor(Qt.PointingHandCursor)
        self.context_status_pill.setFixedHeight(28)
        self.context_status_pill.setStyleSheet(_pill_css_ctx)
        self.context_status_pill.setToolTip(tr("Использование контекстного окна (кликните для деталей)"))
        _f = self.context_status_pill.font(); _f.setPointSize(9); self.context_status_pill.setFont(_f)
        self.context_status_pill.clicked.connect(self.open_context_popover)
        self.fit_button_text(self.context_status_pill, pad=30)
        status_row.addWidget(self.context_status_pill)

        try:
            accent_hex = self._accent_hex()
            GlowHoverOverlay(self.task_status_pill, accent_hex, radius=14, intensity=0.45)
            GlowHoverOverlay(self.context_status_pill, accent_hex, radius=14, intensity=0.45)
        except Exception:
            pass

        bottom_lay.addLayout(status_row)
        self.update_context_usage(messages_tokens=0)

        # Баннер очереди сообщений (Zcode Queued Messages)
        self.queued_messages = []
        from .queue_banner import QueueBanner
        self.queue_banner = QueueBanner(parent=bottom_column, config=self.config)
        self.queue_banner.send_now_requested.connect(self._on_queue_send_now)
        self.queue_banner.edit_requested.connect(self._on_queue_edit)
        self.queue_banner.delete_requested.connect(self._on_queue_delete)
        bottom_lay.addWidget(self.queue_banner)

        composer = QFrame()
        composer.setObjectName("composer")
        self.composer = composer
        compose = QVBoxLayout(composer)
        compose.setContentsMargins(14, 5, 12, 10)
        compose.setSpacing(5)

        # 0. Ручка изменения размера поля ввода (drag to resize height)
        self.composer_resize_handle = ComposerResizeHandle(None, self.config, composer)
        compose.addWidget(self.composer_resize_handle)

        # 1. Верхнее поле ввода — свободный многострочный ввод на всю ширину карточки
        self.input = PromptEdit(self.config)
        self.input.set_drop_target(composer)
        self.composer_resize_handle.target = self.input
        self.input.setObjectName("promptInput")
        self.input.setPlaceholderText(COMPOSER_PLACEHOLDER)
        saved_input_h = int(self.config.get("composer_input_height", 64) or 64)
        saved_input_h = max(44, min(480, saved_input_h))
        self.input.set_base_height(saved_input_h)
        self.input.submit.connect(self.send_message)
        self.input.imagePasted.connect(self.add_clipboard_image)
        self.input.filesPasted.connect(self.add_pending_files)
        compose.addWidget(self.input, 1)

        from .composer_completer import ComposerCompleterPopup
        self.composer_completer = ComposerCompleterPopup(self)
        self.composer_completer.itemActivated.connect(self._on_completer_activated)
        self.input.set_completer(
            self.composer_completer,
            lambda: str(self.config.get("workspace", "") or ""),
        )

        self.dictation_strip = DictationStrip(self._accent_hex(), parent=composer)
        self.dictation_strip.finishRequested.connect(self._stop_voice_recording)
        self.dictation_strip.cancelRequested.connect(self._cancel_voice_recording)
        compose.addWidget(self.dictation_strip)

        # 2. Нижняя панель действий в минималистичном стиле Google Antigravity
        controls_row = QHBoxLayout()
        controls_row.setContentsMargins(0, 2, 0, 0)
        controls_row.setSpacing(6)

        left_controls_box = QWidget(composer)
        left_controls_box.setStyleSheet("background: transparent; border: 0;")
        left_flow = FlowLayout(left_controls_box, margin=0, spacing=5)
        left_flow.setContentsMargins(0, 0, 0, 0)

        _ghost_circle_css = (
            "QPushButton#composerIconBtn, QPushButton { background:rgba(255,255,255,0.045); border:0; "
            "border-radius:14px; min-width:30px; min-height:30px; max-width:30px; max-height:30px; "
            "padding:0px; margin:0px; text-align:center; color:#9fb0c7; }"
            "QPushButton#composerIconBtn:hover, QPushButton:hover { background:rgba(255,255,255,0.11); border:0; color:#f8fafc; }"
        )
        _ghost_pill_css = (
            "QPushButton#chip, QPushButton { background:rgba(255,255,255,0.04); "
            "border:1px solid rgba(255,255,255,0.09); border-radius:11px; "
            "min-height:26px; padding:0 10px; color:#cbd5e1; font-size:11px; font-weight:500; text-align:center; }"
            "QPushButton#chip:hover, QPushButton:hover { background:rgba(255,255,255,0.09); "
            "border-color:rgba(255,255,255,0.18); color:#f8fafc; }"
        )

        attach = decorate(QPushButton(""), "new", 14)
        attach.setObjectName("composerIconBtn")
        attach.setToolTip(tr("Прикрепить изображения, код, текст, PDF, DOCX или XLSX"))
        attach.setFixedSize(30, 30)
        attach.setCursor(Qt.PointingHandCursor)
        attach.setStyleSheet(_ghost_circle_css)
        attach.clicked.connect(self.choose_attachments)
        left_flow.addWidget(attach)

        # Скриншот прямо из RenikAI: область, весь экран или своё окно.
        self.shot_btn = decorate(QPushButton(""), "camera", 14)
        self.shot_btn.setObjectName("composerIconBtn")
        self.shot_btn.setToolTip(tr("Скриншот: область, весь экран или окно RenikAI"))
        self.shot_btn.setFixedSize(30, 30)
        self.shot_btn.setCursor(Qt.PointingHandCursor)
        self.shot_btn.setStyleSheet(_ghost_circle_css)
        self.shot_btn.clicked.connect(self.open_screenshot_menu)
        left_flow.addWidget(self.shot_btn)

        self.slash_btn = decorate(QPushButton(""), "bolt", 14)
        self.slash_btn.setObjectName("composerIconBtn")
        self.slash_btn.setToolTip(tr("Быстрые команды и шаблоны (/)"))
        self.slash_btn.setFixedSize(30, 30)
        self.slash_btn.setCursor(Qt.PointingHandCursor)
        self.slash_btn.setStyleSheet(_ghost_circle_css)
        self.slash_btn.clicked.connect(self._trigger_slash_menu)
        left_flow.addWidget(self.slash_btn)

        self.enhance_btn = decorate(QPushButton(tr("Улучшить")), "sparkles", 13)
        self.enhance_btn.setObjectName("chip")
        self.enhance_btn.setToolTip(tr("Апгрейд промпта через ИИ (Shift+клик — вернуть черновик)"))
        self.enhance_btn.setFixedHeight(28)
        self.enhance_btn.setCursor(Qt.PointingHandCursor)
        self.enhance_btn.setStyleSheet(_ghost_pill_css)
        _ef = self.enhance_btn.font(); _ef.setPointSize(9); self.enhance_btn.setFont(_ef)
        self.fit_button_text(self.enhance_btn, pad=22)
        self.enhance_btn.clicked.connect(self._enhance_prompt)
        left_flow.addWidget(self.enhance_btn)

        self.constructor_btn = decorate(QPushButton(tr("Конструктор")), "wrench", 13)
        self.constructor_btn.setObjectName("chip")
        self.constructor_btn.setToolTip(tr("Конструктор ИИ: память, экономия токенов, автопереключение и промпты"))
        self.constructor_btn.setFixedHeight(28)
        self.constructor_btn.setCursor(Qt.PointingHandCursor)
        self.constructor_btn.setStyleSheet(_ghost_pill_css)
        _cf = self.constructor_btn.font(); _cf.setPointSize(9); self.constructor_btn.setFont(_cf)
        self.fit_button_text(self.constructor_btn, pad=22)
        self.constructor_btn.clicked.connect(lambda: self.open_workspace_page("ai_constructor"))
        left_flow.addWidget(self.constructor_btn)

        self._extended_widgets = [self.shot_btn, self.slash_btn, self.enhance_btn, self.constructor_btn]
        self._extended_anims = []
        self.set_extended_mode(bool(self.config.get("extended_mode", False)), animate=False)

        # Voice button — click to record, click again to transcribe.
        self.voice_btn = VoiceButton()
        self.voice_btn.setObjectName("composerIconBtn")
        self.voice_btn.setFixedSize(30, 30)
        self.voice_btn.setStyleSheet(_ghost_circle_css)
        self.voice_btn.toggleRequested.connect(self._toggle_voice_recording)
        # Мост из worker-потока Whisper в GUI: QTimer.singleShot из чужого
        # потока ненадёжен, а queued-сигнал — потокобезопасен.
        self._voice_bridge = VoiceBridge()
        self._voice_bridge.partial.connect(self._on_voice_partial)
        self._voice_bridge.finished.connect(self._on_voice_finished)
        self._voice_bridge.error.connect(self._on_voice_error)
        # Очередь отправки: сообщение, набранное во время ответа
        # модели, уходит сразу после того, как генерация завершилась.
        self._queued_message = None
        self._queue_attempts = 0
        self._queue_timer = QTimer(self)
        self._queue_timer.setInterval(100)
        self._queue_timer.timeout.connect(self._flush_queued_message)

        div_line = QFrame(composer)
        div_line.setFixedSize(1, 16)
        div_line.setStyleSheet("background: rgba(255, 255, 255, 0.10); border: 0;")
        left_flow.addWidget(div_line)

        # Режим и модель слева — как в Google Antigravity (^ Planning   v Model)
        self.mode_button.setFixedHeight(28)
        self.mode_button.setStyleSheet(_ghost_pill_css)
        _mode_font = self.mode_button.font()
        _mode_font.setPointSize(9)
        self.mode_button.setFont(_mode_font)
        self._retitle_mode()
        left_flow.addWidget(self.mode_button)

        # Модель
        self.model_chip = QPushButton("")
        self.model_chip.setObjectName("chip")
        self.model_chip.setToolTip(tr("Модель · открывает выбор"))
        self.model_chip.clicked.connect(self.open_model_matrix)
        self.model_chip.setFixedHeight(28)
        self.model_chip.setStyleSheet(_ghost_pill_css)
        _f = self.model_chip.font(); _f.setPointSize(9); self.model_chip.setFont(_f)
        self.model_combo.currentTextChanged.connect(lambda _t: self._refresh_chips())
        left_flow.addWidget(self.model_chip)

        # Уровень мышления / Effort
        self.thinking_chip = QPushButton("")
        self.thinking_chip.setObjectName("chip")
        self.thinking_chip.setToolTip(tr("Уровень мышления · клик переключает"))
        self.thinking_chip.clicked.connect(self.open_effort_popover)
        self.thinking_chip.setFixedHeight(28)
        self.thinking_chip.setStyleSheet(_ghost_pill_css)
        _f = self.thinking_chip.font(); _f.setPointSize(9); self.thinking_chip.setFont(_f)
        self.thinking.currentIndexChanged.connect(lambda _i: self._refresh_chips())
        left_flow.addWidget(self.thinking_chip)

        controls_row.addWidget(left_controls_box, 1)

        right_dock = QHBoxLayout()
        right_dock.setContentsMargins(0, 0, 0, 0)
        right_dock.setSpacing(6)

        self.voice_status = QLabel("")
        self.voice_status.setProperty("muted", True)
        self.voice_status.setStyleSheet("font-size:11px;margin:0 4px")
        self.voice_status.hide()
        right_dock.addWidget(self.voice_status)

        right_dock.addWidget(self.voice_btn)

        # Кнопка отправки — круглая сфера в стиле Google Antigravity
        self.send = OrbSendButton("", parent=self)
        self.send.setObjectName("sendButton")
        self.send.setFixedSize(32, 32)
        self.send.setToolTip(tr("Отправить") + " (Enter)")
        self.send.clicked.connect(self.send_message)
        right_dock.addWidget(self.send)

        controls_row.addLayout(right_dock)

        compose.addLayout(controls_row)
        try:
            accent_hex = self._accent_hex()
            GlowHoverOverlay(composer, accent_hex, radius=16, intensity=0.14)
            GlowHoverOverlay(attach, accent_hex, radius=15, intensity=0.50)
            GlowHoverOverlay(self.shot_btn, accent_hex, radius=15, intensity=0.50)
            GlowHoverOverlay(self.slash_btn, accent_hex, radius=15, intensity=0.50)
            GlowHoverOverlay(self.enhance_btn, accent_hex, radius=11, intensity=0.50)
            GlowHoverOverlay(self.constructor_btn, accent_hex, radius=11, intensity=0.50)
            GlowHoverOverlay(self.voice_btn, accent_hex, radius=15, intensity=0.50)
        except Exception:
            pass
        self._refresh_chips()
        bottom_lay.addWidget(composer)
        # Тихая орбитальная рамка композера; угловые скобки скрыты в пользу чистого Antigravity-вида.
        self.composer_aura = AuraBorderOverlay(composer, accent=self._accent_hex(), radius=16, config=self.config)
        self.input.textChanged.connect(lambda: self.composer_aura.trigger_pulse(0.55))
        self.composer_corners = HudCorners(self.config, composer, length=9,
                                           thickness=1, margin=2,
                                           follow_parent=True)
        self.composer_corners.hide()
        self.obsidian_toast = ObsidianToast(self)
        info_row = QHBoxLayout()
        info_row.setContentsMargins(6, 0, 6, 0)
        hint = QLabel(tr("Enter — отправить · Ctrl+Enter — новая строка · / команды · @ файлы"))
        hint.setProperty("muted", True)
        hint.setStyleSheet("font-size:10px;color:#7b8aa0;")
        self.prompt_stats_lbl = QLabel("")
        self.prompt_stats_lbl.setStyleSheet(
            "color:#8797ad;background:transparent;border:0;font-size:10px;font-family:'Cascadia Mono',Consolas,monospace;"
        )
        self.prompt_stats_lbl.hide()
        self.input.textChanged.connect(self._update_prompt_stats)
        self.metrics_label = QLabel("[FPS --]  [IN 0]  [OUT 0]")
        self.metrics_label.setObjectName("metrics")
        self.metrics_label.setAlignment(Qt.AlignRight)
        self.metrics_label.setToolTip(tr("FPS интерфейса и счётчики токенов сессии"))
        # Debug HUD: kept updated, but only shown when explicitly enabled.
        self.metrics_label.setVisible(bool(self.config.get("show_metrics", False)))
        info_row.addWidget(hint, 1)
        info_row.addWidget(self.prompt_stats_lbl)
        info_row.addWidget(self.metrics_label)
        bottom_lay.addLayout(info_row)
        # Cinematic ticker — a thin scrolling strip below the info row.
        # It draws itself on top of the workspace; mouse events pass through.
        self.status_ticker = StatusTicker(self.config, bottom)
        self.status_ticker.setGeometry(0, bottom.height() - 22, bottom.width(), 22)
        bottom_lay.addWidget(self.status_ticker)
        chat_layout.addWidget(bottom)
        self.chat_page = chat_page
        tabs_row = QFrame()
        tabs_row.setObjectName("workspaceTabBar")
        self.workspace_tabbar_row = tabs_row
        tabs_layout = QHBoxLayout(tabs_row)
        tabs_layout.setContentsMargins(10, 0, 8, 0)
        tabs_layout.setSpacing(4)
        self.workspace_tabs = QTabBar()
        self.workspace_tabs.setObjectName("workspaceTabs")
        self.workspace_tabs.setTabsClosable(True)
        self.workspace_tabs.setMovable(True)
        self.workspace_tabs.setExpanding(False)
        self.workspace_tabs.setUsesScrollButtons(True)
        self.workspace_tabs.currentChanged.connect(self.workspace_tab_changed)
        self.workspace_tabs.tabMoved.connect(self.workspace_tab_moved)
        self.workspace_tabs.tabCloseRequested.connect(self.close_workspace_tab)
        tabs_layout.addWidget(self.workspace_tabs, 1)
        new_tab = decorate(QPushButton(""), "new", 15)
        new_tab.setObjectName("newTabButton")
        new_tab.setToolTip(tr("Новый чат"))
        new_tab.setFixedSize(30, 30)
        new_tab.clicked.connect(lambda: asyncio.create_task(self.new_chat()))
        tabs_layout.addWidget(new_tab)
        layout.insertWidget(0, tabs_row)
        tabs_row.hide()
        self.workspace_stack = QStackedWidget()
        self.workspace_stack.addWidget(chat_page)
        layout.addWidget(self.workspace_stack, 1)
        content.addWidget(main)
        self.workspace = main

        # Letterbox glow — sits on top of the chat view and the workspace.
        # Activated while a generation is in progress; idle otherwise.
        self.letterbox = LetterboxGlow(self.config, main)
        self.letterbox.setGeometry(main.rect())
        self.letterbox.lower()

        # Keep the glow aligned when the user resizes the window or the
        # workspace changes its layout.
        original_resize = self.resizeEvent
        def _resize_with_letterbox(event):
            original_resize(event)
            if self.letterbox is not None:
                self.letterbox.setGeometry(main.rect())
                self.letterbox.lower()
        self.resizeEvent = _resize_with_letterbox  # type: ignore[assignment]

        # Keyboard shortcuts go through the keybinding controller so the user
        # can rebind them in Settings → Keybindings. We seed the dispatcher
        # with the methods that exist on MainWindow; missing actions are
        # silently skipped, so adding a new entry to ``ACTIONS`` is safe.
        self._shortcut_dispatcher = {
            "open_settings":          self.open_settings,
            "open_keybindings":       self.open_keybindings,
            "open_remote_control":    self.open_remote_control,
            "open_skills":            self.open_skills,
            "open_capabilities":      self.open_capabilities,
            "open_dots":              self.open_dots,
            "open_memory":            self.open_memory,
            "open_local_models":      self.open_local_models,
            "open_virtual_pc":        self.open_virtual_pc,
            "open_consoles":          self.open_consoles,
            "open_extensions":        self.open_extensions,
            "quick_switch_provider":  self.open_provider_switcher,
            "quick_switch_model":     self.open_model_switcher,
            "cycle_provider_next":    lambda: self.cycle_provider(1),
            "cycle_provider_prev":    lambda: self.cycle_provider(-1),
            "cycle_model_next":       lambda: self.cycle_model(1),
            "cycle_model_prev":       lambda: self.cycle_model(-1),
            "new_chat":               lambda: asyncio.create_task(self.new_chat()),
            "send_message":           self.send_message,
            "focus_prompt":           lambda: self.input.setFocus(),
            "toggle_agent_mode":      lambda: self.agent_mode.toggle(),
            "cancel_generation":      self.cancel_generation,
            "toggle_voice_mode":      self.toggle_voice_mode,
            "open_chats_search":      self._focus_chat_search,
            "capture_region":         self.capture_region,
            "capture_screen":         self.capture_screen,
            "capture_app_window":     self.capture_app_window,
            "toggle_game_mode":       self.toggle_game_mode,
            "toggle_screen_demo":     self.toggle_screen_demo,
            "toggle_thinking_view":   self.toggle_thinking_view,
            "toggle_stealth":         self.toggle_stealth,
            "toggle_mute_voice":      self.toggle_mute_voice,
            "open_command_palette":   self.open_command_palette,
            "open_effort_popover":    self.open_effort_popover,
            "open_jarvis_hub":        self.open_jarvis_hub,
            "open_connect_studio":    self.open_connect_studio,
            "open_setup_chat":        self.open_setup_chat,
            "ram_optimize":           self.ram_optimize,
            "toggle_zen_mode":        self.toggle_zen_mode,
        }
        self.keybinding_controller = KeybindingController(self, self.config, self._shortcut_dispatcher, self)
        self.keybinding_controller.refresh()
        self._shortcut_cmd_palette = None
        self._shortcut_effort = QShortcut(QKeySequence("Ctrl+T"), self)
        self._shortcut_effort.activated.connect(self.open_effort_popover)
        self._shortcut_zen = QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self.toggle_zen_mode)
        try:
            from .system_tray import RenikSystemTray
            self._system_tray = RenikSystemTray(self, self.config)
            self._system_tray.show()
        except Exception:
            self._system_tray = None
        # OS-level hotkey: обычные QShortcut не срабатывают, когда фокус у
        # игры (Minecraft), а голосовой режим обязан работать и оттуда.
        from core.hotkey import GlobalHotkey
        self._global_hotkey = GlobalHotkey(self)
        self._global_hotkey.triggered.connect(self.toggle_voice_mode)
        self._sync_global_hotkey()

        # Extension manager. The user extensions folder lives next to the
        # config and is created lazily.
        from platformdirs import user_config_dir
        ext_root = Path(user_config_dir("RenikAI")) / "extensions"
        self.extension_manager = ExtensionManager(ext_root)
        self.extension_manager.apply_disabled(self.config.get("extensions_disabled", []))
        # Apply any declarative settings contributed by enabled extensions.
        self._apply_extension_settings()
        # Свои MCP-серверы: включённые профили поднимаются сразу, если
        # это разрешено в «Настройки → MCP-серверы».
        self.mcp_manager = None
        if self.config.get("mcp_autostart", False):
            try:
                self.mcp_servers_manager().start_enabled()
            except Exception:
                pass
        # Сторож MCP живёт в главном окне, а не в диалоге настроек: сервер
        # поднимается вместе с приложением и должен работать всё время, пока
        # оно открыто, — а настройки обычно закрыты. Свой таймер у страницы
        # настроек тоже есть, но он сторожит только пока она открыта.
        self._mcp_watchdog = QTimer(self)
        self._mcp_watchdog.setInterval(5000)
        self._mcp_watchdog.timeout.connect(self._supervise_mcp)
        self._mcp_watchdog.start()
        QTimer.singleShot(900, self, self._startup_discovery_check)

        # Расписания: свой тик раз в полминуты. Секундная точность здесь не
        # нужна — графики задаются минутами и часами, — а частый тик зря
        # будил бы окно и мешал простою, который мы же и измеряем.
        self.schedule_timer = QTimer(self)
        self.schedule_timer.setInterval(30000)
        self.schedule_timer.timeout.connect(self.schedule_tick)
        self.schedule_timer.start()

        # Супервизор: надзор за процессами, которые запустило само приложение.
        # Политика запуска по умолчанию его запрещает, и тогда сервис инертен:
        # ни одного каталога, ни одного процесса. Тик заводим только если
        # надзор действительно поднялся — будить окно ради ничего незачем.
        self.supervisor_service = self._build_supervisor_service()
        self.supervisor_timer = None
        if self.supervisor_service is not None and self.supervisor_service.running:
            self.supervisor_timer = QTimer(self)
            self.supervisor_timer.setInterval(SUPERVISOR_TICK_MS)
            self.supervisor_timer.timeout.connect(self.supervisor_tick)
            self.supervisor_timer.start()

        # Plugin runtime — plugin-first architecture. Built-in plugins ship
        # with the app, external ones live next to them and in the user data
        # folder. Discovery is synchronous (cheap); activation happens in
        # start() so a misbehaving plugin cannot block window construction.
        from platformdirs import user_data_dir
        app_root = Path(__file__).resolve().parents[1]
        self.plugin_runtime = PluginRuntime(
            self.config,
            dirs=[
                app_root / "plugins" / "builtin",
                app_root / "plugins" / "external",
                Path(user_data_dir("RenikAI")) / "plugins",
            ],
            renik_version=__version__,
        )
        self.plugin_runtime.discover()
        self.plugin_runtime.add_ui_consumer(self._apply_plugin_ui_actions)
        self.plugin_runtime.add_page_consumer(self._apply_plugin_ui_pages)

    def _apply_plugin_ui_actions(self, actions):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._apply_plugin_ui_actions(actions)

    def _apply_plugin_ui_pages(self, pages):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._apply_plugin_ui_pages(pages)

    def _run_plugin_action(self, cap_name: str):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._run_plugin_action(cap_name)

    def _apply_plugin_ui_action_names(self, names):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._apply_plugin_ui_action_names(names)

    def _apply_extension_settings(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._apply_extension_settings()

    def mcp_servers_manager(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.mcp_servers_manager()

    def _supervise_mcp(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._supervise_mcp()

    def _mcp_notice(self, text):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._mcp_notice(text)

    def cancel_generation(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.cancel_generation()

    def _sync_global_hotkey(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._sync_global_hotkey()

    def _memory_tick(self, chat_id):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._memory_tick(chat_id)

    async def _summarize_memory(self, chat_id):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._summarize_memory(chat_id)

    async def _console_players(self, console_id: str) -> str:
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._console_players(console_id)

    # ------------------------------------------------- голосовые напоминания
    def schedule_reminder(self, seconds: float, text: str):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl.schedule_reminder(seconds, text)

    def _fire_reminder(self, text: str, late: float = 0.0):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._fire_reminder(text, late)

    # ------------------------------------------------------------- расписания
    def schedule_tick(self):
        """Запустить то, чему пора.

        Записи «только в простое» ждут, пока за компьютером никого нет: иначе
        отложенная работа заняла бы время ровно тогда, когда человек работает,
        — то есть наоборот задуманному.
        """
        try:
            waiting = self.schedules.due()
        except Exception as exc:
            self._log_schedule("не удалось прочитать расписания: %s" % exc)
            return []
        fired = []
        for rule in waiting:
            if rule.get("idle_only"):
                threshold = self.config.get("idle_threshold", idle.DEFAULT_THRESHOLD)
                if not idle.is_idle(threshold):
                    continue
            if self._fire_schedule(rule):
                fired.append(rule)
        return fired

    # ------------------------------------------------------- супервизор
    def _build_supervisor_service(self):
        """Собрать надзор за процессами, ничего не ломая при битой политике.

        Возвращает ``None``, только если недоступен сам слой путей: битый
        ``runtime.json`` — не повод не открыть окно. Тогда надзор выключен, а
        страница назовёт причину словами.
        """
        try:
            from core.runtime_paths import RuntimePaths
            from core.supervisor_service import SupervisorService

            service = SupervisorService(RuntimePaths.from_platformdirs())
        except Exception:
            return None
        try:
            service.start()
        except Exception:
            pass
        return service

    def supervisor_tick(self):
        """Один оборот надзора: команда из файла, опрос детей, запись статуса.

        Ошибку глотаем нарочно: падение в тике остановило бы надзор ровно
        тогда, когда он нужен. Причина при этом остаётся в сервисе и видна на
        странице.
        """
        service = getattr(self, "supervisor_service", None)
        if service is None:
            return []
        try:
            return service.tick()
        except Exception:
            return []

    def _fire_schedule(self, rule):
        """Исполнить одно расписание. Возвращает «отмечено ли запущенным»."""
        action = rule.get("action")
        text = str(rule.get("text") or "")
        name = rule.get("name") or rule.get("id")
        try:
            if action == "prompt":
                # Спрашивать агента, когда он уже занят, нельзя: два разговора
                # в одном поле ввода смешались бы. Запуск не отмечаем — вернёмся
                # к этой записи на следующем тике.
                if getattr(self, "generation", False):
                    return False
                self.input.setPlainText(text)
                self.send_message()
            elif action == "command":
                # Команда запускается задачей, а задача требует работающего
                # цикла. Приложение живёт на `qasync.QEventLoop`, поэтому тик
                # всегда внутри цикла, — но если цикла нет, сказать об этом
                # надо прямо: иначе команда просто не выполнится, и «расписание
                # сломалось» будет искать причину не здесь.
                try:
                    asyncio.get_running_loop()
                except RuntimeError:
                    self._log_schedule(
                        "«%s» не выполнено: нет запущенного цикла событий" % name)
                    return False
                asyncio.create_task(self._run_schedule_command(rule))
            else:
                self._fire_reminder(text)
        except Exception as exc:
            self._log_schedule("«%s» не сработало: %s" % (name, exc))
            return False
        self.schedules.mark_run(rule["id"])
        self._log_schedule("сработало — %s" % schedule.describe(rule))
        return True

    async def _run_schedule_command(self, rule):
        """Выполнить команду расписания и записать итог в журнал."""
        name = rule.get("name") or rule.get("id")
        command = str(rule.get("text") or "")
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                cwd=str(self.config.get("workspace", "") or "") or None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT)
            out, _ = await asyncio.wait_for(process.communicate(), timeout=300)
        except Exception as exc:
            self._log_schedule("команда «%s» не выполнилась: %s" % (name, exc))
            return None
        text = (out or b"").decode("utf-8", "replace").strip()
        self._log_schedule("команда «%s» завершилась (код %s): %s"
                           % (name, process.returncode, text[:400] or "без вывода"))
        return process.returncode

    def _log_schedule(self, text):
        try:
            from core.tts import debug_log
            debug_log("расписание: " + str(text))
        except Exception:
            pass

    def apply_screen_vision(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.apply_screen_vision()

    async def _screen_ticker_loop(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._screen_ticker_loop()

    def _thought_note(self, text):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._thought_note(text)

    def _hint(self, message):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._hint(message)

    def _run_plugin_tool(self, tool_name, args=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._run_plugin_tool(tool_name, args)

    def format_tool_call(self, name, args=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.format_tool_call(name, args)

    def format_tool_result(self, name, result, elapsed=None, round_number=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.format_tool_result(name, result, elapsed, round_number)

    def toggle_game_mode(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.toggle_game_mode()

    def toggle_screen_demo(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.toggle_screen_demo()

    def toggle_thinking_view(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.toggle_thinking_view()

    def toggle_stealth(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.toggle_stealth()

    def toggle_mute_voice(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl.toggle_mute_voice()

    def toggle_voice_mode(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl.toggle_voice_mode()

    # --- Voice input ------------------------------------------------------

    def _voice_deps(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._voice_deps()

    def _refresh_chips(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._refresh_chips()

    def _cycle_thinking(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._cycle_thinking()

    def _reset_composer_placeholder(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._reset_composer_placeholder()

    def _end_voice_session(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._end_voice_session()

    def _toggle_voice_recording(self):
        # Пока открываем/закрываем поток (до пары секунд на кривых драйверах),
        # лишние клики игнорируются — иначе гонка порождает два стрима.
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._toggle_voice_recording()

    def _refresh_voice_level(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._refresh_voice_level()

    def _start_voice_recording(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._start_voice_recording()

    def _start_voice_recording_inner(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._start_voice_recording_inner()

    def _stop_voice_recording(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._stop_voice_recording()

    def _on_voice_timeout(self, token):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._on_voice_timeout(token)

    def build_transcriber(self, vad_filter: bool = True, quality_override: str = None,
                          max_seconds: int = None, batched: bool = False):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl.build_transcriber(vad_filter, quality_override, max_seconds, batched)

    def _transcribe_voice_async(self, audio, token=-1):
        # Тумблер «Распознавание речи»: выключен — голос не уходит в модель.
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._transcribe_voice_async(audio, token)

    def _on_voice_partial(self, text: str, token=-1):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._on_voice_partial(text, token)

    def _cancel_voice_recording(self):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._cancel_voice_recording()

    def _on_voice_finished(self, text: str, token=-1):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._on_voice_finished(text, token)

    def _on_completer_activated(self, kind: str, payload: str):
        if kind == "slash":
            if payload.startswith("__action__:"):
                act = payload.split(":", 1)[1]
                self.input.clear()
                if act in ("inbox", "tasks", "jarvis_hub"):
                    self.open_workspace_page(act)
                elif act == "zen":
                    self.toggle_zen_mode()
                elif act == "new_chat":
                    asyncio.create_task(self.new_chat())
                elif act == "clear":
                    self.input.clear()
                return
            self.input.setPlainText(payload)
            cur = self.input.textCursor()
            cur.movePosition(QTextCursor.MoveOperation.End)
            self.input.setTextCursor(cur)
            self.input.setFocus()
            return
        if kind == "file":
            cur_txt = self.input.toPlainText()
            pos = self.input.textCursor().position()
            head = cur_txt[:pos]
            at_idx = head.rfind("@")
            if at_idx >= 0:
                updated = cur_txt[:at_idx + 1] + payload + " " + cur_txt[pos:]
                new_pos = at_idx + 1 + len(payload) + 1
                self.input.setPlainText(updated)
                cur = self.input.textCursor()
                cur.setPosition(new_pos)
                self.input.setTextCursor(cur)
                self.input.setFocus()

    def _on_voice_error(self, message: str, token=-1):
        ctrl = getattr(self, 'voice_ctrl', None) or VoiceController(self)
        return ctrl._on_voice_error(message, token)

    def apply_theme(self):
        # Иконки — раньше стиля: их цвет зависит от темы, а перерисовываются
        # они только у тех виджетов, что уже носят иконку.
        try:
            from .icons import colour_for_theme, set_colour
            set_colour(colour_for_theme(self.config))
        except Exception as exc:                        # noqa: BLE001
            print("[icons] не удалось перекрасить:", exc)
        apply_to_application(self.config)
        # Метрики шрифта меняются вместе с темой. Подписи верхних кнопок
        # мерились до применения темы, поэтому на узком окне «Среда ▾»
        # обрезалась: пересчитываем минимум уже на конечном шрифте.
        for btn in (getattr(self.title_bar, "workspace_pill", None),
                    getattr(self.title_bar, "ide_env_btn", None),
                    getattr(self.title_bar, "extended_mode_btn", None)):
            if btn is not None:
                self.title_bar._fit_text(btn)
        if hasattr(self, 'glass_nav'):
            self.glass_nav.sync_theme()
        is_capsule = self.config.get("theme", "") in ("liquid_glass", "enigma", "mica_blur")
        for b in getattr(self, "sidebar_tool_buttons", []):
            b.setProperty("capsule", is_capsule)
            b.update()
        self.setWindowOpacity(max(0.70, min(1.0, int(self.config.get("window_opacity", 100)) / 100)))
        if hasattr(self, "chat"):
            self.chat.set_message_width(self.config.get("message_width", 920))
        QTimer.singleShot(0, self, self.update_window_mask)

    def retranslate_ui(self):
        """Apply the selected UI language to already-visible chrome.

        Full live retranslation of every dialog is not feasible without a
        Qt translator pipeline, so this covers the always-visible surfaces:
        welcome screen, send button and thinking combo. Everything else
        picks the language up when (re)created.
        """
        try:
            from i18n import retranslate

            retranslate(self)
        except Exception as exc:                  # тишина здесь мешала искать причину
            print("[i18n] retranslate_ui failed:", exc, flush=True)
        if hasattr(self, "title_bar") and hasattr(self.title_bar, "retranslate_ui"):
            try:
                self.title_bar.retranslate_ui()
            except Exception:
                pass
        if hasattr(self, "chat_header_bar") and hasattr(self.chat_header_bar, "retranslate_ui"):
            try:
                self.chat_header_bar.retranslate_ui()
            except Exception:
                pass
        if hasattr(self, "workspace_tabs"):
            for index in range(self.workspace_tabs.count()):
                data = str(self.workspace_tabs.tabData(index) or "")
                if data.startswith("tool:"):
                    key = data.split(":", 1)[1]
                    entry = panel_registry.workspace_page(key)
                    if entry is not None:
                        title = tr(entry.title)
                        self.workspace_tabs.setTabText(index, self._short_tab_title(title))
                        self.workspace_tabs.setTabToolTip(index, title)
            self._refresh_chat_tab_titles()
        if hasattr(self, "_rail_button_tips"):
            for btn, tip_fn in self._rail_button_tips:
                try:
                    btn.setToolTip(tip_fn())
                except Exception:
                    pass
        if hasattr(self, "chats") and hasattr(self, "db"):
            try:
                asyncio.get_running_loop().create_task(self.reload_chats())
            except Exception:
                pass
        if hasattr(self, "thinking"):
            for index in range(self.thinking.count()):
                key = self.thinking.itemData(index)
                if key in THINKING_LEVELS:
                    self.thinking.setItemText(index, tr(THINKING_LEVELS[key]))
        # Кнопка режима и её меню собираются в коде, а не из .ui: после смены
        # языка их нужно переписать руками.
        if hasattr(self, "mode_button") and self.mode_button is not None:
            menu = getattr(self, "mode_menu", None)
            if menu is not None:
                labels = {key: tr(text)
                          for key, text, _hint in agent_modes.options()}
                for action in menu.actions():
                    text = labels.get(action.data())
                    if text:
                        action.setText(text)
            self._retitle_mode()
        self._refresh_chips()
        if hasattr(self, "send") and not self.generation:
            self.send.setToolTip(tr("Отправить"))
        if hasattr(self, "chat") and not self.chat.messages:
            self.chat.show_welcome()

    def _apply_clean_look(self):
        """Спокойный вид: без декоративных оверлеев, с фирменными цветами.

        Фон окна (media_background) НЕ прячем: он же закрашивает окно. Если
        его скрыть, frameless-окно с WA_TranslucentBackground становится
        прозрачным и показывает рабочий стол.
        """
        opacity = max(0.70, min(1.0, int(self.config.get("window_opacity", 100)) / 100))
        self.setWindowOpacity(opacity)
        if hasattr(self, "media_background") and self.media_background is not None:
            self.media_background.show()

    def _refresh_accent_widgets(self):
        """Раздать новый акцент тем, кто рисует себя сам.

        Обычные виджеты перекрашивает QSS, а скошенные модули и объёмное
        ядро рисуют себя вручную — им акцент надо передать, иначе после
        смены акцента они остаются прежнего цвета.
        """
        accent = self._accent_hex()
        for button in getattr(self, "sidebar_tool_buttons", None) or []:
            button.set_accent(accent)
        shine = getattr(self, "new_btn_shine", None)
        if shine is not None:
            shine.set_accent(accent)
        for ov in self.findChildren(GlowHoverOverlay):
            ov.set_accent(accent)
        for lv in self.findChildren(ListHoverGlowOverlay):
            lv.set_accent(accent)
        field = getattr(self, "core_field", None)
        if field is not None:
            field.reload()

    def apply_visual_settings(self):
        # Акцент — раньше всех: он нужен и «чистому» виду, и тактическому.
        self._refresh_accent_widgets()
        # Тема и звуки нужны обеим веткам. Раньше они висели в самом конце, а
        # «чистая» ветка выходила через return: выключив декоративный слой,
        # человек терял и фирменную тему, и щелчки кнопок. Общее — в начало.
        install_ui_sounds(QApplication.instance(), self.config)
        self.apply_theme()
        # Главный выключатель декоративного слоя. Раньше в «чистой» ветке слой
        # просто hide()'или, но фильтр на приложении оставался: первое же
        # движение мыши звало _on_move(), который показывал слой и снова прятал
        # системный курсор. Человек выключал «красивую мышку» — она возвращалась.
        # Состояние задаём один раз здесь, до любой ветки.
        overlay = getattr(self, "cursor_overlay", None)
        if overlay is not None and hasattr(overlay, "set_suppressed"):
            overlay.set_suppressed(not bool(self.config.get("fx_decor", True)))
        # Главный выключатель снят: декоративные наложения (сканлайны, виньетка,
        # частицы, неоновый след, HUD-углы, бегущая строка, свечение краёв)
        # скрыты, а окно остаётся в фирменной теме и со звуками.
        if not self.config.get("fx_decor", True):
            for name in ("ambient_overlay", "trail_overlay", "hud_corners",
                         "status_ticker", "letterbox", "cursor_overlay"):
                widget = getattr(self, name, None)
                if widget is not None:
                    widget.hide()
            self._apply_clean_look()
            return
        tactical = ui_mode_is_tactical(self.config)
        # Сцену и след, выбранные вручную, показываем в любом режиме
        # интерфейса: пользователь включил их сам, и прятать выбор за
        # «тактическим» режимом было бы неожиданно.
        scene_on = bool(self.config.get("effects_enabled", False)) and str(
            self.config.get("fx_scene", "classic") or "classic") != "classic"
        trail_on = bool(self.config.get("trail_enabled", False))
        if hasattr(self, "media_background") and self.media_background is not None:
            self.media_background.reload()
        if hasattr(self, "ambient_overlay") and self.ambient_overlay is not None:
            if tactical or scene_on:
                self.ambient_overlay.reload()
                self.ambient_overlay.raise_()
                self.ambient_overlay.show()
            else:
                self.ambient_overlay.hide()
        if hasattr(self, "trail_overlay") and self.trail_overlay is not None:
            self.trail_overlay.points.clear()
            if hasattr(self.trail_overlay, "reload_style"):
                self.trail_overlay.reload_style()
            self.trail_overlay.setVisible(tactical or trail_on)
        if hasattr(self, "cursor_overlay") and self.cursor_overlay is not None:
            # Магнитный курсор — часть тактического слоя; reload() сам решает,
            # показать слой или вернуть системный курсор (см. ui/cursor.py).
            self.cursor_overlay.setGeometry(self.rect())
            self.cursor_overlay.reload()
            self.cursor_overlay.setVisible(self.cursor_overlay.enabled())
            if self.cursor_overlay.isVisible():
                self.cursor_overlay.raise_()
        if hasattr(self, "hud_corners") and self.hud_corners is not None:
            self.hud_corners.config = self.config
            self.hud_corners.setVisible(tactical)
            if tactical:
                self.hud_corners.raise_()
            self.hud_corners.update()
        if hasattr(self, "letterbox") and self.letterbox is not None:
            self.letterbox.config = self.config
            self.letterbox.setVisible(tactical)
        if hasattr(self, "status_ticker") and self.status_ticker is not None:
            self.status_ticker.setVisible(tactical)
        if hasattr(self, "take_indicator") and self.take_indicator is not None:
            self.take_indicator.setVisible(tactical)
        if hasattr(self, "frame_timer") and self.frame_timer is not None:
            self.frame_timer.setInterval({"eco": 66, "balanced": 33, "maximum": 16}.get(self.config.get("visual_performance", "balanced"), 33))
            self._sync_metrics_timers()
        # The avatar colour is set inline in build_sidebar, refresh it on accent changes.
        if hasattr(self, "new_btn") and self.new_btn is not None:
            self._refresh_avatar_style()
        # Refresh the UI-mode chip in the sidebar (if any).
        if hasattr(self, "ui_mode_chip") and self.ui_mode_chip is not None:
            self.ui_mode_chip.setText("TACTICAL" if tactical else "STANDARD")
        # Refresh the extensions counter.
        if hasattr(self, "ext_status") and self.ext_status is not None and hasattr(self, "extension_manager") and self.extension_manager is not None:
            count = len(self.extension_manager.all())
            enabled = len(self.extension_manager.enabled_extensions())
            # Счётчик расширений тоже был написан по-украински прямо в русском
            # исходнике — проверка его не видела, а человек на русском окне
            # читал «встановлено · активних».
            self.ext_status.setText(
                tr("%d установлено · %d активных") % (count, enabled))
    def _refresh_avatar_style(self):
        # Find the avatar QLabel inside the sidebar (first child of the account card).
        if not hasattr(self, "chats"):
            return
        from .theme_engine import ACCENTS, accent_quad
        accent_color = accent_quad(self.config)[0]
        style = (
            f"background:{accent_color};border:1px solid #ffffff;border-radius:17px;"
            f"font-weight:800;color:#ffffff;font-family:'Cascadia Mono','Consolas',monospace"
        )
        for label in self.findChildren(QLabel):
            if label.text() == "R" and label.styleSheet().startswith("background:"):
                label.setStyleSheet(style)
                return

    def _refresh_widget_surface(self, widget):
        if widget is None:
            return
        rect = QRect(widget.mapTo(self, QPoint(0, 0)), widget.size()).intersected(self.rect())
        if not rect.isEmpty():
            self.update(rect)

    def update_window_mask(self):
        if self.isMaximized():
            if getattr(self, "_last_mask_key", None) is not None:
                self._last_mask_key = None
                self.clearMask()
            return
        radius = max(0, int(self.config.get("corner_radius", 16)))
        mask_key = (self.width(), self.height(), radius)
        if getattr(self, "_last_mask_key", None) == mask_key:
            return
        self._last_mask_key = mask_key
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), radius, radius)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_window_mask()
        if hasattr(self, "trail_overlay"):
            self.trail_overlay.setGeometry(self.rect())
        if hasattr(self, "ambient_overlay") and self.centralWidget():
            shell = self.ambient_overlay.parentWidget()
            self.ambient_overlay.setGeometry(shell.rect())
            self.ambient_overlay.raise_()
        if hasattr(self, "hud_corners") and self.centralWidget():
            # HUD corner brackets hug the inside of the app shell frame.
            root = self.hud_corners.parentWidget()
            if root:
                self.hud_corners.setGeometry(root.rect())
                self.hud_corners.raise_()
        if hasattr(self, "obsidian_toast") and self.obsidian_toast is not None and self.obsidian_toast.isVisible():
            self.obsidian_toast.reposition()
        if hasattr(self, "cursor_overlay") and self.cursor_overlay is not None:
            # Курсор — самый верхний слой: он должен быть над HUD-уголками.
            self.cursor_overlay.setGeometry(self.rect())
            self.cursor_overlay.raise_()

    def add_neon_trail(self, global_point):
        if hasattr(self, "trail_overlay"):
            self.trail_overlay.add_point(self.mapFromGlobal(global_point))

    def _sync_metrics_timers(self):
        """Запустить таймеры FPS только под видимый HUD метрик."""
        wanted = bool(self.config.get("show_metrics", False))
        for name in ("frame_timer", "fps_timer"):
            timer = getattr(self, name, None)
            if timer is None:
                continue
            if wanted and not timer.isActive():
                timer.start()
            elif not wanted and timer.isActive():
                timer.stop()
        if not wanted:
            self.frame_ticks = 0

    def frame_tick(self):
        self.frame_ticks += 1

    def commit_fps(self):
        self.ui_fps = self.frame_ticks
        self.frame_ticks = 0
        self.render_metrics()

    def estimate_tokens(self, value):
        # Счёт один на всё приложение и живёт в core/context_compaction.py:
        # им же пользуется сжатие контекста, решая, пора ли сворачивать. Два
        # похожих счётчика однажды разошлись бы, и сжатие срабатывало бы не
        # тогда, когда о нём думают, — а заметить это было бы нечем.
        return context_compaction.estimate_tokens(value)

    def show_live_metrics(self, prompt_tokens=0, output_tokens=0, route_name=None):
        self.live_prompt_tokens = max(0, int(prompt_tokens or 0))
        self.live_output_tokens = max(0, int(output_tokens or 0))
        if route_name is not None:
            self.current_route_name = route_name
        self.render_metrics()

    def update_metrics(self, prompt_tokens=None, output_tokens=None, route_name=None):
        if prompt_tokens is not None:
            self.session_prompt_tokens += max(0, int(prompt_tokens))
        if output_tokens is not None:
            self.session_output_tokens += max(0, int(output_tokens))
        self.live_prompt_tokens = 0
        self.live_output_tokens = 0
        if route_name is not None:
            self.current_route_name = route_name
        self.render_metrics()

    def render_metrics(self):
        route = f"  │  {self.current_route_name}" if self.current_route_name else ""
        live = ""
        if self.live_prompt_tokens or self.live_output_tokens:
            live = f"  │  LIVE {self.live_prompt_tokens:,} → {self.live_output_tokens:,}"
        # Gaming style: bracketed values, monospaced (already in QSS).
        self.metrics_label.setText(
            f"[FPS {self.ui_fps:02d}]  [IN {self.session_prompt_tokens:,}]  [OUT {self.session_output_tokens:,}]{live}{route}"
        )

    def api_pool_changed(self, enabled):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.api_pool_changed(enabled)

    def open_api_pool(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_api_pool()

    def _api_pool_finished(self, result):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._api_pool_finished(result)

    def open_multitask_window(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.open_multitask_window()

    def refresh_prompt_profiles(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.refresh_prompt_profiles()

    def current_system_prompt(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.current_system_prompt()

    def refresh_console_profiles(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.refresh_console_profiles()

    def console_selected(self, _index):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.console_selected(_index)

    async def connect_selected_console(self, profile_id):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return await ctrl.connect_selected_console(profile_id)

    def console_bound_changed(self, enabled):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.console_bound_changed(enabled)

    def console_state_changed(self, profile_id, _connected):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.console_state_changed(profile_id, _connected)

    def update_console_status(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.update_console_status()

    def _gateway_url(self):
        return str(self.config.get("opencode_server_url", "") or "http://127.0.0.1:4096")

    def _gateway_port(self):
        from urllib.parse import urlparse
        port = urlparse(self._gateway_url()).port
        return str(port or 4096)

    def _gateway_password(self):
        """Server password for opencode >=1.15: generate once and persist."""
        password = str(self.config.get("opencode_server_password", "") or "")
        if not password:
            password = secrets.token_urlsafe(24)
            self.config.set("opencode_server_password", password)
        return password

    def _gateway_client(self):
        return OpenCodeServerClient(
            self._gateway_url(),
            self.config.get("opencode_server_username", "opencode"),
            self._gateway_password(),
        )

    def toggle_gateway(self):
        self.gateway_manual = True
        if self.gateway_process and self.gateway_process.state() != QProcess.NotRunning:
            self.stop_gateway()
        else:
            asyncio.create_task(self._start_gateway())

    async def _ensure_gateway_running(self, max_wait: float = 25.0) -> bool:
        """Автозапуск opencode serve: здоровый → ок; иначе стартуем и ждём."""
        try:
            await self._gateway_client().health()
            return True
        except Exception:
            pass
        self.gateway_manual = False
        await self._start_gateway()
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline:
            await asyncio.sleep(0.3)
            try:
                await self._gateway_client().health()
                return True
            except Exception:
                if self.gateway_process and self.gateway_process.state() == QProcess.NotRunning \
                        and self.gateway_status.text().startswith("порт занят"):
                    return False
        try:
            await self._gateway_client().health()
            return True
        except Exception:
            return False

    async def _start_gateway(self):
        password = self._gateway_password()
        try:
            health = await self._gateway_client().health()
            self.gateway_status.setText(f"OK · v{health.get('version', 'unknown')}")
            return
        except Exception as health_error:
            if "401" in str(health_error):
                self.gateway_status.setText("порт занят чужим сервером (401)")
                # Неблокирующий вариант вместо модального окна.
                print("[GATEWAY] Порт занят сервером с другим паролем:", health_error, flush=True)
                return

        opencode_exe, _launcher = video_editor().find_opencode_executable()
        serve_args = ["serve", "--hostname", "127.0.0.1", "--port", self._gateway_port()]
        if opencode_exe:
            self.gateway_process = QProcess(self)
            self.gateway_process.setProgram(opencode_exe)
            self.gateway_process.setArguments(serve_args)
        else:
            node = video_editor().find_node_executable()
            npx_cli = video_editor().find_npx_cli(node)
            if not node or not npx_cli:
                self.gateway_status.setText("opencode/Node.js не найдены")
                video_editor().show_copyable_error(
                    self,
                    "OpenCode Gateway",
                    tr("Не удалось запустить opencode: не найден ни opencode, ни Node.js.\n\n"
                    "Установите Node.js (LTS) с сайта https://nodejs.org\n"
                    "и перезапустите RenikAI, затем выполните:\n"
                    "npm install -g opencode-ai\n\n"
                    "Либо запустите сервер вручную:\n"
                    "opencode serve --hostname 127.0.0.1 --port 4096"),
                )
                return
            self.gateway_process = QProcess(self)
            self.gateway_process.setProgram(node)
            self.gateway_process.setArguments([npx_cli, "--yes", "opencode-ai", *serve_args])
        # Inherit the full parent environment: an explicitly set (non-empty)
        # QProcessEnvironment replaces it entirely, and opencode crashes right
        # after "listening" without SystemRoot/APPDATA/PATH.
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("OPENCODE_SERVER_PASSWORD", password)
        self.gateway_process.setProcessEnvironment(environment)
        self.gateway_process.setProcessChannelMode(QProcess.MergedChannels)
        self.gateway_log = ""
        self.gateway_stopping = False
        self.gateway_process.readyReadStandardOutput.connect(self._read_gateway_output)
        self.gateway_process.errorOccurred.connect(self._gateway_process_error)
        self.gateway_process.finished.connect(self._gateway_process_finished)
        self.gateway_process.start()
        if not self.gateway_process.waitForStarted(3000):
            self._gateway_process_error(QProcess.FailedToStart)
            return
        self.gateway_status.setText("запускается…")
        self.gateway_btn.setText("Остановить сервер")
        self.gateway_poll_attempts = 0
        self.gateway_poll.start()

    def _read_gateway_output(self):
        if not self.gateway_process:
            return
        text = bytes(self.gateway_process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if text:
            self.gateway_log = (self.gateway_log + text)[-8000:]

    async def _poll_gateway(self):
        try:
            health = await self._gateway_client().health()
            self.gateway_poll.stop()
            self.gateway_status.setText(f"OK · v{health.get('version', 'unknown')}")
        except Exception:
            self.gateway_poll_attempts += 1
            if self.gateway_process and self.gateway_process.state() == QProcess.NotRunning:
                self.gateway_poll.stop()
                self._gateway_failed(tr("не запустился"))
            elif self.gateway_poll_attempts >= 43:
                self.gateway_poll.stop()
                self.stop_gateway()
                self._gateway_failed(tr("не открыл порт за 30 секунд"))

    def _gateway_failed(self, reason):
        # Импорт на месте, как и в остальных ветках этого файла: ``core.tts``
        # тянет тяжёлые зависимости, и держать его в шапке незачем. Без него
        # отказ шлюза падал ``NameError`` — ровно в тот момент, когда человеку
        # и нужна причина отказа.
        from core.tts import debug_log
        self.gateway_status.setText(tr("ошибка: %s") % reason)
        self.gateway_btn.setText("Запустить сервер")
        log = self.gateway_log.strip()[-6000:]
        if not getattr(self, "gateway_manual", False):
            # Сервер поднимался сам, ради ответа. Модальное окно здесь
            # перекрывает чат и ждёт нажатия — а человек ждёт ответа. Причина
            # уже видна в статусе и приходит сообщением в чат.
            debug_log("gateway: не запустился (%s), лог: %s" % (reason, log[-800:]))
            return
        video_editor().show_copyable_error(
            self,
            "OpenCode Gateway",
            tr("OpenCode %s.\n\n"
               "1) Проверьте установку CLI:\n"
               "   npm install -g opencode-ai\n"
               "2) Запустите сервер вручную:\n"
               "   opencode serve --hostname 127.0.0.1 --port 4096\n"
               "3) Если Windows показывает «Access is denied», разрешите "
               "opencode.exe в Windows Security (или переустановите CLI).\n\n"
               "Лог процесса (можно скопировать):\n") % reason
            + (log if log else tr("— пусто —")),
        )

    def _gateway_process_error(self, error):
        self.gateway_poll.stop()
        if getattr(self, "gateway_stopping", False):
            # We killed the process ourselves — not a real crash.
            return
        error_names = {
            QProcess.FailedToStart: tr("FailedToStart — программа не запустилась"),
            QProcess.Crashed: tr("Crashed — процесс упал"),
            QProcess.Timedout: tr("Timedout — превышен таймаут"),
            QProcess.WriteError: tr("WriteError — ошибка записи"),
            QProcess.ReadError: tr("ReadError — ошибка чтения"),
            QProcess.UnknownError: "UnknownError",
        }
        self._gateway_failed(error_names.get(error, str(error)) + tr(" (тип QProcess)"))

    def _gateway_process_finished(self, _code, _status):
        self.gateway_poll.stop()
        # Здесь стояло сравнение с русской подписью «остановлен», которой в
        # этом ярлыке никогда не было (ярлык ставится как «сервер остановлен»),
        # поэтому заслон не срабатывал ни разу — присвоение было безусловным.
        # Сверять подпись нельзя: её переводит словарь, и на украинском
        # сравнение сломалось бы молча. Ставим подпись напрямую.
        self.gateway_status.setText("сервер остановлен")
        self.gateway_btn.setText("Запустить сервер")

    def stop_gateway(self):
        self.gateway_poll.stop()
        self.gateway_stopping = True
        if self.gateway_process:
            try:
                self.gateway_process.kill()
                self.gateway_process.waitForFinished(2000)
            except Exception:
                pass
            self.gateway_process = None
        self.gateway_status.setText("сервер остановлен")
        self.gateway_btn.setText("Запустить сервер")

    def open_consoles(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_consoles()

    def closeEvent(self, event):
        try:
            if getattr(self, "_global_hotkey", None) is not None:
                self._global_hotkey.unregister()
        except Exception:
            pass
        # Магнитный курсор прячет системный указатель — при закрытии окна его
        # обязательно вернуть, иначе override останется висеть до конца
        # процесса и человек останется без курсора в приложении.
        try:
            overlay = getattr(self, "cursor_overlay", None)
            if overlay is not None:
                overlay._release_cursor()
        except Exception:
            pass
        try:
            if getattr(self, "mcp_manager", None) is not None:
                self.mcp_manager.stop_all()
        except Exception:
            pass
        # Сторож гасим вместе с окном: поднимать серверы в закрывающемся
        # приложении бессмысленно, а `stop_all` уже снял флаг «нужен».
        try:
            if getattr(self, "_mcp_watchdog", None) is not None:
                self._mcp_watchdog.stop()
        except Exception:
            pass
        # Расписания гасим вместе с окном: тик, который остался жив, дёргал бы
        # уже наполовину разобранное окно.
        try:
            if getattr(self, "schedule_timer", None) is not None:
                self.schedule_timer.stop()
        except Exception:
            pass
        try:
            if getattr(self, "_update_check_timer", None) is not None:
                self._update_check_timer.stop()
        except Exception:
            pass
        # Оверлей держит микрофон/таймеры; без закрытия приложение
        # оставалось жить с одним оверлеем после закрытия главного окна.
        overlay = getattr(self, "_voice_mode_overlay", None)
        if overlay is not None:
            try:
                overlay.close()
            except Exception:
                pass
        if getattr(self, "memory", None) is not None:
            try:
                self.memory.close()
            except Exception:
                pass
        # Точки: гасим планировщик, иначе его задача переживёт окно и будет
        # будить модель уже после закрытия приложения.
        runtime = getattr(self, "_dots_runtime", None)
        if runtime is not None:
            try:
                runtime.stop()
            except Exception:
                pass
        # Несработавшие напоминания остаются в JSON и сработают при следующем
        # запуске; здесь глушим только QTimer-ы текущего процесса.
        if getattr(self, "reminders", None) is not None:
            try:
                self.reminders.close()
            except Exception:
                pass
        if self._closing_after_consoles:
            if self in self.window_group:
                self.window_group.remove(self)
            if self.generation:
                self.generation.cancel()
            if getattr(self, "_ticker_task", None):
                self._ticker_task.cancel()
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.remote_bridge.stop())
            except RuntimeError:
                pass
            event.accept()
            return
        active = [profile for profile in self.config.console_profiles() if self.console_hub.is_connected(profile.get("id", ""))]
        if not active:
            self.stop_gateway()
            if self in self.window_group:
                self.window_group.remove(self)
            if self.generation:
                self.generation.cancel()
            if getattr(self, "_ticker_task", None):
                self._ticker_task.cancel()
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.remote_bridge.stop())
                loop.create_task(self.plugin_runtime.shutdown())
            except RuntimeError:
                pass
            event.accept()
            return
        names = ", ".join(profile.get("name", tr("Консоль")) for profile in active)
        answer = QMessageBox.question(
            self, tr("Активные консоли"),
            tr("Сейчас подключены: %s.\n\n"
               "Остановить управляемые процессы и закрыть RenikAI?") % names,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            event.ignore()
            return
        event.ignore()
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.shutdown_consoles_and_close())
        except RuntimeError:
            pass

    async def shutdown_consoles_and_close(self):
        await self.console_hub.shutdown_all(graceful=True)
        self.stop_gateway()
        try:
            await asyncio.wait_for(self.plugin_runtime.shutdown(), timeout=3)
        except Exception:
            pass
        self._closing_after_consoles = True
        self.close()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            minimized = self.isMinimized()
            anim_running = hasattr(self, "_status_pulse_anim") and self._status_pulse_anim.state() == QAbstractAnimation.Running
            anim_paused = hasattr(self, "_status_pulse_anim") and self._status_pulse_anim.state() == QAbstractAnimation.Paused
            if minimized and anim_running:
                self._status_pulse_anim.pause()
            elif not minimized and anim_paused:
                self._status_pulse_anim.resume()
            # Pause/resume background render loops while minimized to save CPU/GPU.
            field = getattr(self, "core_field", None)
            if field is not None and hasattr(field, "timer"):
                if minimized and field.timer.isActive():
                    field.timer.stop()
                elif not minimized and getattr(field, "_enabled", True) and field.isVisible() and not field.timer.isActive():
                    field.timer.start()
            overlay = getattr(self, "ambient_overlay", None)
            if overlay is not None and hasattr(overlay, "timer"):
                if minimized and overlay.timer.isActive():
                    overlay.timer.stop()
                elif not minimized and hasattr(overlay, "_should_tick") and overlay._should_tick() and not overlay.timer.isActive():
                    overlay.timer.start()
            bg = getattr(self, "media_background", None)
            if bg is not None and hasattr(bg, "_sync_timer"):
                bg._sync_timer(not minimized and self.isVisible())
            ft = getattr(self, "frame_timer", None)
            if ft is not None:
                if minimized and ft.isActive():
                    ft.stop()
                elif not minimized and hasattr(self, "_sync_metrics_timers"):
                    self._sync_metrics_timers()
            vc = getattr(self, "voice_card", None)
            av = getattr(vc, "avatar", None) if vc is not None else getattr(self, "voice_avatar", None)
            if av is not None and hasattr(av, "_timer"):
                if minimized and av._timer.isActive():
                    av._timer.stop()
                elif not minimized and hasattr(av, "isVisible") and av.isVisible() and not av._timer.isActive():
                    av._timer.start()
        super().changeEvent(event)

    def hideEvent(self, event):
        if hasattr(self, "_status_pulse_anim") and self._status_pulse_anim.state() == QAbstractAnimation.Running:
            self._status_pulse_anim.pause()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "_status_pulse_anim") and self._status_pulse_anim.state() == QAbstractAnimation.Paused:
            self._status_pulse_anim.resume()

    def toggle_max(self):
        if self.isMaximized():
            self.showNormal()
            QTimer.singleShot(0, self, self.update_window_mask)
            self._title_max(False)
        else:
            self.clearMask()
            self.showMaximized()
            self._title_max(True)

    def _title_max(self, maximized: bool):
        # Update the maximize/restore icon after the window state changes.
        if hasattr(self, "title_bar") and getattr(self.title_bar, "update_max_icon", None):
            self.title_bar.update_max_icon(maximized)

    async def start(self):
        # Маркер сборки в TTS-логе: видно, перезапущено ли приложение после
        # фиксов (старый процесс = старый код = старые баги).
        try:
            import ui.voice_mode as _vm
            from core.tts import debug_log
            debug_log(f"=== RenikAI {__version__} старт · overlay asyncio-fix: "
                      f"{hasattr(_vm, 'asyncio')} ===")
        except Exception:
            pass
        await self.reload_chats()
        if not self.chats.count():
            await self.new_chat()
        else:
            await self.load_chat(self.chats.item(0).data(Qt.UserRole))
        # Activate plugins after the window is up: a broken plugin can never
        # block construction, only log a failure in the Plugin Manager.
        self.plugin_runtime.set_host_complete(self._plugin_model_complete)
        self.plugin_runtime.set_host_providers(lambda: list(PROVIDERS))
        self.plugin_runtime.bus.emit("app.starting", {})
        results = await self.plugin_runtime.activate_all()
        for plugin_id, error in results.items():
            if error:
                print(f"[PLUGIN:{plugin_id}] {error}")
        self.plugin_runtime.notify_ui_consumers()
        self.plugin_runtime.bus.emit("app.started", {})
        # Зрение экрана (тикер) — по настройкам.
        self.apply_screen_vision()
        # Точки: постоянные агенты просыпаются сами, пока окно открыто.
        # Запуск после того, как окно поднялось: сбой в точке не должен мешать
        # приложению открыться.
        self.dots_runtime().start()
        # Мост — автозапуск: AIRI и телефон работают без лишних кликов.
        if self.config.get("bridge_auto_start", True):
            asyncio.create_task(self._start_bridge_quiet())
        if self.config.get("auto_check_updates", True):
            asyncio.create_task(self.check_updates(True))
        asyncio.create_task(self._sync_sources_quiet())
        if getattr(self, "_update_check_timer", None) is None:
            self._update_check_timer = QTimer(self)
            self._update_check_timer.setInterval(2 * 60 * 60 * 1000)
            self._update_check_timer.timeout.connect(
                lambda: self.config.get("auto_check_updates", True)
                and asyncio.create_task(self.check_updates(True))
            )
            self._update_check_timer.start()
        # Type first, click never: without this the initial focus landed on a
        # title-bar window button, where Space/Enter minimises or closes.
        if getattr(self, "input", None) is not None:
            self.input.setFocus()

    async def _start_bridge_quiet(self):
        try:
            await self.remote_bridge.start()
        except Exception as exc:
            from core.tts import debug_log
            debug_log(f"bridge auto-start failed: {exc}")

    async def _sync_sources_quiet(self):
        try:
            from core.program_sync import sync_all_sources
            await asyncio.to_thread(sync_all_sources, self.config, 3.0)
        except Exception as exc:
            from core.tts import debug_log
            debug_log(f"program sync failed: {exc}")

    def open_plugins(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_plugins()

    async def _plugin_model_complete(self, system="", prompt="", temperature=0.2,
                                     max_tokens=4096, provider="", model="",
                                     api_key=""):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._plugin_model_complete(system, prompt, temperature, max_tokens, provider, model, api_key)
    # ------------------------------------------------------- под-агенты (§3)
    async def _subagent_complete(self, messages, tools=None, temperature=0.2,
                                 provider=""):
        """Один ответ модели для под-агента — вместе с вызовами инструментов.

        От `_plugin_model_complete` отличается именно вызовами: под-агент — это
        цикл «модель → инструмент → модель», и без разбора вызовов он выродился
        бы в один вопрос-ответ.

        Исключений не поднимаем: `SubAgentRunner` ждёт словарь и сам решает, что
        делать с ошибкой. Исключение здесь выглядело бы как «агент сломался», а
        не как «одна ветка не справилась», — и унесло бы с собой весь ответ.
        """
        answer = {"content": "", "tool_calls": [], "error": ""}
        try:
            provider_name = str(provider or "").strip()
            if provider_name and provider_name not in PROVIDERS:
                return dict(answer,
                            error=tr("Неизвестный провайдер: %s") % provider_name)
            if not provider_name:
                provider_name = self.config.get("provider", "OpenRouter")
            model = configured_model(provider_name, self.config)
            history = []
            for item in messages or []:
                if not isinstance(item, dict):
                    continue
                entry = {"role": str(item.get("role") or "user"),
                         "content": str(item.get("content") or "")}
                if item.get("tool_calls"):
                    entry["tool_calls"] = item["tool_calls"]
                if item.get("name"):
                    entry["name"] = item["name"]
                history.append(entry)
            pieces = []
            native = []
            provider_obj = create_provider(provider_name, self.config, None, translate=tr)
            async for event in provider_obj.stream_chat(
                    model, history, temperature, tools=(tools or None),
                    max_tokens=4096):
                kind, chunk = event if isinstance(event, tuple) else ("content", event)
                if kind == "error":
                    return dict(answer, content="".join(pieces), error=str(chunk))
                if kind == "tool_call":
                    native.append(chunk)
                    continue
                if kind == "content":
                    pieces.append(str(chunk))
            content = "".join(pieces)
            calls = subagents.parse_calls(native)
            if not calls and content:
                # Локальные сборки присылают вызовы текстом. Под-агент обязан
                # понимать тот же формат, что и главный агент: иначе на таких
                # моделях он молча отвечал бы «инструментов нет» и возвращал
                # родителю выдумку вместо выводов.
                from core.tool_protocol import parse_tool_calls
                calls = subagents.parse_calls(parse_tool_calls(content))
                if calls:
                    content = self.visible_model_text(content)
            return {"content": content, "tool_calls": calls, "error": ""}
        except Exception as exc:
            return dict(answer, error=str(exc))

    def _make_subagent_executor(self, key):
        """Исполнитель с правами одного под-агента.

        Уровень доступа чата и режим плана продолжают действовать: права
        под-агента их **сужают**, а не заменяют. Иначе под-агент стал бы
        обходным путём вокруг запрета — ровно как плагин без второго заслона.
        """
        executor = ToolExecutor(
            self.config.get("workspace", ""), self.confirm_tool,
            self.config.get("permission_mode", "ask"),
            console_hub=self.console_hub,
            console_id=self.config.get("active_console_id", ""),
            video_source=self.config.get("chat_video_source", ""),
            screen_vision=self.config.get("screen_vision_mode", "on_demand") != "off",
            access_level=self._access_level_for_chat(),
            plan_mode_enabled=agent_modes.is_read_only(self.config),
            # Предикат, а не список: правило одно и живёт в core/subagents.py.
            # Список пришлось бы пересобирать при каждом изменении настроек, и
            # однажды он разошёлся бы с правилом.
            tool_allow=lambda name: subagents.allows(key, name),
        )
        # Память, карточка задачи и настройки — те же объекты, что у окна:
        # иначе под-агент видел бы другой набор фактов и другую рабочую папку.
        try:
            executor.memory = self.memory
            executor.task_store = self.task_store()
            executor.config = self.config
        except Exception:
            pass
        return executor

    def _subagent_image_content(self, paths):
        """Содержимое сообщения с картинками для под-агента.

        Тот же путь, что у главного агента: `Attachments.model_content`. Иначе
        под-агент видел бы картинку иначе, чем родитель, — и расхождение
        проявилось бы только на настоящем скриншоте.
        """
        items = []
        for raw in paths:
            path = Path(str(raw))
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            mime = ("image/png" if suffix == ".png"
                    else "image/webp" if suffix == ".webp" else "image/jpeg")
            items.append({"name": path.name, "path": str(path), "mime": mime,
                          "kind": "image", "size": path.stat().st_size})
        if not items:
            return None
        return self.attachments.model_content("", items)

    def _on_subagent_event(self, key, kind, payload):
        """Показать работу под-агента в «Мыслях».

        Родитель видит только вывод под-агента, поэтому без этих строк долгая
        работа выглядела бы зависанием: снаружи ничего не происходит, а внутри
        идёт прочёсывание сотни файлов.
        """
        found = subagents.spec(key)
        # Подпись берём переводимую, а не короткое латинское имя: журнал
        # «Мыслей» читает человек, и «Explore» посреди украинского интерфейса
        # было бы той же непереведённой строкой, только незаметной проверке —
        # она ищет кириллицу и латиницу не видит. И саму подпись переводим
        # здесь: она приходит из ядра значением, и без перевода на месте
        # получилась бы украинская фраза с русским именем внутри.
        label = tr(found["label"]) if found else str(key)
        if kind == "start":
            line = tr("Под-агент %s: приступил к задаче.") % label
        elif kind == "tool":
            line = tr("Под-агент %s: %s") % (label, payload.get("name", ""))
        elif kind == "stalled":
            line = (tr("Под-агент %s: остановлен — дальше повторяется одно и то "
                    "же.") % label)
        elif kind == "ceiling":
            line = tr("Под-агент %s: остановлен — исчерпан потолок раундов.") % label
        elif kind == "finish":
            line = tr("Под-агент %s: закончил.") % label
        else:
            line = tr("Под-агент %s: %s") % (label, kind)
        try:
            stream = getattr(self, "active_stream", None)
            if stream is not None:
                stream.log(line)
        except Exception:
            pass

    def _on_workflow_event(self, kind, payload):
        """Показать ход сценария в «Мыслях».

        Сценарий прогоняет сотни запусков под-агентов, а родителю
        возвращает один итог: без этих строк работа выглядела бы
        зависанием — снаружи не происходит ничего, а внутри идёт
        перебор. Имя сценария берём переводимое, как и подпись
        под-агента.
        """
        name = payload.get("name") or payload.get("workflow") or ""
        if kind == "start":
            line = tr("Сценарий «%s»: начал работу.") % name
        elif kind == "task":
            found = subagents.spec(payload.get("subagent"))
            label = (tr(found["label"]) if found
                     else str(payload.get("subagent", "")))
            line = tr("Сценарий «%s»: шаг %s — под-агент %s.") % (
                name, payload.get("where", "?"), label)
        elif kind == "finish":
            stopped = payload.get("stopped") or ""
            line = (tr("Сценарий «%s»: закончил%s.")
                    % (name, tr(", остановлен") if stopped else ""))
        else:
            line = tr("Сценарий «%s»: %s") % (name, kind)
        try:
            stream = getattr(self, "active_stream", None)
            if stream is not None:
                stream.log(line)
        except Exception:
            pass

    async def reload_chats(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return await ctrl.reload_chats()

    def filter_chats(self, text):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.filter_chats(text)

    def chat_menu(self, pos):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.chat_menu(pos)

    def open_chat_actions(self, cid, title, global_pos):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.show_chat_actions(cid, title, global_pos)

    async def rename_chat(self, cid, current):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return await ctrl.rename_chat(cid, current)

    async def delete_chat(self, cid):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return await ctrl.delete_chat(cid)

    def _open_cloud_menu(self):
        """Меню кнопки облака: чат и проект — разные вещи, и путать их нельзя."""
        btn = getattr(getattr(self, "chat_header_bar", None), "cloud_btn", None)
        menu = QMenu(self)
        act_chat = menu.addAction(tr("Выгрузить чат и продолжить в Telegram"))
        act_proj = menu.addAction(tr("Выгрузить проект (файлы рабочей папки)"))
        chosen = menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()) if btn else self.cursor().pos())
        if chosen is act_chat:
            asyncio.create_task(self.upload_chat_to_cloud(self.cid, getattr(self, "chat_title", "")))
        elif chosen is act_proj:
            asyncio.create_task(self.upload_project_to_cloud())

    async def export_html(self, cid, title):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return await ctrl.export_html(cid, title)

    async def upload_chat_to_cloud(self, cid, title):
        """Выгружает чат в облако RenikAI, чтобы продолжить его в Telegram.

        Сеть и разбор ответа живут в ``core.cloud_sync``: здесь только сбор
        сообщений из базы и показ результата человеку.
        """
        from core import cloud_sync

        cfg = self.config
        ready, why = cloud_sync.ready(cfg)
        if not ready:
            QMessageBox.information(self, tr("Продолжить в Telegram"), tr(why))
            return

        try:
            records = await self.db.message_records(cid)
        except Exception as exc:                              # noqa: BLE001
            self.show_toast(tr("Не удалось прочитать чат: %s") % str(exc)[:80], "err")
            return

        messages = [
            {"role": str(m.get("role") or ""), "content": str(m.get("content") or "")}
            for m in records
            if str(m.get("role") or "") in ("user", "assistant")
        ]
        if not messages:
            self.show_toast(tr("В этом чате пока нет сообщений"), "info")
            return

        project = ""
        workspace = str((cfg.get("workspace", "") if hasattr(cfg, "get") else "") or "").strip()
        if workspace:
            project = Path(workspace).name

        self.show_toast(tr("Выгружаю чат в облако…"), "info")
        result = await asyncio.to_thread(
            cloud_sync.push_chat, title or tr("Чат из программы"), messages, cfg, project, "desktop"
        )
        if result.get("ok"):
            self.show_toast(tr(cloud_sync.summary_text(result)), "ok")
        else:
            self.show_toast(tr(str(result.get("detail") or "Не получилось выгрузить")), "err")

    async def upload_project_to_cloud(self):
        """Выгружает файлы рабочей папки в облако, чтобы бот мог их читать."""
        from core import cloud_sync

        cfg = self.config
        ready, why = cloud_sync.ready(cfg)
        if not ready:
            QMessageBox.information(self, tr("Проект в облако"), tr(why))
            return
        workspace = str((cfg.get("workspace", "") if hasattr(cfg, "get") else "") or "").strip()
        if not workspace or not Path(workspace).is_dir():
            QMessageBox.information(
                self,
                tr("Проект в облако"),
                tr("Сначала выберите рабочую папку проекта: кнопка папки в шапке чата."),
            )
            return

        self.show_toast(tr("Собираю файлы проекта…"), "info")
        result = await asyncio.to_thread(
            cloud_sync.push_project, workspace, Path(workspace).name, cfg, ""
        )
        if result.get("ok"):
            self.show_toast(tr(cloud_sync.summary_text(result)), "ok")
        else:
            self.show_toast(tr(str(result.get("detail") or "Не получилось выгрузить")), "err")

    async def import_html(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return await ctrl.import_html()

    def open_antigravity_import_dialog(self):
        """Show local Antigravity conversations with project folders and import into RenikAI."""
        from core.antigravity_chats import (
            list_antigravity_chats,
            import_antigravity_chat,
            sync_all_antigravity_chats,
        )

        chats = list_antigravity_chats(limit=40, fast_summary=True)
        if not chats:
            QMessageBox.information(
                self,
                tr("Импорт из Antigravity"),
                tr("Чаты Antigravity не найдены в ~/.gemini/antigravity/brain."),
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Импорт чатов из Antigravity"))
        dlg.resize(620, 460)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        lbl = QLabel(tr("Выберите чат из Antigravity для переноса в RenikAI:"))
        lay.addWidget(lbl)

        lw = QListWidget()
        for c in chats:
            folder_lbl = c.workspace_name or tr("Без папки")
            item = QListWidgetItem(
                f"{c.title}  ·  [{folder_lbl}]  ·  {c.message_count}{tr(' сообщ.  ·  ')}{c.updated_label}"
            )
            item.setData(Qt.UserRole, c.conversation_id)
            if c.workspace_path:
                item.setToolTip(f"{c.title}\n{c.workspace_path}")
            lw.addItem(item)
        lw.setCurrentRow(0)
        lay.addWidget(lw, 1)

        row = QHBoxLayout()
        imp_all_b = QPushButton(tr("Перенести все чаты и папки"))
        imp_all_b.setCursor(Qt.PointingHandCursor)

        def _do_import_all():
            dlg.accept()

            async def _run_all():
                count = await sync_all_antigravity_chats(self.db, config=self.config, limit=25)
                await self.reload_chats()
                rows = await self.db.list_conversations()
                if rows:
                    await self.open_chat(rows[0][0])
                self.status_badge.setText(tr("Перенесено чатов из Antigravity: %d") % count)

            asyncio.create_task(_run_all())

        imp_all_b.clicked.connect(_do_import_all)
        row.addWidget(imp_all_b)
        row.addStretch(1)
        cancel_b = QPushButton(tr("Отмена"))
        cancel_b.clicked.connect(dlg.reject)
        row.addWidget(cancel_b)
        imp_b = QPushButton(tr("Перенести в RenikAI"))
        imp_b.setObjectName("primary")

        def _do_import():
            cur = lw.currentItem()
            if cur is None:
                return
            conv_id = str(cur.data(Qt.UserRole) or "")
            dlg.accept()

            async def _run():
                cid = await import_antigravity_chat(conv_id, self.db, config=self.config)
                if cid is not None:
                    await self.reload_chats()
                    await self.open_chat(cid)
                    self.status_badge.setText(tr("Чат перенесён из Antigravity"))

            asyncio.create_task(_run())

        imp_b.clicked.connect(_do_import)
        lw.itemDoubleClicked.connect(lambda _it: _do_import())
        row.addWidget(imp_b)
        lay.addLayout(row)
        dlg.exec()

    async def new_chat(self):
        self._detach_active_stream()
        self.cid = await self.db.new_conversation()
        self._chat_access_level = None
        self._sync_access_box(self._access_level_for_chat())
        self.ensure_chat_tab(self.cid, "Новый чат")
        self.chat.show_welcome()
        self.clear_attachments()
        self.update_context_usage(messages_tokens=0)
        await self.fire_hooks("session_start", {"chat_id": self.cid})
        await self.reload_chats()
        anim.swap_page(self.workspace_stack, self.chat_page, anim.FAST, self.config)
        self.input.setFocus()

    def _sync_hook_workspace(self):
        """Подтянуть рабочую папку к хукам перед запуском."""
        runner = getattr(self, "hook_runner", None)
        if runner is not None:
            runner.workspace = str(self.config.get("workspace", "") or "")
        return runner

    async def fire_hooks(self, event, payload=None, tool_name=""):
        """Запустить хуки события.

        Хуки — вещь полезная, но не настолько, чтобы из-за них разговор не
        состоялся: сбой запуска становится строкой в журнале, а не исключением
        наружу. Иначе один кривой скрипт выглядел бы как «агент перестал
        работать», и искать причину было бы негде.
        """
        from core.tts import debug_log
        runner = self._sync_hook_workspace()
        if runner is None:
            return []
        try:
            results = await runner.run(event, payload, tool_name)
        except Exception as exc:                               # pragma: no cover
            debug_log("[hooks] %s: %s" % (event, exc))
            return []
        text = hooks.report(results)
        if text:
            debug_log("[hooks] " + text)
        return results

    def _schedule_stop_hooks(self, chat_id):
        """Запустить хуки остановки, не дожидаясь их.

        `await` внутри `finally` — ловушка: при отмене задачи он немедленно
        поднимает `CancelledError` и обрывает уборку состояния. Окно осталось
        бы в режиме «генерирую» навсегда — ровно то, от чего защищает
        `finally` ниже. Запуск без ожидания этого не может.
        """
        runner = self._sync_hook_workspace()
        if runner is None or not runner.has_any("stop"):
            return
        tasks = getattr(self, "_hook_tasks", None)
        if tasks is None:
            tasks = self._hook_tasks = set()
        task = asyncio.ensure_future(self.fire_hooks("stop", {"chat_id": chat_id}))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def _access_level_for_chat(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._access_level_for_chat()

    def _make_access_box(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._make_access_box()

    def _sync_access_box(self, level):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._sync_access_box(level)

    def _update_access_tooltip(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._update_access_tooltip()

    def _on_access_changed(self, _index):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._on_access_changed(_index)

    async def _persist_access_level(self, cid, level):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return await ctrl._persist_access_level(cid, level)

    def _detach_active_stream(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._detach_active_stream()

    def _reattach_active_stream(self, cid):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._reattach_active_stream(cid)

    async def load_chat(self, cid, select_tab=True):
        # The generation for the previous chat must not write into widgets
        # that are about to be destroyed.
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return await ctrl.load_chat(cid, select_tab)

    def ensure_chat_tab(self, cid, title=None):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.ensure_chat_tab(cid, title)

    def _install_tab_close_button(self, index):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._install_tab_close_button(index)

    def _close_tab_button(self, button):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._close_tab_button(button)

    @staticmethod
    def _short_tab_title(title):
        return ChatController._short_tab_title(title)

    def _refresh_chat_tab_titles(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._refresh_chat_tab_titles()

    def workspace_tab_changed(self, index):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.workspace_tab_changed(index)

    def workspace_tab_moved(self, _from, _to):
        # The tab bar stores logical page ids, so moving visual tabs needs no
        # corresponding reorder in the stacked widget.
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.workspace_tab_moved(_from, _to)

    def close_workspace_tab(self, index):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.close_workspace_tab(index)

    def _sync_workspace_tabbar(self):
        row = getattr(self, "workspace_tabbar_row", None)
        tabs = getattr(self, "workspace_tabs", None)
        if row is not None and tabs is not None:
            row.setVisible(tabs.count() > 1)

    async def check_updates(self, silent=False):
        if getattr(self, "_update_busy", False):
            return
        now = int(time.time())
        last = int(self.config.get("last_update_check", 0) or 0)
        if silent and now - last < 2 * 60 * 60:
            return
        self._update_busy = True
        manager = locked_update_manager(self.config)
        progress = None
        try:
            info = await manager.check()
            self.config.set("last_update_check", int(time.time()))
            if not info:
                if not silent:
                    QMessageBox.information(
                        self, tr("Обновления RenikAI"),
                        tr("Установлена актуальная версия %s.") % __version__)
                return
            ver = str(info["version"])
            notes = info.get("notes", "").strip()
            cached = manager.cached_update_path(info)

            if silent:
                if not self.config.get("auto_download_updates", True) and cached is None:
                    return
                path = cached or await manager.download(info)
                self._staged_update_path = path
                self._staged_update_info = info
                if getattr(self, "status_badge", None) is not None:
                    self.status_badge.setText(tr("Обновление %s готово к установке") % ver)
                # Если модель сейчас отвечает или открыт голосовой режим — не перебиваем окном.
                voice_overlay = getattr(self, "_voice_mode_overlay", None)
                in_voice = bool(voice_overlay is not None and voice_overlay.isVisible())
                if self.generation is not None or in_voice:
                    self.show_toast(
                        tr("Обновление %s загружено — установится по вашему подтверждению") % ver,
                        "info",
                    )
                    return
                if getattr(self, "_prompted_update_version", "") == ver:
                    return
                self._prompted_update_version = ver
                notes_block = ("\n\n" + notes[:1800]) if notes else ""
                text = tr(
                    "Обновление %s уже загружено и проверено.\nТекущая версия: %s%s\n\nУстановить и перезапустить RenikAI сейчас?"
                ) % (ver, __version__, notes_block)
                answer = QMessageBox.question(
                    self, tr("Обновление RenikAI"), text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
                )
                if answer == QMessageBox.Yes:
                    self.install_update_path(path, confirmed=True)
                else:
                    self.show_toast(tr("Обновление %s готово — откройте настройки для установки") % ver, "info")
                return

            if cached is not None:
                notes_block = ("\n\n" + notes[:1800]) if notes else ""
                text = tr(
                    "Обновление %s уже загружено и проверено.\nТекущая версия: %s%s\n\nУстановить и перезапустить RenikAI сейчас?"
                ) % (ver, __version__, notes_block)
                answer = QMessageBox.question(
                    self, tr("Обновление RenikAI"), text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
                )
                if answer == QMessageBox.Yes:
                    self.install_update_path(cached, confirmed=True)
                return

            text = tr("Доступна RenikAI %s\nТекущая версия: %s") % (ver, __version__)
            if notes:
                text += "\n\n" + notes[:1800]
            text += tr("\n\nСкачать и установить обновление?")
            answer = QMessageBox.question(self, tr("Обновление RenikAI"), text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer != QMessageBox.Yes:
                return
            progress = QProgressDialog(tr("Загрузка обновления…"), tr("Отмена"), 0, 100, self)
            progress.setWindowTitle("RenikAI Update")
            progress.setWindowModality(Qt.WindowModal)
            progress.setMinimumDuration(0)

            def update_progress(done, total):
                if progress.wasCanceled():
                    raise RuntimeError("Загрузка обновления отменена")
                progress.setValue(min(100, int(done * 100 / total)) if total else 0)

            path = await manager.download(info, update_progress)
            progress.setValue(100)
            progress.close()
            self._staged_update_path = path
            self._staged_update_info = info
            self.install_update_path(path, confirmed=True)
        except UpdateAuthError:
            if not silent:
                QMessageBox.information(
                    self,
                    tr("Обновления RenikAI"),
                    tr("Войдите в RenikAI Cloud в разделе Telegram, чтобы проверять и загружать онлайн-обновления."),
                )
        except Exception as exc:
            if progress:
                progress.close()
            if not silent:
                QMessageBox.warning(self, tr("Обновления RenikAI"), str(exc))
        finally:
            self._update_busy = False

    def install_update_path(self, path, confirmed=False):
        import sys
        path = Path(path)
        suffix = path.suffix.lower()
        # Только установщик. Раньше zip-ветка распаковывала выбранный архив прямо
        # в папку программы, ничего не проверяя: ни подпись, ни источник. То есть
        # любой файл, выданный за обновление, мог подменить код приложения.
        # Канал обновлений публикует .exe — его и принимаем.
        if suffix == ".zip":
            QMessageBox.warning(
                self,
                tr("Обновления RenikAI"),
                tr("Архивы .zip больше не устанавливаются: их содержимое нечем проверить. "
                   "Скачайте установщик .exe из канала обновлений."),
            )
            return
        if not path.is_file() or suffix != ".exe":
            QMessageBox.warning(self, tr("Обновления RenikAI"), tr("Выбранный установщик не найден или имеет неверный формат."))
            return
        if not confirmed:
            answer = QMessageBox.question(
                self, tr("Установить обновление"),
                tr("Запустить установщик?\n\n%s") % path,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer != QMessageBox.Yes:
                return
        ok = QProcess.startDetached(str(path), ["/SP-", "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"])
        if isinstance(ok, tuple):
            ok = ok[0]
        if not ok:
            QMessageBox.warning(self, tr("Обновление RenikAI"), tr("Windows не удалось запустить установщик."))
            return
        QApplication.quit()

    def provider_changed(self, name):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.provider_changed(name)

    # --- Quick switcher (provider / model) ---------------------------------

    def _recent_models(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._recent_models()

    def _push_recent_model(self, provider_name, model_name):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._push_recent_model(provider_name, model_name)

    def _set_core_state(self, state):
        """Состояние объёмного ядра за чатом.

        Ядро может отсутствовать (сборка без него), поэтому спрашиваем
        ``getattr``, а не верим в атрибут.
        """
        field = getattr(self, "core_field", None)
        if field is not None:
            field.set_state(state)

    def _reset_generation_chrome(self):
        """Restore the send button, hide the letterbox, return to idle look."""
        if hasattr(self, "send"):
            self.send.setIcon(icon("send"))
            if hasattr(self.send, "set_stop"):
                self.send.set_stop(False)
            self.send.setToolTip(tr("Отправить"))
        if hasattr(self, "letterbox") and self.letterbox is not None:
            self.letterbox.set_active(False)
        self._set_core_state(STATE_IDLE)
        if hasattr(self, "task_status_pill") and self.task_status_pill is not None:
            self.task_status_pill.setText(tr("Готов к работе"))
            self.fit_button_text(self.task_status_pill, pad=34)
        if hasattr(self, "tasks_progress_pill") and self.tasks_progress_pill is not None:
            self.tasks_progress_pill.hide()
        if hasattr(self, "active_workers_pill") and self.active_workers_pill is not None:
            self.active_workers_pill.hide()
        if hasattr(self, "input") and self.input is not None:
            self.input.setPlaceholderText(COMPOSER_PLACEHOLDER)
        # Автоматическая отправка следующего сообщения из очереди
        if getattr(self, "queued_messages", None):
            next_msg = self.queued_messages.pop(0)
            self.update_queue_banner()
            QTimer.singleShot(150, self, lambda: self.start_generation(next_msg["text"], next_msg.get("files")))

    def _refresh_provider_label(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._refresh_provider_label()

    def _refresh_model_label(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._refresh_model_label()

    def open_provider_switcher(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_provider_switcher()

    def open_model_matrix(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_model_matrix()

    def _models_for_provider(self, name):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._models_for_provider(name)

    async def _warm_models_for(self, picker, name):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return await ctrl._warm_models_for(picker, name)

    def _apply_model_matrix(self, provider, model):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._apply_model_matrix(provider, model)

    def _on_provider_picked(self, name):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._on_provider_picked(name)

    def open_model_switcher(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_model_switcher()

    def _focus_chat_search(self):
        if getattr(self, 'glass_nav', None) is not None:
            if getattr(self, '_zen_mode', False):
                self.toggle_zen_mode(False)
            self.glass_nav.open_messages(focus=True)
            return
        if hasattr(self, "search") and self.search is not None:
            self.search.setFocus()
            self.search.selectAll()

    def toggle_chat_find(self):
        bar = getattr(self, "chat_find_bar", None)
        if bar is None:
            return self._focus_chat_search()
        if bar.isVisible() and bar.query_edit.hasFocus():
            bar.dismiss()
        else:
            bar.open_find()

    def show_toast(self, message: str, kind: str = "ok"):
        toast = getattr(self, "obsidian_toast", None)
        if toast is not None:
            toast.popup(message, kind=kind)

    def _update_prompt_stats(self):
        lbl = getattr(self, "prompt_stats_lbl", None)
        inp = getattr(self, "input", None)
        if lbl is None or inp is None:
            return
        txt = inp.toPlainText().strip()
        if not txt:
            lbl.hide()
            return
        words = len(txt.split())
        toks = max(1, (len(txt) + 3) // 4)
        lbl.setText(f"{words} w · ~{toks} tok")
        lbl.show()

    def _on_model_picked(self, name):
        # ``name`` may be either a plain model or a "model  ·  provider"
        # string from the recents row.
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._on_model_picked(name)

    def cycle_provider(self, direction: int = 1):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.cycle_provider(direction)

    def cycle_model(self, direction: int = 1):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.cycle_model(direction)

    async def refresh_models(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return await ctrl.refresh_models()

    def cycle_theme(self):
        """Переключить оформление интерфейса по кругу."""
        themes = ["renikai", "opencode", "standard_dark", "light"]
        current = str(self.config.get("theme", "renikai") or "renikai")
        nxt = themes[(themes.index(current) + 1) % len(themes)] if current in themes else themes[0]
        self.config.set("theme", nxt)
        self.apply_theme()

    def open_command_palette(self):
        from .command_palette import CommandPalette
        if not hasattr(self, "_cmd_palette") or self._cmd_palette is None:
            accent = self.config.get("accent", "neon")
            self._cmd_palette = CommandPalette(
                parent=self, config=self.config, accent=accent,
            )
        self._cmd_palette.show_centered()

    def open_effort_popover(self):
        """Open the Enigma Liquid Glass Effort / Reasoning slider popover (Ctrl+T)."""
        if not hasattr(self, "_effort_popover") or self._effort_popover is None:
            from .effort_popover import EffortPopover
            self._effort_popover = EffortPopover(self.config, self)
            self._effort_popover.levelChanged.connect(self._on_effort_popover_changed)
        if self._effort_popover.isVisible():
            self._effort_popover.cycle_next()
            return
        target = getattr(self, "thinking_chip", None) or getattr(self, "model_chip", None)
        self._effort_popover.set_level(self.config.get("thinking_level", "normal"))
        self._effort_popover.show_above_widget(target)

    def _on_effort_popover_changed(self, level: str):
        index = self.thinking.findData(level)
        if index >= 0:
            self.thinking.setCurrentIndex(index)
        self._refresh_chips()
        try:
            from core import ui_sounds
            ui_sounds.play("click", self.config)
        except Exception:
            pass

    def update_context_usage(self, messages_tokens: Optional[int] = None):
        """Оновлення динамічного підрахунку токенів контекстного вікна."""
        if not hasattr(self, "context_status_pill") or self.context_status_pill is None:
            return

        from .context_popover import calculate_context_breakdown

        # 1. Поточна вибрана модель
        model_name = ""
        if hasattr(self, "model_combo") and self.model_combo:
            model_name = self.model_combo.currentText()
        if not model_name and hasattr(self, "config") and self.config:
            model_name = str(self.config.get("model", "") or "")

        # 2. Оцінка токенів повідомлень активного чату
        if messages_tokens is None:
            messages_tokens = getattr(self, "_active_chat_tokens", 0)
        else:
            self._active_chat_tokens = int(messages_tokens)

        # 3. Системний промпт та активні скіли
        sys_prompt = ""
        skills_txt = ""
        if hasattr(self, "agent_ctrl") and self.agent_ctrl:
            try:
                sys_prompt = self.agent_ctrl.current_system_prompt()
            except Exception:
                pass
        if hasattr(self, "skill_manager") and self.skill_manager:
            try:
                skills_txt = self.skill_manager.active_prompt()
            except Exception:
                pass

        data = calculate_context_breakdown(
            messages_tokens=messages_tokens,
            model_name=model_name,
            system_prompt_text=sys_prompt,
            skills_text=skills_txt,
        )
        self._last_context_data = data

        title_str = tr("Окно контекста")
        pct = float(data.get("percentage", 0.0) or 0.0)
        try:
            self.context_status_pill.setIcon(self._build_context_ring_icon(pct))
            self.context_status_pill.setIconSize(QSize(14, 14))
            self.context_status_pill.setText(f" {data['pill_text']}")
        except Exception:
            self.context_status_pill.setText(f"{title_str} {data['pill_text']}")
        self.context_status_pill.setToolTip(f"{title_str}: {data['pill_text']}")
        self.fit_button_text(self.context_status_pill, pad=30)

        if hasattr(self, "_context_popover") and self._context_popover and self._context_popover.isVisible():
            self._context_popover.update_stats(
                data["used_tokens"], data["max_tokens"], segments=data["segments"]
            )

    @staticmethod
    def _build_context_ring_icon(pct: float) -> QIcon:
        pm = QPixmap(16, 16)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(255, 255, 255, 42), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(QRectF(2.5, 2.5, 11.0, 11.0))
        fill_col = QColor("#ef4444" if pct >= 85 else ("#f59e0b" if pct >= 60 else "#38bdf8"))
        p.setPen(QPen(fill_col, 2.2, Qt.SolidLine, Qt.RoundCap))
        span = int(round(-max(4.0, min(100.0, pct)) * 3.6 * 16))
        p.drawArc(QRectF(2.5, 2.5, 11.0, 11.0), 90 * 16, span)
        p.end()
        return QIcon(pm)

    def open_context_popover(self):
        """Открыть карточку использования контекста (Zcode context windows)."""
        ui_sounds.play("click", self.config)
        from .context_popover import ContextPopover
        if not hasattr(self, "_context_popover") or self._context_popover is None:
            self._context_popover = ContextPopover(self, config=self.config)

        self.update_context_usage()
        if hasattr(self, "_last_context_data") and self._last_context_data:
            d = self._last_context_data
            self._context_popover.update_stats(
                d["used_tokens"], d["max_tokens"], segments=d["segments"]
            )

        pill = getattr(self, "context_status_pill", None)
        if pill is not None:
            self._context_popover.show_at(pill)

    def open_agent_status_popover(self):
        """Открыть карточку статуса готовности агента (Zcode agent readiness pill)."""
        ui_sounds.play("click", self.config)
        from .agent_status_popover import AgentStatusPopover
        if not hasattr(self, "_agent_status_popover") or self._agent_status_popover is None:
            self._agent_status_popover = AgentStatusPopover(self, config=self.config)
        pill = getattr(self, "task_status_pill", None)
        if pill is not None:
            self._agent_status_popover.show_at(pill)

    def _nav_history_back(self):
        idx = self.chats.currentRow()
        if idx > 0:
            self.chats.setCurrentRow(idx - 1)
            item = self.chats.currentItem()
            if item:
                asyncio.create_task(self.load_chat(item.data(Qt.UserRole)))

    def _nav_history_fwd(self):
        idx = self.chats.currentRow()
        if idx < self.chats.count() - 1:
            self.chats.setCurrentRow(idx + 1)
            item = self.chats.currentItem()
            if item:
                asyncio.create_task(self.load_chat(item.data(Qt.UserRole)))

    def _on_edit_user_message(self, text: str):
        """Load text from a previous message into composer for quick editing."""
        if text and hasattr(self, "input"):
            self.input.setText(text)
            self.input.setFocus()
            cursor = self.input.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.input.setTextCursor(cursor)

    def open_settings(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_settings()

    def _settings_finished(self, result):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._settings_finished(result)

    def open_remote_control(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_remote_control()

    def _remote_closed(self, _result):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._remote_closed(_result)

    async def _remote_send(self, text):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._remote_send(text)

    def bot_answer(self, text, timeout=180.0):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.bot_answer(text, timeout)

    async def _remote_history(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._remote_history()

    async def _openai_chat_completion(self, messages, model="", temperature=0.7):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        async for item in ctrl._openai_chat_completion(messages, model, temperature):
            yield item

    def open_sandbox_panel(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_sandbox_panel()

    def open_keybindings(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_keybindings()

    def _on_keybindings_saved(self, result):
        # Re-apply the user's bindings to the live shortcut controller.
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._on_keybindings_saved(result)

    def toggle_toolbar(self):
        if hasattr(self, "toolbar") and self.toolbar is not None:
            visible = not self.toolbar.isVisible()
            self.toolbar.setVisible(visible)
            self.config.set("show_top_toolbar", visible)

    def set_extended_mode(self, enabled: bool, animate: bool = True):
        """Toggle compact IISHKO-style UI vs full extended cockpit with smooth animation."""
        on = bool(enabled)
        try:
            self.config.set("extended_mode", on)
        except Exception:
            pass
        widgets = list(getattr(self, "_extended_widgets", []) or [])
        if hasattr(self, "toolbar") and self.toolbar is not None and not self.config.get("show_top_toolbar", False):
            self.toolbar.setVisible(on)
        for anim in getattr(self, "_extended_anims", []):
            try:
                anim.stop()
            except Exception:
                pass
        self._extended_anims = []
        if not animate:
            for w in widgets:
                try:
                    w.setVisible(on)
                except Exception:
                    pass
            return
        from PySide6.QtCore import QEasingCurve, QPropertyAnimation
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        for w in widgets:
            try:
                eff = w.graphicsEffect()
                if not isinstance(eff, QGraphicsOpacityEffect):
                    eff = QGraphicsOpacityEffect(w)
                    w.setGraphicsEffect(eff)
                if on:
                    eff.setOpacity(0.0)
                    w.setVisible(True)
                    anim = QPropertyAnimation(eff, b"opacity", w)
                    anim.setDuration(180)
                    anim.setStartValue(0.0)
                    anim.setEndValue(1.0)
                    anim.setEasingCurve(QEasingCurve.OutCubic)
                    anim.start()
                    self._extended_anims.append(anim)
                else:
                    anim = QPropertyAnimation(eff, b"opacity", w)
                    anim.setDuration(140)
                    anim.setStartValue(eff.opacity())
                    anim.setEndValue(0.0)
                    anim.setEasingCurve(QEasingCurve.InCubic)
                    anim.finished.connect(lambda _w=w: _w.setVisible(False))
                    anim.start()
                    self._extended_anims.append(anim)
            except Exception:
                w.setVisible(on)

    def _on_sidebar_splitter_moved(self, pos, index):
        """Запомнить новую ширину панели.

        Индекс здесь — номер **ручки**, а не панели: у сплиттера
        ``[сайдбар, чат, правая панель]`` ручка 0 отделяет сайдбар, ручка 1 —
        правую панель. Раньше стояли 1 и 2, то есть на единицу больше: ширина
        сайдбара не сохранялась вовсе, а перетаскивание правой ручки молча
        записывало в ``sidebar_width`` расстояние до неё, и после перезапуска
        сайдбар занимал пол-окна.
        """
        if index == 0 and hasattr(self, "sidebar") and not self.sidebar.isHidden() and pos >= 140:
            self.config.set("sidebar_width", pos)
        elif index == 1 and hasattr(self, "right_panel") and not self.right_panel.isHidden():
            total = self.main_splitter.width() or 1080
            r_w = total - pos
            if r_w >= 200:
                self.config.set("right_panel_width", r_w)

    def toggle_sidebar(self, visible=None):
        if not hasattr(self, "sidebar"):
            return
        if getattr(self, '_zen_mode', False):
            self.toggle_zen_mode(False)
            if visible is None:
                return
        if visible is None:
            visible = self.glass_nav.compact
        self.glass_nav.set_expanded(bool(visible))
        self.config.set("sidebar_collapsed", not visible)
        if hasattr(self, "title_bar") and hasattr(self.title_bar, "sidebar_toggle_btn"):
            self.title_bar.sidebar_toggle_btn.setChecked(bool(visible))
        ui_sounds.play("click", self.config)

    def toggle_right_panel(self, visible=None):
        if not hasattr(self, "right_panel"):
            return
        if visible is None:
            visible = self.right_panel.isHidden()
        self.right_panel.setVisible(bool(visible))
        self.config.set("right_panel_visible", bool(visible))
        if hasattr(self, "title_bar") and hasattr(self.title_bar, "right_panel_toggle_btn"):
            self.title_bar.right_panel_toggle_btn.setChecked(bool(visible))
        if visible:
            saved_r = int(self.config.get("right_panel_width", 380) or 380)
            saved_r = max(260, min(650, saved_r))
            total = self.main_splitter.width() or 1080
            left_w = self.sidebar.width() if (hasattr(self, "sidebar") and not self.sidebar.isHidden()) else 0
            self.main_splitter.setSizes([left_w, max(400, total - left_w - saved_r), saved_r])
        ui_sounds.play("click", self.config)

    def _on_right_panel_closed(self):
        if hasattr(self, "title_bar") and hasattr(self.title_bar, "right_panel_toggle_btn"):
            self.title_bar.right_panel_toggle_btn.setChecked(False)

    def _insert_file_mention(self, rel_path: str):
        clean = str(rel_path or "").strip()
        if not clean or not hasattr(self, "input"):
            return
        cur_txt = self.input.toPlainText()
        sep = "" if (not cur_txt or cur_txt.endswith((" ", "\n"))) else " "
        self.input.setPlainText(cur_txt + f"{sep}@{clean} ")
        cur = self.input.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        self.input.setTextCursor(cur)
        self.input.setFocus()
        self.show_toast(tr("Добавлен файл: @%s") % clean, "info")

    def _sync_chat_pins(self):
        hdr = getattr(self, "chat_header_bar", None)
        chat = getattr(self, "chat", None)
        if hdr is not None and chat is not None and hasattr(hdr, "set_pin_count"):
            hdr.set_pin_count(len(chat.pinned_bubbles()))

    def _open_pins_menu(self):
        chat = getattr(self, "chat", None)
        hdr = getattr(self, "chat_header_bar", None)
        if chat is None or hdr is None:
            return
        pinned = chat.pinned_bubbles()
        if not pinned:
            self.show_toast(tr("В этом чате пока нет закладок"), "info")
            return
        from . import menu_kit
        menu = menu_kit.build(QMenu(self), self.config)
        menu_kit.section(menu, tr("Закладки"))
        for b in pinned:
            snippet = " ".join(str(getattr(b, "_plain", "") or "").split())
            if len(snippet) > 46:
                snippet = snippet[:43] + "..."
            act = menu_kit.item(menu, snippet or tr("Сообщение"), "pin")
            act.triggered.connect(lambda _c=False, target=b: chat.scroll_to_bubble(target))
        pos = hdr.pins_btn.mapToGlobal(QPoint(0, hdr.pins_btn.height() + 4))
        menu.exec(pos)

    def _enhance_prompt(self):
        if not hasattr(self, "input") or self.input is None:
            return
        mods = QApplication.keyboardModifiers()
        if (mods & Qt.ShiftModifier) and getattr(self, "_last_prompt_draft", ""):
            self.input.setPlainText(self._last_prompt_draft)
            self._last_prompt_draft = ""
            self.show_toast(tr("Черновик восстановлен"), "info")
            return
        raw = self.input.toPlainText().strip()
        if not raw:
            presets = (
                tr("Проведи аудит архитектуры модуля: узкие места, дублирование и план улучшений.\n\n"),
                tr("Найди корневую причину ошибки, предложи минимальный фикс и юнит-тест:\n\n"),
                tr("Оптимизируй производительность и отзывчивость интерфейса без поломки поведения:\n\n"),
                tr("Разбей фичу на понятные этапы реализации с критериями готовности:\n\n"),
            )
            idx = int(getattr(self, "_preset_cycle_idx", 0)) % len(presets)
            self._preset_cycle_idx = idx + 1
            self.input.setPlainText(presets[idx])
            cur = self.input.textCursor()
            cur.movePosition(QTextCursor.MoveOperation.End)
            self.input.setTextCursor(cur)
            self.input.setFocus()
            return
        self._last_prompt_draft = raw
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._enhance_prompt_async(raw))
        except RuntimeError:
            from core.ai_intelligence import format_prompt_offline
            style = str(self.config.get("prompt_upgrader_style", "structured") or "structured")
            self.input.setPlainText(format_prompt_offline(raw, style))
            self.show_toast(tr("Запрос улучшен"), "ok")

    async def _enhance_prompt_async(self, raw_text: str):
        from core.ai_intelligence import (
            build_personalized_prompt,
            format_prompt_offline,
            upgrade_prompt_with_provider,
        )
        style = str(self.config.get("prompt_upgrader_style", "structured") or "structured")
        src = str(self.config.get("prompt_upgrader_source", "active") or "active").strip()
        custom_model = str(self.config.get("prompt_upgrader_model", "") or "").strip()

        if src and src != "active":
            p_name = src
            m_name = custom_model or configured_model(p_name, self.config)
        else:
            p_name = self.provider_combo.currentText()
            m_name = self.model_combo.currentText().strip() or configured_model(p_name, self.config)

        if hasattr(self, "enhance_btn"):
            self.enhance_btn.setEnabled(False)
            self.enhance_btn.setText(tr("Апгрейд..."))
        try:
            persona = build_personalized_prompt(self.config, getattr(self, "memory", None), raw_text)
            upgraded = ""
            try:
                prov = create_provider(p_name, self.config, translate=tr)
                upgraded = await upgrade_prompt_with_provider(
                    prov, m_name, raw_text, style=style, persona_hint=persona
                )
            except Exception:
                upgraded = format_prompt_offline(raw_text, style)
            if upgraded and hasattr(self, "input") and self.input is not None:
                self.input.setPlainText(upgraded)
                cur = self.input.textCursor()
                cur.movePosition(QTextCursor.MoveOperation.End)
                self.input.setTextCursor(cur)
                self.input.setFocus()
                self.show_toast(tr("Промпт улучшен (Shift+клик вернёт черновик)"), "ok")
        finally:
            if hasattr(self, "enhance_btn"):
                self.enhance_btn.setEnabled(True)
                self.enhance_btn.setText(tr("Улучшить"))

    def _trigger_slash_menu(self):
        if not hasattr(self, "input") or self.input is None:
            return
        cur_txt = self.input.toPlainText()
        if not cur_txt.endswith("/"):
            self.input.setPlainText("/" if not cur_txt.strip() else cur_txt.rstrip() + "\n/")
        cur = self.input.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        self.input.setTextCursor(cur)
        self.input.setFocus()
        self.input._notify_completer()

    def toggle_zen_mode(self, active=None):
        """Свернуть боковые панели и сфокусироваться на диалоге (Ctrl+Shift+Z)."""
        want = (not getattr(self, "_zen_mode", False)) if active is None else bool(active)
        self._zen_mode = want
        sb = getattr(self, "sidebar", None)
        rp = getattr(self, "right_panel", None)
        if want:
            self._pre_zen_sidebar = sb is not None and not sb.isHidden()
            self._pre_zen_right = not rp.isHidden() if rp is not None else False
            if sb is not None:
                sb.hide()
            if rp is not None and not rp.isHidden():
                self.toggle_right_panel(False)
            self.show_toast(tr("Дзен-режим включён"), "info")
        else:
            if sb is not None and getattr(self, "_pre_zen_sidebar", True):
                sb.show()
            if getattr(self, "_pre_zen_right", False):
                self.toggle_right_panel(True)
            self.show_toast(tr("Обычный режим"), "ok")
        hdr = getattr(self, "chat_header_bar", None)
        if hdr is not None and hasattr(hdr, "zen_btn"):
            hdr.zen_btn.setChecked(want)

    def _save_code_block(self, code: str, lang: str = ""):
        ext_map = {
            "python": ".py", "py": ".py", "javascript": ".js", "js": ".js",
            "typescript": ".ts", "ts": ".ts", "html": ".html", "css": ".css",
            "json": ".json", "bash": ".sh", "sh": ".sh", "sql": ".sql",
            "yaml": ".yaml", "yml": ".yml", "md": ".md", "markdown": ".md",
        }
        ext = ext_map.get(str(lang or "").strip().lower(), ".txt")
        ws = str(self.config.get("workspace", "") or "") or "."
        seed = str(Path(ws) / f"snippet{ext}")
        path, _ = QFileDialog.getSaveFileName(self, tr("Сохранить код в файл"), seed)
        if not path:
            return
        try:
            Path(path).write_text(str(code or ""), encoding="utf-8")
            self.show_toast(tr("Код сохранён в файл: %s") % Path(path).name, "ok")
        except Exception as exc:
            self.show_toast(str(exc), "error")

    def _branch_from_bubble(self, bubble):
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._branch_from_bubble_async(bubble))
        except RuntimeError:
            pass

    async def _branch_from_bubble_async(self, bubble):
        chat = getattr(self, "chat", None)
        if chat is None or not hasattr(chat, "bubbles") or not hasattr(self, "db"):
            return
        collected = []
        for b in chat.bubbles:
            collected.append((getattr(b, "role", "assistant"), str(getattr(b, "_plain", "") or "")))
            if b is bubble:
                break
        if not collected:
            return
        base_title = str(getattr(self, "chat_title", "") or tr("Новый чат")).strip()
        fork_title = (base_title[:38] + " · " + tr("ветка")) if len(base_title) > 38 else (base_title + " · " + tr("ветка"))
        cid = await self.db.new_conversation(fork_title)
        for role, txt in collected:
            await self.db.add_message(cid, role, txt)
        await self.load_chat(cid)
        self.show_toast(tr("Ветка диалога создана"), "ok")

    def _undo_to_bubble(self, bubble):
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._undo_to_bubble_async(bubble))
        except RuntimeError:
            pass

    async def _undo_to_bubble_async(self, bubble):
        chat = getattr(self, "chat", None)
        if chat is None or not hasattr(chat, "bubbles"):
            return
        bubbles = list(chat.bubbles)
        local_idx = next((i for i, b in enumerate(bubbles) if b is bubble), -1)
        if local_idx < 0:
            return
        if getattr(self, "generation", None):
            try:
                self.cancel_generation()
            except Exception:
                pass
        prompt_text = str(getattr(bubble, "_plain", "") or "")
        restored_files = []
        if getattr(self, "cid", None) and hasattr(self, "db") and hasattr(self.db, "rewind_to_index"):
            try:
                recs = await self.db.message_records(self.cid)
                offset = max(0, len(recs) - len(bubbles))
                removed = await self.db.rewind_to_index(self.cid, offset + local_idx)
                cutoff = str(removed[0].get("created_at", "") or "") if removed else ""
                ws = str(self.config.get("workspace", "") or "") if hasattr(self, "config") and self.config else ""
                if cutoff and ws:
                    from core.file_tools import undo_workspace_since
                    restored_files = undo_workspace_since(ws, cutoff)
            except Exception as exc:
                self.show_toast(str(exc), "error")
                return

        chat.truncate_from_bubble(bubble)
        if not chat.bubbles:
            chat.show_welcome()
        self._on_edit_user_message(prompt_text)
        try:
            await self.reload_chats()
        except Exception:
            pass
        try:
            self.update_context_usage(messages_tokens=0)
        except Exception:
            pass
        if restored_files:
            self.show_toast(tr("Откатили диалог и восстановили файлов: %d") % len(restored_files), "ok")
        else:
            self.show_toast(tr("Откатили диалог к выбранному сообщению"), "ok")

    async def _iter_stream_safe(self, stream_iter):
        try:
            async for event in stream_iter:
                yield event
        except Exception as exc:
            from core.ai_intelligence import is_limit_error
            if is_limit_error(exc):
                yield ("error", str(exc))
            else:
                raise

    async def _try_model_failover(self, err_msg: str, tried_routes: list, stream):
        """Switch automatically or ask user for another model on quota / 429 limit errors."""
        from core.ai_intelligence import failover_candidates, is_limit_error
        mode = str(self.config.get("model_failover_mode", "auto") or "auto").strip().lower()
        if mode == "off" or not is_limit_error(err_msg):
            return None
        candidates = failover_candidates(self.config, exclude=tried_routes)
        if not candidates:
            return None
        picked = None
        if mode == "ask" and stream is not None and hasattr(stream, "ask_questions"):
            opts = [f"{c['provider']} · {c['model']}" for c in candidates[:4]]
            stream.set_phase(tr("Лимит модели — выберите замену"))
            ans = await stream.ask_questions([
                {
                    "question": tr("Лимит модели исчерпан (%s). На какую переключиться?") % str(err_msg)[:64],
                    "options": opts,
                    "multi_select": False,
                }
            ])
            chosen = ""
            for a in (ans.get("answers") or []):
                sel = a.get("selected") or []
                if sel:
                    chosen = str(sel[0])
                    break
            if chosen and "·" in chosen:
                p_sel, m_sel = [x.strip() for x in chosen.split("·", 1)]
                picked = {"provider": p_sel, "model": m_sel}
            elif ans.get("skipped"):
                return None
        if picked is None:
            picked = candidates[0]
        try:
            new_prov = picked["provider"]
            new_model = picked["model"]
            next_provider = create_provider(new_prov, self.config, translate=tr)
            stream.log(tr("Лимит исчерпан -> переключение на %s · %s") % (new_prov, new_model))
            stream.set_phase(tr("Продолжаю на %s") % new_model)
            return next_provider, new_prov, new_model, f"{new_prov} · {new_model}"
        except Exception:
            return None

    def open_url_in_panel(self, url: str):
        if hasattr(self, "right_panel"):
            self.right_panel.load_url(url)
            self.toggle_right_panel(True)

    def open_image_in_panel(self, path: str):
        if hasattr(self, "right_panel"):
            self.right_panel.show_image(path)
            self.toggle_right_panel(True)

    def open_jarvis_hub(self):
        page = self.open_workspace_page("jarvis_hub")
        if hasattr(self, "core_field") and self.core_field is not None:
            try:
                self.core_field.trigger_impulse(0.85)
            except Exception:
                pass
        return page

    def build_activity_rail(self):
        """Узкая вертикальная панель быстрого доступа в стиле Obsidian Studio."""
        rail = QFrame()
        rail.setObjectName("activityRail")
        rail.setFixedWidth(48)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(7, 12, 7, 10)
        lay.setSpacing(6)

        self._rail_buttons = {}
        self._rail_button_tips = []

        def _add_btn(key: str, icon_name: str, tip, callback, *, checkable: bool = True, text: str = ""):
            btn = QToolButton(rail)
            btn.setObjectName("railBtn")
            btn.setFixedSize(34, 34)
            btn.setCursor(Qt.PointingHandCursor)
            tip_fn = tip if callable(tip) else (lambda s=tip: str(s))
            btn.setToolTip(tip_fn())
            self._rail_button_tips.append((btn, tip_fn))
            btn.setCheckable(checkable)
            if icon_name:
                btn.setIcon(icon(icon_name))
                btn.setIconSize(QSize(16, 16))
            elif text:
                btn.setText(text)
            btn.clicked.connect(callback)
            lay.addWidget(btn)
            if checkable:
                self._rail_buttons[key] = btn
            return btn

        def _select(active_key: str):
            for k, b in self._rail_buttons.items():
                b.setChecked(k == active_key)

        self._select_rail_button = _select

        _add_btn("chat", "prompt", lambda: tr("Главная и диалоги"), lambda: (_select("chat"), self._activate_home_chat()))
        _add_btn("inbox", "info", lambda: tr("Входящие — сводка дня"), lambda: (_select("inbox"), self.open_workspace_page("inbox")))
        _add_btn("tasks", "tasks", lambda: tr("Задачи и канбан"), lambda: (_select("tasks"), self.open_workspace_page("tasks")))
        _add_btn("jarvis_hub", "visual", lambda: tr("Подключение программ и нейросеть") + " · Ctrl+Shift+J",
                 lambda: (_select("jarvis_hub"), self.open_jarvis_hub()))
        _add_btn("automation", "automation", lambda: tr("Автоматизации и сценарии"),
                 lambda: (_select("automation"), self.open_capabilities()))
        _add_btn("store", "programs", lambda: tr("Магазин плагинов и MCP"),
                 lambda: (_select("store"), self.open_workspace_page("store")))

        more_btn = _add_btn("more", "", lambda: tr("Дополнительные разделы"),
                            lambda: self._open_rail_more_menu(more_btn), checkable=False, text="···")

        lay.addStretch(1)

        _add_btn("connect", "link", lambda: tr("Подключения · Antigravity & Telegram") + " · Ctrl+Alt+C",
                 lambda: self.open_connect_studio(1), checkable=False)
        _add_btn("settings", "settings", lambda: tr("Настройки"),
                 lambda: self.open_settings(), checkable=False)

        _select("chat")
        return rail

    def _activate_home_chat(self):
        try:
            cid = getattr(self, "cid", None)
            if cid:
                self.ensure_chat_tab(cid)
            elif hasattr(self, "workspace_tabs") and self.workspace_tabs.count() > 0:
                self.workspace_tabs.setCurrentIndex(0)
        except Exception:
            pass

    def _open_rail_more_menu(self, anchor):
        from . import menu_kit
        menu = menu_kit.build(QMenu(anchor), self.config)
        menu_kit.section(menu, tr("Работа"))
        for key, label, ic in [
            ("projects", tr("Проекты"), "folder"),
            ("schedules", tr("Расписания"), "tasks"),
            ("webhooks", tr("Вебхуки"), "link"),
        ]:
            act = menu_kit.item(menu, label, ic)
            act.triggered.connect(lambda _=False, k=key: self.open_workspace_page(k))
        menu_kit.separator(menu)
        menu_kit.section(menu, tr("Система"))
        for key, label, ic in [
            ("remote", tr("Удалённый доступ"), "remote"),
            ("logs", tr("Логи системы"), "console"),
            ("help", tr("Справка"), "info"),
        ]:
            act = menu_kit.item(menu, label, ic)
            act.triggered.connect(lambda _=False, k=key: self.open_workspace_page(k))
        menu.popup(anchor.mapToGlobal(QPoint(anchor.width() + 4, 0)))

    def open_ide_env_menu(self, anchor=None):
        """Открывает компактное меню запуска проекта во внешней IDE и локальной среде."""
        from . import menu_kit
        from core.program_discovery import discover_programs, launch_program

        host = anchor or self
        menu = menu_kit.build(QMenu(host), self.config)
        ws = str(self.config.get("workspace", "") or "")

        menu_kit.section(menu, tr("Рабочее окружение"))

        act_ws = menu_kit.item(menu, tr("Открыть рабочую папку"), "folder")
        act_ws.triggered.connect(lambda: self._open_workspace_in_explorer())

        act_gw = menu_kit.item(menu, tr("Jarvis Hub и статус систем"), "globe")
        act_gw.triggered.connect(self.open_jarvis_hub)

        act_con = menu_kit.item(menu, tr("Подключения (Antigravity / Telegram)"), "link")
        act_con.triggered.connect(lambda: self.open_connect_studio(0))

        menu_kit.separator(menu)
        menu_kit.section(menu, tr("Открыть в IDE / приложении"))

        try:
            programs = discover_programs(self.config, probe_versions=False)
        except Exception:
            programs = []

        preferred = ("antigravity", "vscode", "cursor", "terminal")
        ordered = sorted(
            programs,
            key=lambda p: (0 if getattr(p, "program_id", "") in preferred else 1,
                           preferred.index(p.program_id) if getattr(p, "program_id", "") in preferred else 99,
                           str(getattr(p, "name", "") or "")),
        )
        added_ide = 0
        for prog in ordered:
            exe = str(getattr(prog, "executable", "") or "")
            if not getattr(prog, "installed", False) or not exe:
                continue
            label = tr("Открыть в %s") % str(getattr(prog, "name", "") or getattr(prog, "program_id", "IDE"))
            act = menu_kit.item(menu, label, "code")
            act.triggered.connect(lambda _=False, exe=exe, w=ws: launch_program(exe, w))
            added_ide += 1

        if added_ide == 0:
            act_scan = menu_kit.item(menu, tr("Найти Antigravity и IDE..."), "search")
            act_scan.triggered.connect(lambda: self.open_connect_studio(0))

        if anchor is not None:
            menu.adjustSize()
            gp = anchor.mapToGlobal(QPoint(anchor.width() - max(anchor.width(), menu.sizeHint().width()), anchor.height() + 4))
            menu.popup(gp)
        else:
            menu.popup(self.mapToGlobal(QPoint(self.width() - 260, 42)))
        return menu

    def _open_workspace_in_explorer(self):
        import os
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        ws = str(self.config.get("workspace", "") or "")
        if ws and os.path.isdir(ws):
            QDesktopServices.openUrl(QUrl.fromLocalFile(ws))
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.getcwd()))

    def _retry_last_prompt(self):
        """Повторно отправляет последнее пользовательское сообщение после ошибки или обрыва."""
        if self.generation:
            return
        last_text = ""
        chat = getattr(self, "chat", None)
        if chat is not None and hasattr(chat, "bubbles"):
            for bubble in reversed(chat.bubbles):
                if getattr(bubble, "role", "") == "user":
                    txt = str(getattr(bubble, "text", "") or "").strip()
                    if txt:
                        last_text = txt
                        break
        if not last_text:
            return
        self.start_generation(last_text, [])

    def _speak_bubble_text(self, text: str):
        clean = str(text or "").strip()
        if not clean:
            return
        speaker = getattr(self, "_reminder_speaker", None)
        if speaker is not None and hasattr(speaker, "speak"):
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(speaker.speak(clean))
            except RuntimeError:
                pass
        self.show_toast(tr("Озвучиваю ответ…"), "info")

    def _bump_daily_prompts(self):
        cfg = getattr(self, "config", None)
        if cfg is None or not hasattr(cfg, "get") or not hasattr(cfg, "set"):
            return
        try:
            today = time.strftime("%Y-%m-%d")
            prev_day = str(cfg.get("daily_stats_date", "") or "")
            count = int(cfg.get("daily_prompts_count", 0) or 0) if prev_day == today else 0
            cfg.set("daily_stats_date", today)
            cfg.set("daily_prompts_count", count + 1)
            if hasattr(cfg, "save"):
                cfg.save()
        except Exception:
            pass

    def open_connect_studio(self, initial_tab: int = 0):
        from .connect_wizard import ConnectDialog
        tab = 0 if isinstance(initial_tab, bool) else int(initial_tab or 0)
        dlg = getattr(self, "_connect_dialog", None)
        try:
            from shiboken6 import Shiboken
            valid = dlg is not None and Shiboken.isValid(dlg)
        except Exception:
            valid = dlg is not None
        if not valid:
            dlg = ConnectDialog(self.config, main_window=self, parent=self, initial_tab=tab)
            dlg.connectedChanged.connect(self._refresh_account_card)
            dlg.finished.connect(lambda _r=0: self._refresh_account_card())
            self._connect_dialog = dlg
        else:
            dlg.switch_step(tab)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def open_setup_chat(self, start_step: str = "name"):
        """Open the offline-first setup chat inside the workspace."""
        from .onboarding_chat import OnboardingChatWidget
        step = "name" if isinstance(start_step, bool) or not start_step else str(start_step)

        def _factory():
            w = OnboardingChatWidget(
                self.config,
                main_window=self,
                skill_manager=getattr(self, "skill_manager", None),
                extensions=getattr(self, "extension_manager", None) or getattr(self, "extensions", None),
                plugins=getattr(self, "plugin_manager", None) or getattr(self, "plugins", None),
                parent=self,
            )
            w.completed.connect(self._on_setup_chat_finished)
            w.skipped.connect(lambda: self._on_setup_chat_finished({}))
            w.openTelegramRequested.connect(lambda: self.open_connect_studio(1))
            if step and step != "name":
                w.go_step(step)
            return w

        page = self.open_internal_page("setup_chat", tr("Настройка"), _factory)
        if page is not None and step and getattr(getattr(page, "session", None), "step", None) != step:
            try:
                page.go_step(step)
            except Exception:
                pass
        return page

    def _on_setup_chat_finished(self, summary: dict = None):
        try:
            self._internal_page_finished("setup_chat", 1)
        except Exception:
            pass
        try:
            self.apply_theme()
        except Exception:
            pass
        try:
            self._refresh_account_card()
        except Exception:
            pass
        if summary and summary.get("key_saved"):
            try:
                self.refresh_models()
            except Exception:
                pass
        if summary:
            self.show_toast(tr("Настройка RenikAI завершена"), "ok")
        if hasattr(self, "workspace_stack") and hasattr(self, "chat_page"):
            try:
                anim.swap_page(self.workspace_stack, self.chat_page, anim.FAST, self.config)
            except Exception:
                pass

    def ram_optimize(self):
        from core import ram_manager, telemetry
        try:
            res = ram_manager.optimize()
        except Exception as exc:
            res = {"freed_mb": 0, "error": str(exc)}
        freed = float(res.get("freed_mb", 0) or 0)
        msg = tr("RAM оптимизирована: освобождено %d МБ") % int(round(freed))
        telemetry.activity_feed.record("ram_optimize", msg, status="ok")
        if hasattr(self, "core_field") and self.core_field is not None:
            try:
                self.core_field.trigger_impulse(1.0, "#10b981")
            except Exception:
                pass
        if hasattr(self, "chat") and self.chat is not None and hasattr(self.chat, "set_ready_status"):
            try:
                self.chat.set_ready_status(msg)
            except Exception:
                pass
        self.show_toast(msg, "ok")
        return msg

    def _refresh_account_card(self):
        if not hasattr(self, "_account_name_lbl") or not hasattr(self, "_account_sub_lbl"):
            return
        try:
            from shiboken6 import Shiboken
            if not (Shiboken.isValid(self._account_name_lbl) and Shiboken.isValid(self._account_sub_lbl)):
                return
        except Exception:
            pass
        base = getattr(self, "_account_base_name", "oreon_oreon66")
        is_owner = getattr(self, "_account_is_owner", True)
        try:
            from core.program_discovery import telegram_account_summary
            tg = telegram_account_summary(self.config)
        except Exception:
            tg = {"connected": False, "username": ""}
        tg_user = str(tg.get("username", "") or "").strip()
        tg_on = bool(tg.get("connected"))
        agy_on = bool(str(self.config.get("antigravity_cli_path", "") or "").strip())
        if tg_on and tg_user:
            self._account_name_lbl.setText(tg_user if tg_user.startswith("@") else f"@{tg_user}")
        else:
            self._account_name_lbl.setText(base)
        badges = [tr("Владелец")] if is_owner else [tr("Профиль")]
        if tg_on:
            badges.append("TG")
        elif agy_on:
            badges.append("AGY")
        self._account_sub_lbl.setText(" · ".join(badges))
        if getattr(self, 'glass_nav', None) is not None:
            self.glass_nav.sync_profile()
        if tg_on or agy_on:
            self._account_sub_lbl.setStyleSheet("font-size:11px;font-weight:600;color:#22c55e;")
        elif is_owner:
            self._account_sub_lbl.setStyleSheet("font-size:11px;font-weight:600;color:#60a5fa;")

    def _startup_discovery_check(self):
        import os
        import threading
        from core.program_discovery import discover_programs
        from core import telemetry

        def _worker():
            try:
                items = discover_programs(self.config, probe_versions=True)
                installed = [p for p in items if p.installed]
                agy = next((p for p in items if getattr(p, "program_id", "") == "antigravity"), None)
                telemetry.activity_feed.record(
                    "program_discovery",
                    f"{len(installed)}/{len(items)} " + tr("программ обнаружено")
                    + (f" · Antigravity {agy.version}" if (agy and agy.version) else ""),
                    status="ok",
                )
                try:
                    self._discoveryReady.emit(items)
                except Exception:
                    pass
            except Exception:
                pass

        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        # Мастер — до сканирования: оно занимает секунды, и всё это время
        # окно выглядело как обычный чат.
        self._maybe_open_first_run()
        threading.Thread(target=_worker, daemon=True).start()

    def _on_startup_discovery_done(self, items):
        try:
            from shiboken6 import Shiboken
            if not Shiboken.isValid(self):
                return
        except Exception:
            pass
        try:
            agy = next((p for p in (items or []) if getattr(p, "program_id", "") == "antigravity"), None)
            if agy and agy.installed and getattr(agy, "executable", ""):
                self.config.set("antigravity_cli_path", agy.executable)
        except Exception:
            pass
        self._refresh_account_card()
        self._maybe_open_first_run()

    def _maybe_open_first_run(self):
        """Открыть мастер первого запуска, не дожидаясь сканирования программ.

        Раньше гейт жил только в ``_on_startup_discovery_done``, то есть мастер
        появлялся через несколько секунд после окна — человек уже видел пустой
        чат и мог начать печатать, когда его перекрывало. Сканирование к
        решению отношения не имеет, поэтому вызов вынесен отдельно и
        защищён флагом: два вызова подряд второй страницы не создают.
        """
        if getattr(self, "_first_run_shown", False):
            return
        try:
            show_first = bool(self.config.get("show_connect_on_startup", True))
            done_before = bool(self.config.get("onboarding_completed", False))
            if show_first and not done_before and QApplication.platformName() != "offscreen":
                self._first_run_shown = True
                self.open_setup_chat("name")
        except Exception:
            pass

    def open_workspace_page(self, key):
        """Открыть страницу рабочей области по объявлению в реестре.

        Ключ, заголовок и фабрика берутся из реестра, поэтому новой
        странице достаточно одной строки ``register_workspace_page`` в
        своём модуле — это окно трогать не нужно.
        """
        entry = panel_registry.workspace_page(key)
        if entry is None:
            return None
        on_finished = (getattr(self, entry.on_finished, None)
                       if entry.on_finished else None)
        page = self.open_internal_page(
            entry.key, tr(entry.title), lambda: entry.factory(self),
            on_finished=on_finished)
        prepare = getattr(self, entry.prepare, None) if entry.prepare else None
        if callable(prepare):
            prepare(page)
        return page

    # Доводка страниц, которую нельзя выразить объявлением: она трогает
    # живые части окна — курсор проекта и состояние моста Remote.

    def _prepare_projects_page(self, page):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._prepare_projects_page(page)

    def _prepare_remote_page(self, page):
        # Панель кэшируется между открытиями: подтягиваем карточку моста
        # к текущему состоянию сервера.
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._prepare_remote_page(page)

    def open_extensions(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_extensions()

    def open_video_editor(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_video_editor()

    def open_projects(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_projects()

    def _project_changed(self, root):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._project_changed(root)

    def open_internal_page(self, key, title, factory, on_finished=None):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_internal_page(key, title, factory, on_finished)

    def _internal_page_finished(self, key, _result):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._internal_page_finished(key, _result)

    def close_internal_page(self, index):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.close_internal_page(index)

    def set_ui_mode(self, mode: str):
        mode = (mode or "standard").lower()
        if mode not in {"tactical", "standard"}:
            mode = "standard"
        self.config.set("ui_mode", mode)
        self.apply_visual_settings()

    def _toggle_panels(self, shown):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._toggle_panels(shown)

    def _sync_path_tooltips(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl._sync_path_tooltips()

    @property
    def remote_bridge(self):
        """HTTP-мост Remote Control. Создаётся при первом обращении.

        aiohttp.web и весь сервер нужны только при работе с внешними
        клиентами (AIRI, OpenAI-совместимые), поэтому не грузятся на старте.
        """
        if self._remote_bridge is None:
            from core.remote_server import RemoteControlServer
            bridge = RemoteControlServer(
                host="127.0.0.1",
                port=int(self.config.get("remote_port", 8765) or 8765),
                token=self._remote_bridge_token,
            )
            bridge.send_message = self._remote_send
            bridge.load_history = self._remote_history
            # OpenAI-совместимый мост: AIRI и другие клиенты получают мозг RenikAI.
            bridge.chat_completion = self._openai_chat_completion
            bridge.model_name = lambda: configured_model(
                self.config.get("provider", "OpenRouter"), self.config)
            self._remote_bridge = bridge
        return self._remote_bridge

    def refresh_remote_status(self):
        # Update the chip in the sidebar so the user can see at a glance
        # whether the Mavis Account is linked without opening the dialog.
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.refresh_remote_status()

    def busy_local_models(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.busy_local_models()

    # --- локальные модели ---------------------------------------------------
    def _ask_model_setup(self, model):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._ask_model_setup(model)

    async def _prepare_local_route(self, provider_name, model, ask=True):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._prepare_local_route(provider_name, model, ask)

    def _warm_local_route(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._warm_local_route()


    def open_local_models(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_local_models()

    def open_virtual_pc(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_virtual_pc()

    def local_models_changed(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.local_models_changed()

    def open_skills(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_skills()

    def open_capabilities(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_capabilities()

    def open_dots(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_dots()

    def open_memory(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_memory()

    # ------------------------------------------------- незавершённая задача
    def task_store(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.task_store()

    def checkpoint_store(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.checkpoint_store()

    def effect_ledger(self, task_id=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.effect_ledger(task_id)

    def _effect_key_for(self, task_id, index, text):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._effect_key_for(task_id, index, text)

    @staticmethod
    def task_key(chat_id):
        return AgentController.task_key(chat_id)

    def _write_stage(self, task_id, stage, round_number, goal, steps,
                     output_files, status, agent, stream=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._write_stage(task_id, stage, round_number, goal, steps, output_files, status, agent, stream)

    def _commit_round_stage(self, run, chat_id, goal, todo_body, media,
                            stream=None, agent=""):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._commit_round_stage(run, chat_id, goal, todo_body, media, stream, agent)

    def _confirm_round_effects(self, task_id, steps, done, stream=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._confirm_round_effects(task_id, steps, done, stream)

    def _commit_stop_stage(self, task_id, status, stream=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._commit_stop_stage(task_id, status, stream)

    def pending_agent_task(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.pending_agent_task()

    def task_resume_plan(self, task):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.task_resume_plan(task)

    def _save_unfinished_task(self, goal, chat_id, run, todo_body, reason, note=""):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._save_unfinished_task(goal, chat_id, run, todo_body, reason, note)

    def _clear_unfinished_task(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._clear_unfinished_task()

    def task_effect_summary(self, task=None):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.task_effect_summary(task)

    def _refresh_task_button(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._refresh_task_button()

    def unreadable_task(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.unreadable_task()

    def _task_problem_text(self, task):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._task_problem_text(task)

    @staticmethod
    def _resume_title(code):
        return AgentController._resume_title(code)

    @staticmethod
    def _merge_title(code):
        return AgentController._merge_title(code)

    def resume_agent_task(self, *_args):
        """Продолжить незавершённую задачу: подсказка + отправка в чат."""
        task = self.pending_agent_task()
        if task is None:
            broken = self.unreadable_task()
            if broken is not None:
                self._hint(tr("Незавершённую задачу не удалось прочитать: %s")
                           % self._task_problem_text(broken))
            else:
                self._hint(tr("Незавершённых задач нет."))
            return None
        if self.generation:
            self._hint(tr("Сейчас идёт генерация — дождитесь её или нажмите «Стоп»."))
            return None
        plan = self.task_resume_plan(task)
        if plan is not None and not plan.ok:
            # Ступень записана доведённой, а её итог не подтверждён (или запись
            # подтверждений испорчена) — продолжать вслепую нельзя: повтор мог бы
            # сделать действие во второй раз. Рассудить может только человек.
            self._hint(tr("Продолжить нельзя: %s") % self._resume_title(plan.reason))
            return None
        if plan is not None and plan.reason == RESUME_NOTHING:
            # Подтверждён **весь сведённый** список — доводить нечего. Сверку
            # имён уже сделал план: шаги карточки, которых ступень не застала,
            # дописаны в работу и были бы неподтверждёнными, так что
            # ``RESUME_NOTHING`` теперь означает «работа закрыта целиком».
            # Открытой галочки для этого мало: подтверждённый шаг, оставшийся
            # незакрытым в карточке, — устаревшая отметка, а не работа, и гонять
            # агента заново значило бы повторить уже подтверждённое последствие.
            self._hint(tr("Все шаги задачи уже подтверждены — продолжать нечего."))
            self._clear_unfinished_task()
            return None
        merged = getattr(self, "_resume_merge", None)
        if merged is not None and merged.reason != MATCH:
            # Списки расходятся **законно**, но человек обязан это увидеть:
            # иначе «продолжаю» выглядит как согласие со списком, которого никто
            # не сверял, а расхождение — как пропавшая работа.
            self._hint(tr("Списки шагов разошлись: %s")
                       % self._merge_title(merged.reason))
        # Продолжение задачи без инструментов невозможно: включаем режим агента,
        # чтобы модель не упёрлась в «включите Агент» на первом же шаге.
        if not self.agent_mode.isChecked():
            self.agent_mode.setChecked(True)
        # Подробности задачи идут в системный промпт (их подхватит generate),
        # а в чат — короткая просьба, которую человек и ожидал увидеть.
        # К карточке дописываем **сверку**: она надёжнее галочек карточки, и без
        # неё модель пошла бы переделывать уже подтверждённое. Список для сверки —
        # сведённый: индексы в плане отсчитаны именно от него.
        merged = getattr(self, "_resume_merge", None)
        plan_text = resume_prompt(
            plan, list(merged.steps) if merged is not None else None)
        # Список шагов печатает **либо** карточка, **либо** сверка — но не обе:
        # два ответа на один вопрос модель прочтёт как два разных и выберет не
        # тот. Свой список карточка оставляет, когда сверки нет.
        context = task.to_prompt(reconciled=bool(plan_text))
        if plan_text:
            context = context + "\n\n" + plan_text
        self._resume_task_context = context
        # ``tr`` берём модульный: местный импорт делал имя локальным на всю
        # функцию, и подсказки выше него падали с UnboundLocalError.
        self.input.setPlainText(tr("Продолжи незавершённую задачу."))
        self.send_message()
        if not self.generation:
            # Генерация так и не началась (не выбран маршрут API Pool, пустой
            # ввод). Откатываем попытку целиком: карточка не должна достаться
            # следующему, уже чужому вопросу, а в поле не должен висеть текст,
            # который уже ничего не продолжает. Кнопка осталась — человек
            # поправит настройку и нажмёт её снова.
            self._resume_task_context = ""
            self.input.clear()
            return None
        return task

    def dots_runtime(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.dots_runtime()

    async def _dots_complete(self, system, prompt, provider, model):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return await ctrl._dots_complete(system, prompt, provider, model)

    def open_prompt(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_prompt()

    def toggle_agent_mode(self, enabled):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.toggle_agent_mode(enabled)

    def open_mode_menu(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_mode_menu()

    def _build_mode_menu(self):
        """Собрать комфортное карточное меню режимов агента в стиле Antigravity."""
        button = getattr(self, "mode_button", None)
        if button is None:
            return None
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QWidgetAction
        from .hud_chrome import polish_menu

        menu = polish_menu(QMenu(button), self.config)
        menu.setMinimumWidth(368)
        icon_map = {
            "build": "wrench",
            "plan": "tasks",
            "grill": "prompt",
            "deep_research": "globe",
            "multi": "agents",
            "auto": "sparkles",
        }
        badge_map = {
            "build": tr("Сразу к делу"),
            "plan": tr("Только чтение"),
            "grill": tr("Вопросы + План"),
            "deep_research": tr("Web + Отчёт"),
            "multi": tr("2–4 агента"),
            "auto": tr("Умный выбор"),
        }
        short_hints = {
            "build": tr("Сразу выполняет задачу доступными инструментами"),
            "plan": tr("Исследует проект и предлагает план до правок"),
            "grill": tr("Уточняет детали карточками вопросов перед работой"),
            "deep_research": tr("Строит план поиска, читает сайты и собирает отчёт"),
            "multi": tr("Запускает параллельных под-агентов и сводит результат"),
            "auto": tr("Сам выбирает лучший режим под ваш запрос"),
        }
        cards_by_key = {}

        class _ModeCard(QFrame):
            def __init__(self, key_id: str, title: str, badge: str, desc: str, ic_name: str, act_ref: QAction):
                super().__init__(menu)
                self._act = act_ref
                self._active = False
                self.setObjectName("agentModeCard")
                self.setCursor(Qt.PointingHandCursor)
                self.setMinimumHeight(56)

                lay = QHBoxLayout(self)
                lay.setContentsMargins(12, 8, 12, 8)
                lay.setSpacing(10)

                ic_lbl = QLabel()
                ic_lbl.setFixedSize(30, 30)
                ic_lbl.setAlignment(Qt.AlignCenter)
                ic_lbl.setObjectName("agentModeIcon")
                ic_lbl.setPixmap(icon(ic_name).pixmap(16, 16))
                lay.addWidget(ic_lbl)

                col = QVBoxLayout()
                col.setSpacing(2)
                top = QHBoxLayout()
                top.setSpacing(8)
                t_lbl = QLabel(title)
                t_lbl.setObjectName("agentModeTitle")
                top.addWidget(t_lbl)
                b_lbl = QLabel(badge)
                b_lbl.setObjectName("agentModeBadge")
                top.addWidget(b_lbl)
                top.addStretch(1)
                col.addLayout(top)

                d_lbl = QLabel(desc)
                d_lbl.setWordWrap(True)
                d_lbl.setObjectName("agentModeDesc")
                col.addWidget(d_lbl)
                lay.addLayout(col, 1)

                self._dot = QLabel("●")
                self._dot.setObjectName("agentModeDot")
                self._dot.setVisible(False)
                lay.addWidget(self._dot)
                self._apply_card_css(False)

            def _apply_card_css(self, active: bool):
                self._active = active
                self._dot.setVisible(active)
                border = "rgba(56, 189, 248, 0.50)" if active else "rgba(255, 255, 255, 0.05)"
                bg = "rgba(56, 189, 248, 0.12)" if active else "rgba(255, 255, 255, 0.025)"
                self.setStyleSheet(
                    f"QFrame#agentModeCard {{ background:{bg}; border:1px solid {border}; border-radius:10px; margin:2px 4px; }}"
                    "QFrame#agentModeCard:hover { background:rgba(255,255,255,0.08); border-color:rgba(148,163,184,0.32); }"
                    "QLabel#agentModeIcon { background:rgba(255,255,255,0.06); border:1px solid rgba(255,255,255,0.08); border-radius:8px; }"
                    "QLabel#agentModeTitle { color:#e8f0fa; font-size:12.5px; font-weight:700; background:transparent; }"
                    "QLabel#agentModeBadge { color:#93c5fd; background:rgba(59,130,246,0.14); border:1px solid rgba(59,130,246,0.28); border-radius:6px; padding:1px 7px; font-size:10px; font-weight:600; }"
                    "QLabel#agentModeDesc { color:#8c9bb3; font-size:11px; background:transparent; }"
                    "QLabel#agentModeDot { color:#38bdf8; font-size:11px; background:transparent; }"
                )

            def mouseReleaseEvent(self, ev):
                if ev.button() == Qt.LeftButton:
                    self._act.trigger()
                    menu.close()
                    ev.accept()
                    return
                super().mouseReleaseEvent(ev)

        cur_mode = agent_modes.current(self.config)
        for key, text, hint in agent_modes.options():
            action = QWidgetAction(menu)
            action.setText(tr(text))
            action.setCheckable(True)
            action.setData(key)
            action.setChecked(key == cur_mode)
            action.setToolTip(tr(hint))
            card = _ModeCard(
                key, tr(text), badge_map.get(key, ""), short_hints.get(key, tr(hint)),
                icon_map.get(key, "sparkles"), action,
            )
            card._apply_card_css(key == cur_mode)
            cards_by_key[key] = card
            action.setDefaultWidget(card)
            action.triggered.connect(lambda _checked=False, k=key: self.set_agent_mode(k))
            menu.addAction(action)

        def _sync_checked(active_key: str):
            for k_id, c_w in cards_by_key.items():
                c_w._apply_card_css(k_id == active_key)

        menu._sync_checked = _sync_checked
        self.mode_menu = menu
        self._retitle_mode()
        return menu

    def set_agent_mode(self, key):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.set_agent_mode(key)

    def _apply_mode_from_ai(self, arguments):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._apply_mode_from_ai(arguments)

    def design_report(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.design_report()

    def apply_design(self, args):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.apply_design(args)

    def _apply_design_live(self, changed):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl._apply_design_live(changed)

    def mode_notice(self):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.mode_notice()

    def _retitle_mode(self):
        """Подпись и подсказка кнопки режима.

        Подсказка обязана объяснять, что именно перестало быть доступным:
        иначе «агент вдруг не может записать файл» выглядит как поломка.
        """
        button = getattr(self, "mode_button", None)
        if button is None:
            return
        key = agent_modes.current(self.config)
        pick = agent_modes.auto_pick(self.config)
        if key == "auto" and pick:
            text = tr("Авто · %s") % tr(agent_modes.label(pick))
        elif key == "auto":
            text = tr("Авто")
        else:
            text = tr("Режим: %s") % tr(agent_modes.label(key))
        # Стрелка — признак меню: своего у кнопки нет, меню собирается лениво.
        button.setText(text + "  ▾")
        if hasattr(button, "setMinimumWidth"):
            button.setMinimumWidth(0)
        fit = getattr(self, "fit_button_text", None)
        if callable(fit):
            fit(button, pad=26)
        # Подсказку собираем из **переведённых** частей: готовая склейка
        # «Сначала план — Агент только исследует…» в таблице переводов не
        # нашлась бы и осталась русной.
        info = agent_modes.MODES[agent_modes.effective(self.config)]
        tip = "%s — %s" % (tr(info["title"]), tr(info["hint"]))
        why = str(self.config.get(agent_modes.AUTO_WHY_KEY, "") or "")
        if key == "auto" and pick and why:
            tip = tr("%s\n\nВыбор модели: %s") % (tip, why)
        button.setToolTip(tip)
        menu = getattr(self, "mode_menu", None)
        if menu is not None:
            for action in menu.actions():
                action.setChecked(action.data() == key)

    def workspace_text(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.workspace_text()

    def choose_workspace(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.choose_workspace()

    def video_text(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.video_text()

    def choose_chat_video(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.choose_chat_video()

    # ---- скриншоты -----------------------------------------------------

    def _screenshot_service(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._screenshot_service()

    def open_screenshot_menu(self):
        ctrl = getattr(self, 'menu_ctrl', None) or MenuController(self)
        return ctrl.open_screenshot_menu()

    def capture_screen(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.capture_screen()

    def capture_region(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.capture_region()

    def capture_app_window(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.capture_app_window()

    def open_screenshots_folder(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.open_screenshots_folder()

    def _screenshot_saved(self, path):
        # Кадр сразу уходит во вложения: модель его увидит. Копия уже лежит
        # в буфере обмена и в папке скриншотов, поэтому файл не временный.
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._screenshot_saved(path)

    def _screenshot_failed(self, message):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._screenshot_failed(message)

    def choose_attachments(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.choose_attachments()

    VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v",
                        ".wmv", ".flv", ".ts", ".mpg", ".mpeg", ".m2ts", ".3gp"}

    def add_pending_files(self, paths):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.add_pending_files(paths)

    def _attach_video_frames(self, path, count=4):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._attach_video_frames(path, count)

    def add_clipboard_image(self, image):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.add_clipboard_image(image)

    def update_pending_bar(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.update_pending_bar()

    def clear_attachments(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.clear_attachments()

    def confirm_tool(self, title, text):
        # Если активен голосовой оверлей (игра на весь экран), модалка
        # подтверждения остаётся за ним — и генерация «думает бесконечно»,
        # пока кто-то найдёт и нажмёт кнопку. Прячем оверлей на время вопроса.
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.confirm_tool(title, text)

    def visible_model_text(self, response):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.visible_model_text(response)

    def parse_tool_call(self, response):
        ctrl = getattr(self, 'agent_ctrl', None) or AgentController(self)
        return ctrl.parse_tool_call(response)

    def send_message(self):
        # Stop live dictation cleanly before sending so partial live text goes straight out.
        rec = getattr(self, "_voice_recorder", None)
        if rec is not None and getattr(rec, "is_recording", False):
            try:
                rec.stop()
            except Exception:
                pass
            self._voice_token = getattr(self, "_voice_token", 0) + 1
            self._has_dictation_prefix = False
            ctrl = getattr(self, "voice_ctrl", None) or VoiceController(self)
            ctrl._end_voice_session()
            self.voice_status.hide()
        text = self.input.toPlainText().strip()
        files = list(self.pending_files)
        if self.generation:
            # Если агент работает и в поле есть текст или вложения — ставим запрос в очередь (Zcode Queued Messages)
            if text or files:
                self.queue_message(text, files)
                self.pending_files = []
                self.update_pending_bar()
                self.input.clear()
            else:
                # Нажатие на кнопку остановки без текста
                self.cancel_generation()
            return
        if not text and not files:
            return
        if self.api_pool.isChecked() and not any(
            route.get("enabled", True) and route.get("provider") and route.get("model")
            for route in self.config.api_pool_routes()
        ):
            QMessageBox.warning(self, "API Pool", tr("Добавьте и включите хотя бы один маршрут API Pool."))
            return
        if not self.start_generation(text, files):
            return
        if text:
            self.input.push_history(text)
        if hasattr(self, "composer_aura") and self.composer_aura is not None:
            self.composer_aura.trigger_pulse(1.0)
        self._bump_daily_prompts()
        self.pending_files = []
        self.update_pending_bar()
        self.input.clear()
        ui_sounds.play("send", self.config)

    def queue_message(self, text: str, files: list = None):
        """Добавить запрос в очередь выполнения (Sends after agent finishes working)."""
        if not hasattr(self, "queued_messages"):
            self.queued_messages = []
        self.queued_messages.append({"text": text, "files": list(files or [])})
        self.update_queue_banner()
        ui_sounds.play("click", self.config)

    def update_queue_banner(self):
        """Обновить отображение карточки очереди над полем ввода."""
        banner = getattr(self, "queue_banner", None)
        if banner is not None:
            banner.set_messages(getattr(self, "queued_messages", []))

    def _on_queue_send_now(self, index: int):
        """Отправить сообщение из очереди прямо сейчас, прервав текущую работу."""
        if not hasattr(self, "queued_messages") or not (0 <= index < len(self.queued_messages)):
            return
        msg = self.queued_messages.pop(index)
        self.update_queue_banner()
        if self.generation:
            self.cancel_generation()
        QTimer.singleShot(150, self, lambda: self.start_generation(msg["text"], msg.get("files")))

    def _on_queue_edit(self, index: int):
        """Вернуть сообщение из очереди в поле ввода для редактирования."""
        if not hasattr(self, "queued_messages") or not (0 <= index < len(self.queued_messages)):
            return
        msg = self.queued_messages.pop(index)
        self.update_queue_banner()
        self.input.setPlainText(msg["text"])
        self.input.setFocus()
        for f in msg.get("files") or []:
            if f not in self.pending_files:
                self.pending_files.append(f)
        self.update_pending_bar()

    def _on_queue_delete(self, index: int):
        """Удалить сообщение из очереди."""
        if not hasattr(self, "queued_messages") or not (0 <= index < len(self.queued_messages)):
            return
        self.queued_messages.pop(index)
        self.update_queue_banner()

    def _flush_queued_message(self):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._flush_queued_message()

    def _restore_composer(self, queued):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl._restore_composer(queued)

    def start_generation(self, text, file_paths=None):
        ctrl = getattr(self, 'chat_ctrl', None) or ChatController(self)
        return ctrl.start_generation(text, file_paths)

    async def _compact_context(self, history, budget, keep_recent, provider,
                               model, stream, reported_tokens=0):
        """Сворачивает старую часть истории на месте.

        Возвращает строку для журнала или пустую строку, если сжимать было
        нечего. История подменяется **на месте** (``history[:]``), потому что
        цикл агента держит ссылку на неё: подменив список целиком, мы оставили
        бы цикл с прежней, несжатой историей — и сжатие было бы видно только в
        журнале, но не в запросе.

        Сводку пишет та же модель. Не справилась или недоступна — модуль
        подставит выдержки и назовёт это в журнале честно: молчаливое сжатие
        выглядело бы как «агент забыл, что делал».
        """
        if not context_compaction.should_compact(history, budget, keep_recent,
                                                reported_tokens):
            return ""
        stream.set_phase(tr("Сжимаю контекст"))
        try:
            limit = int(self.config.get("max_output_tokens", 4096) or 4096)
        except (TypeError, ValueError):
            limit = 4096
        # Сводка короткая по определению: просить под неё полный потолок
        # вывода — значит платить за то, чего не будет.
        limit = max(256, min(2048, limit))

        async def summarize(messages):
            prompt = context_compaction.prompt_for_summary(messages)
            parts = []
            async for event in provider.stream_chat(
                    model, [{"role": "user", "content": prompt}], 0.2,
                    thinking_level="off", max_tokens=limit):
                kind, chunk = (event if isinstance(event, tuple)
                               else ("content", event))
                if kind == "content":
                    parts.append(str(chunk))
            return "".join(parts)

        result = await context_compaction.compact(
            history, enabled=True, budget=budget, keep_recent=keep_recent,
            summarize=summarize, reported_tokens=reported_tokens)
        if not result.applied:
            return ""
        history[:] = result.history
        return context_compaction.fold_note(result)

    async def generate(self, text, file_paths=None):
        # Pin everything to the chat that was current when the user pressed
        # send: switching tabs mid-stream must never redirect output into
        # another conversation.
        from core.tts import debug_log
        debug_log(f"generate: старт (чат={self.cid}, агент={self.agent_mode.isChecked()}, "
                  f"зрение={self.config.get('screen_vision_mode', 'on_demand')})")
        chat_id = str(self.cid)
        stream = StreamState(chat_id)
        self.active_stream = stream
        await self.fire_hooks("user_prompt",
                              {"chat_id": chat_id, "text": str(text or "")})
        # Карточка незавершённой задачи относится ровно к этому запуску.
        # Снимаем её сразу, до всех досрочных выходов ниже (не выбрался
        # маршрут API Pool, не поднялся шлюз): иначе она осталась бы висеть
        # и досталась бы следующему, уже чужому вопросу.
        resume_context = getattr(self, "_resume_task_context", "")
        self._resume_task_context = ""
        pool_route = None
        route_failed = False
        request_prompt_tokens = 0
        request_output_tokens = 0
        if self.api_pool.isChecked():
            try:
                pool_route = self.api_balancer.choose(
                    self.config.api_pool_routes(), self.config.get("api_pool_strategy", "least_load")
                )
                provider_name = pool_route["provider"]
                model = pool_route["model"]
            except Exception as exc:
                QMessageBox.warning(self, "API Pool", str(exc))
                self.generation = None
                self.active_stream = None
                self._reset_generation_chrome()
                return
        else:
            provider_name = self.provider_combo.currentText()
            model = self.model_combo.currentText().strip()
        route_name = f"{provider_name}/{model}"
        # Локальная модель поднимается **до** запроса: иначе первый ответ ждёт
        # загрузку гигабайт и выглядит как зависание. Здесь же отпускается на
        # минималки та модель, от которой человек ушёл.
        await self._prepare_local_route(provider_name, model)
        # OpenCode Gateway: сервер обязан жить до первого запроса — запускаем
        # автоматически, чтобы «не работает» больше никогда не возникало.
        if provider_name == "OpenCode Gateway":
            if not await self._ensure_gateway_running():
                # raise здесь (ДО try) оставлял self.generation навсегда
                # finished → чат зомби: send/stop молчат, оверлей «думает».
                message = (
                    tr("OpenCode-сервер не запустился (см. статус OPENCODE в панели консоли). "
                    "Проверьте установку: npm install -g opencode-ai")
                )
                self.generation = None
                self.active_stream = None
                self._reset_generation_chrome()
                failure = tr("Не удалось получить ответ\n\n%s") % message
                # Ошибку сохраняем как обычный ответ. Раньше она жила только в
                # «живом» пузыре: ушёл в другой чат и вернулся — сообщения нет,
                # потому что переписка рисуется из базы, а туда оно не попало.
                try:
                    await self.db.add_message(chat_id, "assistant", failure,
                                              provider_name, model)
                except Exception:
                    pass
                stream.say(failure)
                stream.stop_live()
                self.plugin_runtime.bus.emit("chat.error", {"chat_id": chat_id, "text": message})
                return
        self.show_live_metrics(0, 0, route_name)
        self.send.setIcon(icon("stop"))
        if hasattr(self.send, "set_stop"):
            self.send.set_stop(True)
        self.send.setToolTip(tr("Остановить генерацию"))
        if hasattr(self, "task_status_pill") and self.task_status_pill is not None:
            self.task_status_pill.setText(tr("В процессе"))
            self.fit_button_text(self.task_status_pill, pad=34)
        if hasattr(self, "tasks_progress_pill") and self.tasks_progress_pill is not None:
            self.tasks_progress_pill.hide()
        if hasattr(self, "active_workers_pill") and self.active_workers_pill is not None:
            self.active_workers_pill.hide()
        try:
            imported = self.attachments.import_files(chat_id, file_paths or [])
        except Exception as exc:
            QMessageBox.warning(self, tr("Вложения"), str(exc))
            imported = []
        finally:
            for path in file_paths or []:
                if path in self.temporary_pending:
                    try:
                        Path(path).unlink(missing_ok=True)
                    except OSError:
                        pass
                    self.temporary_pending.discard(path)
        # Only touch the chat surface while this conversation is still the
        # one displayed; otherwise the stream stays fully buffered until the
        # user opens the chat again.
        if str(self.cid) == chat_id:
            self.chat.add_message("user", text, imported)
        await self.db.add_message(chat_id, "user", text, provider_name, model, imported)
        self.update_context_usage()
        # Долгая память: явные «запомни…» / «меня зовут…» / «мой ник…», а
        # также обычные «я из …», «работаю над …», «люблю …». Категория и вес
        # приходят вместе с фактом — от них зависит, что попадёт в промпт.
        if self.config.get("long_memory_enabled", True) and self.memory is not None:
            try:
                from core.memory import extract_entries
                for entry in extract_entries(text):
                    self.memory.add(entry["text"], source="user",
                                    category=entry["category"],
                                    importance=entry["importance"])
            except Exception:
                pass
        self.plugin_runtime.bus.emit("chat.message", {
            "chat_id": chat_id, "text": text,
            "provider": provider_name, "model": model,
        })
        # Re-check after the await: the user may have switched tabs meanwhile.
        if str(self.cid) == chat_id:
            bubble = self.chat.add_message("assistant", "")
            stream.attach(bubble)
        stream.set_phase(tr("Анализирую запрос"))
        final_text = ""
        display = ""
        response = ""
        # Объявлены заранее: обработчики остановки и ошибки обращаются к ним, а
        # сбой мог случиться до того, как цикл агента вообще начался.
        run = None
        todo_body = ""
        bubble = None
        # Что агент СОЗДАЛ за эту генерацию (сгенерированные картинки и
        # ролики). Копится отдельно от last_images: там ещё и скриншоты —
        # их показывать модели нужно, а в ответ человеку вываливать не надо.
        produced_media = []
        try:
            records = await self.db.message_records(chat_id)
            history = []
            # Keep images/documents available to the model in the remembered chat.
            for item in records:
                history.append({"role": item["role"], "content": self.attachments.model_content(item["content"], item.get("attachments", []))})
            system = self.current_system_prompt()
            # Карточка незавершённой задачи уходит в подсказку, а не в чат:
            # человеку не нужно видеть простыню про шаги как своё сообщение.
            # Снята она была в самом начале запуска — здесь только используем.
            if resume_context:
                system += "\n\n" + resume_context
            thinking_level = normalize_thinking_level(self.thinking.currentData())
            instruction = THINKING_INSTRUCTIONS.get(thinking_level, "")
            if instruction:
                system += "\n\n" + instruction
            active_console_id = self.config.get("active_console_id", "")
            active_console = self.console_hub.profile(active_console_id) if active_console_id else None
            console_only = bool(active_console and self.config.get("console_bound_mode", False))
            if self.agent_mode.isChecked():
                system += "\n\n" + TOOL_SYSTEM_PROMPT
                # Модель обязана знать свои границы: иначе она обещает
                # действие, которого у неё нет, и человек ждёт результата.
                system += "\n\n" + access.prompt_line(self._access_level_for_chat())
                _mode_line = agent_modes.prompt_line(self.config)
                if _mode_line:
                    system += "\n\n" + _mode_line
                system += ("\n\nИнструмент screen_watch: вызывай ТОЛЬКО когда пользователь ЯВНО "
                           "просит посмотреть на экран («что у меня на экране», «посмотри в игру»). "
                           "Для обычных сообщений и команд его вызывать НЕ нужно.")
                if active_console:
                    system += f"\n\nПользователь выбрал консоль «{active_console.get('name', 'Консоль')}». Для команд этой программы или Minecraft-сервера используй только console_send с arguments.command, а ответы читай через console_read с arguments.lines."
                    # Точные ники игроков: без этого модель «угадывает» ники
                    # на слух и телепортирует не того игрока.
                    players = await self._console_players(active_console_id)
                    if players:
                        system += ("\nИгроки онлайн сейчас (ТОЧНЫЕ ники): " + players
                                   + "\nЕсли пользователь просит действие с игроком и называет "
                                     "ник неточно или по памяти — сопоставь с этим списком и "
                                     "используй точный ник из списка.")
                if console_only:
                    system += "\nСТРОГАЯ ПРИВЯЗКА: любые команды разрешено отправлять только через console_send в выбранную консоль. run_command недоступен. Не запускай вторую копию сервера и не используй системный терминал вместо выбранной консоли."
            history.insert(0, {"role": "system", "content": system})
            # Персонализированный интеллект и долгосрочная память (с учётом бюджета токенов).
            try:
                from core.ai_intelligence import build_personalized_prompt
                p_block = build_personalized_prompt(
                    self.config,
                    getattr(self, "memory", None),
                    text,
                )
                if p_block:
                    system += "\n\n" + p_block
                    history[0]["content"] = system
            except Exception:
                pass
            # Зрение экрана (тикер): OCR в промпт для ЛЮБОЙ модели,
            # скриншот-картинку — только если включён vision.
            if self.agent_mode.isChecked() and \
                    self.config.get("screen_vision_mode", "on_demand") == "ticker":
                ticker = getattr(self, "_ticker_state", None)
                if ticker and (ticker.get("ocr") or ticker.get("path")):
                    interval = int(self.config.get("screen_ticker_interval", 10) or 10)
                    if ticker.get("ocr"):
                        system += ("\n\n[Экран пользователя прямо сейчас — обновляется "
                                   f"каждые {interval} с]:\n" + str(ticker["ocr"])[:1500])
                        history[0]["content"] = system
                    # Запасное значение — как в DEFAULTS: кадр экрана выключен
                    # по умолчанию, иначе не-vision модель «думает вечно».
                    if self.config.get("screen_ticker_vision", False) and ticker.get("path"):
                        try:
                            from core.screen_vision import attach_image_to_message
                            for index in range(len(history) - 1, 0, -1):
                                if history[index].get("role") == "user":
                                    attach_image_to_message(history[index], ticker["path"])
                                    break
                        except Exception:
                            pass
            # То же и для обычного чата: если в истории есть картинка,
            # а выбранная модель её не видит — один этот запрос идёт
            # к зрячей модели другого провайдера. Ключи пула при этом не
            # подходят: у цели свои, поэтому передаём None.
            _vision_note = ""
            try:
                from core.vision_router import vision_route
                provider_name, model, _vision_note = vision_route(
                    self.config, provider_name, model, history)
            except Exception as exc:
                print("[vision] маршрут не сработал:", exc)
            if _vision_note:
                try:
                    stream.say(tr(_vision_note) + "\n\n")
                except Exception:
                    pass
            provider = create_provider(
                provider_name, self.config,
                None if _vision_note else (pool_route.get("key_indexes") if pool_route else None),
                translate=tr)
            executor = ToolExecutor(
                self.config.get("workspace", ""), self.confirm_tool,
                self.config.get("permission_mode", "ask"),
                console_hub=self.console_hub, console_id=active_console_id, console_only=console_only,
                # Инструменты видят открытое видео всегда, а не только в режиме агента:
                # иначе video_current отвечал «видео не выбрано» при открытом файле.
                video_source=self.config.get("chat_video_source", ""),
                screen_vision=self.config.get("screen_vision_mode", "on_demand") != "off",
                access_level=self._access_level_for_chat(),
                plan_mode_enabled=agent_modes.is_read_only(self.config),
                # Оба запускателя передаются **аргументами**: без них
                # `task` и `workflow_run` отвечали бы «запуск не
                # подключён», а инструменты всё равно остались бы в
                # списке — то есть агент обещал бы работу, которой нет.
                subagent_runner=self.subagent_runner,
                workflow_runner=self.workflow_runner,
            )
            # Долгая память и карточка незавершённой задачи — общие на всё
            # приложение: и модель через инструменты, и окна должны видеть
            # одни и те же факты и одну и ту же задачу.
            try:
                executor.memory = self.memory
                executor.task_store = self.task_store()
                # Настройки — тот же объект, что у окна: video_open записывает
                # выбранный источник в chat_video_source, чтобы выбор агента
                # пережил генерацию и стал виден в панели монтажа.
                executor.config = self.config
            except Exception:
                pass
            # Предел раундов на отрезок больше не обрывает задачу на полпути.
            # Он задаёт длину **отрезка**: исчерпав его, агент не останавливается, а
            # продолжает работу следующим отрезком, пока есть прогресс.
            # Останавливают только две вещи: застой (одно и то же действие с
            # тем же результатом подряд — дальше так дело не пойдёт) и общий
            # предохранитель на всю задачу. Раньше здесь стоял обычный счётчик,
            # и агент бросал работу, честно сообщая, что «сделал N действий» —
            # со стороны это и выглядело как «пишет, что сделал, но не сделал».
            segment = {"off": 10, "low": 16, "normal": 30, "high": 50,
                       "max": 80, "maximum": 80}.get(thinking_level, 30)
            try:
                configured_rounds = int(self.config.get("agent_max_rounds", 0) or 0)
            except (TypeError, ValueError):
                configured_rounds = 0
            if configured_rounds > 0:
                segment = configured_rounds
            try:
                total_ceiling = int(self.config.get("agent_total_ceiling",
                                                    DEFAULT_TOTAL_CEILING) or 0)
            except (TypeError, ValueError):
                total_ceiling = DEFAULT_TOTAL_CEILING
            if total_ceiling <= 0:
                total_ceiling = DEFAULT_TOTAL_CEILING
            run = RunState(segment=segment, total_ceiling=total_ceiling)
            agent_tools = list(TOOL_DEFINITIONS)
            # Зрение выключено в настройках — не показываем модель даже
            # инструмент: иначе она тратит раунды на запрещённые вызовы.
            if self.config.get("screen_vision_mode", "on_demand") == "off":
                agent_tools = [
                    item for item in agent_tools
                    if item.get("function", {}).get("name") != "screen_watch"
                ]
            if active_console:
                agent_tools.extend(CONSOLE_TOOL_DEFINITIONS)
            if console_only:
                agent_tools = [
                    item for item in agent_tools
                    if item.get("function", {}).get("name") not in {"run_command", "wsl_command"}
                ]
            # Раньше модель узнавала об открытом видео только в режиме агента,
            # поэтому в обычном чате отвечала «я не вижу видео».
            video_source = self.config.get("chat_video_source", "")
            if self.agent_mode.isChecked():
                if video_source:
                    agent_tools.extend(VIDEO_TOOL_DEFINITIONS)
                else:
                    # video_open даём всегда. Без него задача «смонтируй этот
                    # файл» была невыполнима: источник задавал только человек в
                    # панели, а сами инструменты монтажа до этого не предлагались
                    # вовсе — замкнутый круг.
                    agent_tools.extend(
                        item for item in VIDEO_TOOL_DEFINITIONS
                        if item["function"]["name"] == "video_open")
            if video_source:
                system += (
                    f"\n\nПользователь выбрал видео для монтажа: {video_source}\n"
                    "Используй probe_video перед любой обработкой. Монтируй только через execute_ffmpeg с "
                    "плейсхолдерами {input}/{output}. Экспорт сохраняется в папке «RenikAI Exports» рядом с "
                    "рабочей папкой или исходником. Не перезаписывай исходник."
                )
            elif self.agent_mode.isChecked():
                system += (
                    "\n\nВидео для монтажа пока не выбрано. Если человек просит смонтировать видео, "
                    "сначала найди файл в рабочей папке (list_files или search_files), затем вызови "
                    "video_open с его путём и только потом probe_video."
                )
            # Plugin tools ride on exactly the same interface as built-ins.
            plugin_tools = self.plugin_runtime.tool_definitions()
            if plugin_tools and self.agent_mode.isChecked():
                agent_tools.extend(plugin_tools)
            # Под-агенты: инструмент `task` и пояснение к нему добавляются
            # только когда хотя бы один вид включён. Выключенный под-агент не
            # должен даже упоминаться — иначе модель зовёт то, чего нет, и это
            # выглядит как поломка, а не как снятая галочка.
            subagent_types = subagents.enabled_types(self.config)
            if self.agent_mode.isChecked() and subagent_types:
                agent_tools.append(subagents.tool_definition(subagent_types))
                system += "\n\n" + subagents.prompt_block(subagent_types)
            # Сценарии: те же правила, что у под-агентов. Выключенный
            # сценарий не упоминается вовсе — иначе модель зовёт то, чего
            # нет, и это выглядит как поломка, а не как снятая галочка.
            if self.agent_mode.isChecked() and workflows.any_enabled(self.config):
                agent_tools.extend(workflows.tool_definitions(self.config))
                block = workflows.prompt_block(self.config)
                if block:
                    system += "\n\n" + block
            # Уровень доступа режет список ПОСЛЕДНИМ: он должен видеть и
            # встроенные инструменты, и плагинные, и добавленные другими
            # модулями. Иначе плагин стал бы обходным путём вокруг уровня.
            access_level = self._access_level_for_chat()
            agent_tools = access.filter_tools(access_level, agent_tools)
            # Режим плана режет список ещё раз, и тоже последним. Для
            # результата порядок не важен (пересечение), но для чтения —
            # важен: обе проверки видны рядом, и третью так же не забудут.
            agent_tools = agent_modes.filter_tools(self.config, agent_tools)
            # Под-агенты получают **тот же** список, ещё раз урезанный по своим
            # правам. Тот же — потому что иначе под-агент стал бы лазейкой в
            # обход уровня доступа чата и режима плана; урезанный — потому что
            # исследователю незачем видеть в описании write_file, которого у
            # него всё равно нет.
            self.subagent_runner.set_tools(agent_tools)
            # Сжатие контекста: длинная задача иначе упирается в предел модели
            # и обрывается на середине — а со стороны это выглядит как «агент
            # бросил работу, хотя писал, что делает». Настройки читаются один
            # раз на запуск: правка настроек посреди задачи ничего не меняет.
            compaction_settings = context_compaction.settings(self.config)
            compaction_enabled = compaction_settings[0]
            try:
                from core.ai_intelligence import effective_compaction_budget
                compaction_budget = effective_compaction_budget(self.config, compaction_settings[1])
            except Exception:
                compaction_budget = compaction_settings[1]
            compaction_keep = compaction_settings[2]
            compaction_limit = compaction_settings[3]
            compactions_done = 0
            last_prompt_tokens = 0
            tried_routes = [(provider_name, model)]
            # Счётчики повторных попыток на всю генерацию, а не на раунд: иначе
            # модель, которая стабильно присылает мусор, крутила бы цикл вечно.
            empty_retry = 0
            format_retry = 0
            render_clock = QElapsedTimer()
            render_clock.start()
            _stream_voice_sent = 0
            while True:
                run.note_round()
                tool_round = run.rounds - 1
                if run.segments > 1 and run.segment_rounds == 1:
                    # Отрезок кончился, а работа шла: не спрашиваем пользователя,
                    # а продолжаем сами — это и есть автономность.
                    stream.log(tr("Отрезок отработан, продолжаю задачу дальше."))
                stream.set_phase(tr("Формирую ответ") if tool_round == 0 else tr("Проверяю результат действия"))
                response = ""
                reasoning_size = 0
                round_prompt_reported = 0
                round_output_reported = 0
                round_prompt_estimate = self.estimate_tokens(history)
                # Сжимаем **до** запроса, а не после ошибки провайдера: после
                # ошибки раунд уже потерян, и задача откатывается назад.
                # Настоящий размер подсказки прошлого раунда точнее оценки —
                # если провайдер его сообщил, решает он.
                if compaction_enabled and compactions_done < compaction_limit:
                    note = await self._compact_context(
                        history, compaction_budget, compaction_keep,
                        provider, model, stream,
                        reported_tokens=last_prompt_tokens)
                    if note:
                        # Сжатие обязано быть видно: молчаливое выглядело бы
                        # как «агент забыл, что делал», и причину никто бы не
                        # нашёл. Именно эту строку ловит проба на настоящем
                        # окне — без неё сжатие работало бы и молчало.
                        stream.log(note)
                        compactions_done += 1
                        last_prompt_tokens = 0
                reasoning_started = False
                native_calls = []
                tool_announced = False
                failover_switched = False
                try:
                    from core.ai_intelligence import apply_token_economy, record_tokens_saved
                    saver_mode = str(self.config.get("token_saver_mode", "balanced") or "balanced")
                    history, saved_tok = apply_token_economy(history, mode=saver_mode)
                    if saved_tok > 0:
                        record_tokens_saved(self.config, saved_tok)
                        stream.log(tr("Экономия токенов: сжато ~%d ток.") % saved_tok)
                except Exception:
                    pass
                async for event in self._iter_stream_safe(
                    provider.stream_chat(
                        model, history, self.temp.value(),
                        tools=(agent_tools or None) if self.agent_mode.isChecked() else None,
                        thinking_level=thinking_level,
                        max_tokens=int(self.config.get("max_output_tokens", 4096)),
                    )
                ):
                    kind, chunk = event if isinstance(event, tuple) else ("content", event)
                    if kind == "error":
                        switched = await self._try_model_failover(
                            str(chunk), tried_routes, stream
                        )
                        if switched is not None:
                            provider, provider_name, model, route_name = switched
                            tried_routes.append((provider_name, model))
                            failover_switched = True
                            break
                        stream.say(str(chunk))
                        if not self.agent_mode.isChecked():
                            self.update_metrics(
                                prompt_tokens=round_prompt_estimate or 0,
                                output_tokens=self.estimate_tokens(str(chunk)),
                                route_name=route_name,
                            )
                        break
                    if kind == "usage":
                        round_prompt_reported = max(round_prompt_reported, int(chunk.get("prompt_tokens", 0) or 0))
                        round_output_reported = max(round_output_reported, int(chunk.get("completion_tokens", 0) or 0))
                        self.show_live_metrics(
                            request_prompt_tokens + (round_prompt_reported or round_prompt_estimate),
                            request_output_tokens + round_output_reported,
                            route_name,
                        )
                        continue
                    if kind == "reasoning":
                        piece = str(chunk)
                        reasoning_size += len(piece)
                        if not reasoning_started:
                            stream.set_phase(tr("Анализирую контекст"))
                            reasoning_started = True
                            if not self.config.get("show_thinking", True):
                                stream.log("Модель анализирует запрос…")
                        # Раньше рассуждения просто считались в символах и пропадали.
                        # Теперь они видны сразу — «о чём модель думает сейчас», — а
                        # законченные куски оседают в «Мыслях» заметками, чтобы след
                        # работы остался и после того, как живая строка погаснет.
                        if self.config.get("show_thinking", True):
                            buffered = stream._reasoning_buffer + piece
                            stream.thought(buffered)
                            if len(buffered) >= 400 or piece.endswith((".", "!", "?", "\n")):
                                note = buffered.strip()
                                buffered = ""
                                if note:
                                    stream.log(self._thought_note(note))
                            stream._reasoning_buffer = buffered
                        continue
                    if kind == "tool_call":
                        native_calls.append(chunk)
                        stream.set_phase(tr("Подготавливаю действие агента"))
                        stream.log(self.format_tool_call(
                            chunk.get("name", ""), chunk.get("arguments", {})))
                        tool_announced = True
                        continue
                    response += str(chunk)
                    # Throttled refresh — full markdown re-render + cleanup
                    # regex passes over the accumulated text run at most
                    # ~8 times per second instead of on every SSE chunk.
                    if render_clock.elapsed() < STREAM_RENDER_INTERVAL_MS:
                        continue
                    render_clock.restart()
                    self.show_live_metrics(
                        request_prompt_tokens + (round_prompt_reported or round_prompt_estimate),
                        request_output_tokens + (round_output_reported or self.estimate_tokens(response)),
                        route_name,
                    )
                    for plan in re.findall(r"<plan>(.*?)</plan>", response, re.S | re.I):
                        entry = tr("План:\n") + plan.strip()
                        if plan.strip() and entry not in stream.process_lines:
                            stream.log(entry)
                    # <todo> — живой чек-лист задачи. Модель переписывает его по
                    # ходу работы, поэтому в «Мыслях» держим одну актуальную
                    # версию: десяток копий превратил бы панель в мусор.
                    for todo in re.findall(r"<todo>(.*?)</todo>", response, re.S | re.I):
                        todo_body = todo.strip()
                        stream.set_todo(todo_body)
                    # In agent mode the current round is buffered. It may contain a huge
                    # write_file payload, so only the final human-facing answer is shown.
                    if not self.agent_mode.isChecked():
                        visible = self.visible_model_text(response)
                        full_vis = (display + "\n\n" + visible).strip()
                        stream.say(full_vis)
                        if len(full_vis) > _stream_voice_sent and getattr(self, "plugin_runtime", None) is not None:
                            delta_txt = full_vis[_stream_voice_sent:]
                            _stream_voice_sent = len(full_vis)
                            self.plugin_runtime.bus.emit("chat.stream_chunk", {
                                "chat_id": chat_id,
                                "text": full_vis,
                                "delta": delta_txt,
                            })
                if failover_switched:
                    continue
                round_prompt_used = round_prompt_reported or round_prompt_estimate
                # Запоминаем настоящий размер подсказки: на нём, а не на
                # оценке, будет решаться следующее сжатие.
                last_prompt_tokens = round_prompt_used
                round_output_used = round_output_reported or self.estimate_tokens(response)
                request_prompt_tokens += round_prompt_used
                request_output_tokens += round_output_used
                self.show_live_metrics(request_prompt_tokens, request_output_tokens, route_name)
                if reasoning_started:
                    tail = str(stream._reasoning_buffer or "").strip()
                    stream._reasoning_buffer = ""
                    if tail and self.config.get("show_thinking", True):
                        stream.log(self._thought_note(tail))
                    stream.log(tr("Анализ завершён. Внутренняя обработка: "
                                  "%d символов.") % reasoning_size)
                    # Живая мысль свою работу сделала — дальше её место занимает
                    # строка фазы, а не застывший обрывок рассуждений.
                    stream.clear_thought()
                protocol_text = re.sub(r"<plan>.*?</plan>", "", response, flags=re.S | re.I).strip()
                protocol_text = re.sub(r"<todo>.*?</todo>", "", protocol_text, flags=re.S | re.I).strip()
                cleaned = self.visible_model_text(response)
                match, name, args = self.parse_tool_call(protocol_text)
                # Собираем ВСЕ вызовы раунда — и нативные (function calling), и
                # текстовые. Раньше из пачки брали только первый, а остальные
                # выбрасывались: локальные модели присылают по три-пять чтений
                # сразу, и каждое стоило отдельного обращения к модели.
                raw_calls = list(native_calls) or list(
                    getattr(self, "_parsed_calls", None) or [])
                batch, parallel = plan_round_batch(raw_calls)
                native_call = bool(native_calls)
                if native_call:
                    match = True
                if len(raw_calls) > 1:
                    if parallel:
                        stream.log(tr("Модель попросила %d действия сразу — это "
                                   "чтения, выполняю их одновременно.")
                                   % len(batch))
                    else:
                        # Пишущие действия параллелить нельзя: read → edit →
                        # run идут по порядку, и гонка тут дороже выигрыша.
                        stream.log(tr("Модель отправила несколько действий сразу. "
                                   "Выполняю первое, остальные — по очереди."))
                if batch:
                    name = batch[0]["name"]
                    args = batch[0]["arguments"]
                from core.tool_protocol import looks_like_tool_call as _looks_tool
                tool_attempt = bool(match or native_call) or _looks_tool(protocol_text)
                if tool_attempt and not self.agent_mode.isChecked():
                    # Модель попыталась вызвать инструмент в обычном чате:
                    # её вызов вырезался как мусор, текст оказывался пустым
                    # и генерация падала с ошибкой вместо подсказки.
                    stream.log(tr("Модель попыталась вызвать инструмент, но режим агента выключен."))
                    hint = cleaned or (tr("Для этого действия нужны инструменты: включите режим «Агент» "
                                       "рядом с полем ввода и повторите запрос."))
                    final_text = (display + "\n\n" + hint).strip()
                    stream.say(final_text)
                    break
                if (not match and not native_call) or not self.agent_mode.isChecked():
                    if cleaned:
                        final_text = (display + "\n\n" + cleaned).strip()
                        stream.say(final_text)
                        break
                    if tool_attempt and empty_retry < 2:
                        # Вызов пришёл обрезанным: сервер съел закрывающий тег
                        # или JSON не дописан. Просим повторить целиком.
                        empty_retry += 1
                        stream.log(tr("Вызов инструмента пришёл в неполном формате. Запрашиваю повтор."))
                        history.append({"role": "assistant", "content": str(response)[-2000:]})
                        history.append({"role": "user", "content": 'Вызов инструмента пришёл неполным или в неверном формате. Повтори РОВНО один вызов целиком, одной строкой: <tool_call>{"name":"read_file","arguments":{"path":"файл"}}</tool_call> — без блоков ```, без тега <think> и без экранирования кавычек.'})
                        continue
                    if empty_retry < 1:
                        empty_retry += 1
                        stream.log(tr("Провайдер не передал финальный текст. Запрашиваю короткий обычный ответ повторно…"))
                        history.append({"role": "user", "content": "Предыдущая генерация не содержала финальный текст. Ответь сейчас обычным текстом, без пустого ответа. Если задача выполнена — сообщи результат."})
                        continue
                    raise RuntimeError(tr("Модель дважды завершила генерацию без текста. Попробуйте другую модель или уменьшите уровень думания."))
                # Never place pre-tool narration, tool JSON, or write_file contents
                # into the chat. They remain available only in the collapsed work log.
                if not name:
                    # Раньше здесь был голый `continue`: счётчика не было вовсе,
                    # а run.decide() на этом пути не вызывается, поэтому ни
                    # застой, ни предохранитель не срабатывали. Модель, которая
                    # стабильно присылает неразбираемый вызов, крутила цикл без
                    # предела — до «Стоп» руками. Теперь попытки ограничены.
                    format_retry += 1
                    if format_retry > 2:
                        raise RuntimeError(
                            tr("Модель несколько раз подряд прислала вызов инструмента, "
                            "который не удалось разобрать. Попробуйте другую модель "
                            "или уменьшите уровень думания."))
                    stream.log(tr("Не удалось разобрать команду модели. Запрашиваю исправленный формат."))
                    history.append({"role": "assistant", "content": response})
                    history.append({"role": "user", "content": "Команда инструмента записана неверно. Повтори один вызов строго как <tool_call>{\"name\":\"create_directory\",\"arguments\":{\"path\":\"имя\"}}</tool_call> без экранирования кавычек."})
                    continue
                if not tool_announced:
                    for item in batch:
                        stream.log(self.format_tool_call(item["name"],
                                                         item["arguments"]))
                stream.set_phase(
                    tr(TOOL_STATUS.get(name, "Выполняю действие")).rstrip("…"))
                stream.say(display)
                # Все действия раунда записываем ДО выполнения: счётчик в
                # заголовке «Мыслей» и проверка застоя должны видеть пачку
                # целиком, а не только первый вызов.
                for item in batch:
                    repeated = run.note_action(item["name"], item["arguments"])
                    stream.note_action(item["name"])
                    if repeated:
                        stream.log(tr("Такое действие уже было раньше — проверяю, "
                                   "даёт ли оно новый результат."))
                debug_log(f"generate: действий в раунде {len(batch)}, "
                          f"раунд {run.rounds}/{run.total_ceiling}")

                async def _call_one(item):
                    """Одно действие раунда. Ошибку не поднимаем: она станет текстом."""
                    clock = QElapsedTimer()
                    clock.start()
                    try:
                        if not access.allows(access_level, item["name"]):
                            # Плагинные инструменты вызываются здесь, а не в
                            # исполнителе, поэтому заслон нужен и на этом
                            # пути — иначе плагин обходил бы уровень.
                            value = access.refusal(item["name"], access_level)
                        else:
                            # Хуки «до» спрашивают только про тот инструмент,
                            # который действительно пойдёт работать: про
                            # запрещённый спрашивать не о чем.
                            before = await self.fire_hooks(
                                "before_tool",
                                {"tool": item["name"],
                                 "arguments": item["arguments"]},
                                item["name"])
                            if item["name"] == "design_show":
                                value = self.design_report()
                            elif item["name"] == "design_apply":
                                value = self.apply_design(item["arguments"])
                                # Окно уже изменилось, а модель может и
                                # промолчать: человек увидит, что стало
                                # иначе, и не поймёт, почему.
                                if self.design_changed:
                                    stream.log(tr("Оформление изменено: %s")
                                               % self.design_changed)
                            elif item["name"] == "mode_select":
                                # Выбор режима — состояние окна, а не работа
                                # инструмента: исполнитель про режимы ничего не
                                # знает, поэтому перехватываем здесь.
                                value = self._apply_mode_from_ai(item["arguments"])
                                # И сказать человеку: кнопка меняется, но
                                # решение модели видно только на ней одной.
                                notice = self.mode_notice()
                                if notice:
                                    stream.log(notice)
                            elif item["name"] == "update_plan":
                                args_u = item.get("arguments") or {}
                                steps_u = args_u.get("steps") if isinstance(args_u, dict) else []
                                title_u = args_u.get("title", "") if isinstance(args_u, dict) else ""
                                stream.set_plan_steps(steps_u or [], title=str(title_u or ""))
                                value = f"План обновлён ({len(steps_u or [])} шагов)."
                            elif item["name"] == "ask_user":
                                args_q = item.get("arguments") or {}
                                qs = args_q.get("questions") if isinstance(args_q, dict) else []
                                stream.set_phase(tr("Жду ответа на уточняющие вопросы"))
                                ans = await stream.ask_questions(qs or [])
                                stream.set_phase(tr("Обрабатываю ответы"))
                                value = json.dumps(ans, ensure_ascii=False)
                            elif self.plugin_runtime.has_tool(item["name"]):
                                value = await self.plugin_runtime.call_tool(
                                    item["name"], item["arguments"])
                            else:
                                if item["name"] == "deep_search" and not getattr(stream, "todo_body", ""):
                                    q_preview = str((item.get("arguments") or {}).get("query", "") or "")[:52]
                                    stream.set_plan_steps(
                                        [
                                            {"title": tr("Составляю поисковые запросы"), "status": "done"},
                                            {"title": tr("Читаю источники: %s") % (q_preview or "..."), "status": "in_progress"},
                                            {"title": tr("Синтез выводов и ссылок"), "status": "pending"},
                                        ],
                                        title="Gemini Deep Research",
                                    )
                                value = await executor.execute(
                                    item["name"], item["arguments"])
                                if item["name"] == "deep_search" and not getattr(stream, "todo_body", ""):
                                    q_preview = str((item.get("arguments") or {}).get("query", "") or "")[:52]
                                    stream.set_plan_steps(
                                        [
                                            {"title": tr("Составляю поисковые запросы"), "status": "done"},
                                            {"title": tr("Читаю источники: %s") % (q_preview or "..."), "status": "done"},
                                            {"title": tr("Синтез выводов и ссылок"), "status": "in_progress"},
                                        ],
                                        title="Gemini Deep Research",
                                    )
                            extra = hooks.injected_text(before)
                            if extra:
                                value = "%s\n\n%s" % (value, extra)
                            await self.fire_hooks(
                                "after_tool", {"tool": item["name"]},
                                item["name"])
                    except Exception as exc:
                        stream.log(tr("Не удалось выполнить действие: ") + str(exc))
                        value = f"Ошибка инструмента: {exc}"
                        await self.fire_hooks(
                            "tool_error",
                            {"tool": item["name"], "error": str(exc)},
                            item["name"])
                    return value, clock.elapsed() / 1000.0

                if parallel:
                    # gather сохраняет порядок: результаты ложатся в историю
                    # ровно в том порядке, в каком модель попросила действия.
                    pairs = await asyncio.gather(*(_call_one(i) for i in batch))
                else:
                    pairs = [await _call_one(batch[0])]

                # Застой определяется по паре «действие + результат»: повтор
                # того же вызова с тем же ответом означает, что дальше так дело
                # не пойдёт. Обрезаем ДО обеих проверок: застой считается по
                # тому же тексту, который увидит модель. Иначе гигантский
                # результат выглядел бы для неё одинаковым, а отпечаток —
                # разным, и агент молотил бы вслепую до предохранителя.
                results = []
                for item, (value, elapsed) in zip(batch, pairs):
                    stream.log(self.format_tool_result(
                        item["name"], value, elapsed=elapsed,
                        round_number=run.rounds))
                    try:
                        from core import telemetry
                        telemetry.activity_feed.record(
                            item["name"],
                            str(value or "")[:120],
                            elapsed_ms=int((elapsed or 0) * 1000),
                            status="error" if str(value or "").startswith("ERROR") else "ok",
                        )
                        if hasattr(self, "core_field") and self.core_field is not None:
                            self.core_field.trigger_impulse(0.65)
                    except Exception:
                        pass
                    visible = clip_tool_result(value)
                    run.note_result(visible)
                    results.append((item["name"], visible))
                stream.set_phase(tr("Проверяю результат"))
                call_text = response or "\n".join(
                    '<tool_call>{"name":%s,"arguments":%s}</tool_call>'
                    % (json.dumps(item["name"], ensure_ascii=False),
                       json.dumps(item["arguments"], ensure_ascii=False))
                    for item in batch)
                history.append({"role": "assistant", "content": call_text})
                tail = ("Продолжи задачу. Если нужны другие действия — вызови "
                        "следующий инструмент; иначе обязательно дай понятный "
                        "финальный ответ.")
                if len(results) == 1:
                    result_text = (f"Результат инструмента {results[0][0]}:\n"
                                   f"{results[0][1]}\n{tail}")
                else:
                    result_text = "\n\n".join(
                        f"Результат инструмента {item_name}:\n{item_text}"
                        for item_name, item_text in results) + "\n\n" + tail
                # Vision (как в AIRI): скриншот экрана прикладывается к
                # результату screen_watch, чтобы модель увидела экран.
                tool_attachments = []
                shots = list(getattr(executor, "last_images", None) or [])
                if not shots and name == "screen_watch" \
                        and getattr(executor, "last_screen_image", None):
                    shots = [executor.last_screen_image]
                for raw_shot in shots[:6]:
                    shot_path = Path(str(raw_shot))
                    if not shot_path.is_file():
                        continue
                    suffix = shot_path.suffix.lower()
                    mime = "image/png" if suffix == ".png" else (
                        "image/webp" if suffix == ".webp" else "image/jpeg")
                    tool_attachments.append({
                        "name": shot_path.name, "path": str(shot_path),
                        "mime": mime, "kind": "image",
                        "size": shot_path.stat().st_size,
                    })
                try:
                    executor.last_images = []
                except Exception:
                    pass
                # Сгенерированные медиа-файлы — не «глаза» агента, а его
                # результат: их место в ответе. Забираем на каждом шаге,
                # чтобы они попали и в пузырь, и в сохранённое сообщение.
                made = list(getattr(executor, "last_media", None) or [])
                if made:
                    produced_media.extend(made)
                    try:
                        executor.last_media = []
                    except Exception:
                        pass
                if tool_attachments:
                    history.append({"role": "user", "content": self.attachments.model_content(result_text, tool_attachments)})
                else:
                    history.append({"role": "user", "content": result_text})
                # Решение о продолжении принимается в конце раунда — после того,
                # как действие выполнено и результат записан. Здесь и находится
                # главное отличие от прежнего поведения: кончившийся отрезок
                # больше не останавливает задачу, останавливает только застой.
                # Ступень фиксируется здесь — на границе раунда, после того
                # как действие выполнено и результат записан. В середине шага
                # фиксировать нельзя: продолжение с недоведённого действия либо
                # повторило бы его побочный эффект, либо пропустило бы его.
                self._commit_round_stage(run, chat_id, text, todo_body,
                                         produced_media, stream, model)
                decision = run.decide(had_tool_call=True, got_final=False)
                if decision == STALLED:
                    final_text = (display + "\n\n" + run.stalled_message()).strip()
                    stream.say(final_text)
                    # Работа не закончена — сохраняем карточку, чтобы её можно
                    # было продолжить после перезапуска, а не с нуля.
                    self._save_unfinished_task(
                        text, chat_id, run, todo_body, STALLED_TASK,
                        note=tr("дважды подряд одно действие дало один результат"))
                    break
                if decision == CEILING:
                    final_text = (display + "\n\n" + run.ceiling_message()).strip()
                    stream.say(final_text)
                    self._save_unfinished_task(
                        text, chat_id, run, todo_body, CEILING_TASK,
                        note=tr("исчерпан предохранитель на %d раундов") % run.total_ceiling)
                    break
            if not final_text:
                final_text = display or tr("Операция агента завершена. Подробности — в блоке «Мысли».")
                stream.say(final_text)
            stream.stop_live()
            debug_log(f"generate: успех за ответ ({len(final_text)} символов)")
            # Задача доведена до ответа — незавершённой больше нет.
            self._clear_unfinished_task()
            # Результат генерации медиа показываем человеку: картинка или
            # ролик прикладывается к самому ответу. Без этого «сгенерируй
            # картинку» заканчивалось бы текстом «готово» и файлом, который
            # надо искать в папке — то есть тем самым обходным путём.
            if produced_media and bubble is not None:
                try:
                    bubble.set_attachments(produced_media)
                except Exception as exc:                       # pragma: no cover
                    debug_log("generate: не показал медиа в чате: %s" % exc)
            await self.db.add_message(chat_id, "assistant", final_text,
                                      provider_name, model, produced_media)
            nav = getattr(self, 'glass_nav', None)
            if nav is not None and str(chat_id) != str(self.cid):
                nav.notify(chat_id)
            # Периодическое сжатие переписки в факты долгой памяти.
            if (
                self.config.get("long_memory_enabled", True)
                and self.config.get("ai_auto_learn_memory", True)
                and self.memory is not None
            ):
                self._memory_tick(chat_id)
            if getattr(self, "plugin_runtime", None) is not None:
                if _stream_voice_sent > 0 or len(final_text) > 0:
                    tail_delta = final_text[_stream_voice_sent:] if len(final_text) > _stream_voice_sent else ""
                    if tail_delta and _stream_voice_sent > 0:
                        self.plugin_runtime.bus.emit("chat.stream_chunk", {
                            "chat_id": chat_id, "text": final_text, "delta": tail_delta,
                        })
                    self.plugin_runtime.bus.emit("chat.stream_done", {
                        "chat_id": chat_id, "text": final_text,
                    })
            self.plugin_runtime.bus.emit("chat.response", {
                "chat_id": chat_id, "text": final_text,
                "provider": provider_name, "model": model,
            })
            await self.reload_chats()
            self.update_context_usage()
            # Ответ доведён — «готово» звучит ровно здесь, в успешной ветке.
            # Остановка человека идёт в свою ветку (CancelledError), а сбой — в
            # свою; поэтому «готово» не спутать ни со «стоп», ни с ошибкой.
            ui_sounds.play("done", self.config)
        except asyncio.CancelledError:
            # Stop is a feature: persist whatever the model already produced
            # so the partial answer survives a chat switch / reload.
            stopped_body = (final_text or "").strip()
            if not stopped_body:
                try:
                    stopped_body = self.visible_model_text(response).strip()
                except Exception:
                    stopped_body = ""
            stopped = stopped_body or tr("Генерация остановлена.")
            # Остановили на середине, но файлы уже созданы — терять их нельзя:
            # человек видел, как они делались.
            if produced_media and bubble is not None:
                try:
                    bubble.set_attachments(produced_media)
                except Exception:                              # pragma: no cover
                    pass
            try:
                await self.db.add_message(chat_id, "assistant", stopped,
                                          provider_name, model, produced_media)
            except Exception:
                pass
            stream.say(stopped)
            stream.stop_live()
            # Человек нажал «стоп» на середине работы — задача осталась
            # незавершённой, и это стоит запомнить.
            self._save_unfinished_task(
                text, chat_id, run, todo_body, STOPPED_TASK,
                note=tr("человек остановил генерацию"))
        except Exception as exc:
            route_failed = True
            # Сбой — свой звук, нисходящий: направление слышно, а не только
            # читается в тексте.
            ui_sounds.play("error", self.config)
            # Ядро на 2.2 с становится Quantum Red. Сброс оформления ниже его
            # не гасит: иначе красный не успел бы появиться.
            field = getattr(self, "core_field", None)
            if field is not None:
                field.flash_error()
            failure_text = tr("Не удалось получить ответ\n\n%s") % exc
            # Ошибку кладём в переписку, а не только в «живой» пузырь: пузырь
            # пропадает при переключении чата, и человек, ушедший читать другой
            # чат, вернулся бы к пустому месту. Сообщение об ошибке — такое же
            # сообщение, как ответ, иначе оно не переживает смену чата.
            try:
                await self.db.add_message(chat_id, "assistant", failure_text,
                                          provider_name, model)
            except Exception:
                pass
            stream.log(tr("Ошибка: %s") % exc)
            stream.say(failure_text)
            stream.stop_live()
            self._save_unfinished_task(
                text, chat_id, run, todo_body, ERROR_TASK, note=str(exc)[:300])
            # Голосовой режим должен узнать о сбое и продолжить цикл.
            self.plugin_runtime.bus.emit("chat.error", {"chat_id": chat_id, "text": str(exc)})
        finally:
            # Reset the global generation state BEFORE touching any widget:
            # a failure during widget teardown must never strand the app in a
            # zombie "generating" mode where send/stop silently stop working.
            self.generation = None
            stream.finished = True
            # Covers the race where the bubble got re-attached while the
            # cancellation handlers were running.
            stream.stop_live()
            self.update_metrics(request_prompt_tokens, request_output_tokens, route_name)
            if pool_route:
                self.api_balancer.release(
                    pool_route.get("id", ""), request_prompt_tokens + request_output_tokens, route_failed
                )
            self._reset_generation_chrome()
            self.active_stream = None
            self._schedule_stop_hooks(chat_id)
