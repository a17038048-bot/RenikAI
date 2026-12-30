"""Floating Composer component for RenikAI.

A floating prompt composer in Google Antigravity / God Mode style:
- Rounded neon glass container (#0a0a0f glass, #00f0ff cyan border glow)
- Integrated chips bar for model selection, agent mode, and thinking level
- Auto-expanding multi-line text input (Enter to submit, Shift+Enter / Ctrl+Enter for newline)
- Quick action buttons: attach files, screenshot, voice recording, and glowing send button
- Attachment chip bar with one-click removal
- Float positioning helper over chat canvas with smooth margin layout
"""
from __future__ import annotations

import os
from typing import Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from i18n import tr
from .icons import decorate, icon
from .hud_chrome import HudCorners, HudDivider
from .theme_engine import ACCENTS, PALETTES, accent_quad, ink_on, _mix, _rgba, ui_mode_is_tactical


class FloatingPromptInput(QTextEdit):
    """Auto-growing prompt editor with Enter submission."""

    submit = Signal()
    image_pasted = Signal(object)
    files_pasted = Signal(list)
    height_changed = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("floatingPromptInput")
        self.setPlaceholderText("Сообщение для RenikAI…")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setAcceptRichText(False)
        self.document().documentLayout().documentSizeChanged.connect(self._adjust_height)
        self.setMinimumHeight(44)
        self.setMaximumHeight(160)

    def _adjust_height(self):
        doc_height = int(self.document().size().height()) + 16
        new_height = max(44, min(160, doc_height))
        self.setFixedHeight(new_height)
        self.height_changed.emit(new_height)

    def insertFromMimeData(self, source):
        if source.hasImage():
            self.image_pasted.emit(source.imageData())
            return
        if source.hasUrls():
            files = [url.toLocalFile() for url in source.urls() if url.isLocalFile()]
            if files:
                self.files_pasted.emit(files)
                return
        super().insertFromMimeData(source)

    def keyPressEvent(self, event: QKeyEvent):
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if mods & (Qt.ShiftModifier | Qt.ControlModifier):
                super().keyPressEvent(event)
                return
            self.submit.emit()
            return
        super().keyPressEvent(event)


class FloatingComposer(QFrame):
    """Floating neon input bar with model/mode chips and action triggers."""

    submitted = Signal(str, list)           # (prompt text, list of attachment paths)
    model_switch_requested = Signal()
    mode_switch_requested = Signal(str)     # new mode key
    thinking_cycle_requested = Signal()
    voice_requested = Signal()
    attach_requested = Signal()
    screenshot_requested = Signal()

    DEFAULT_MODES = ("build", "plan", "chat", "auto")
    MODE_LABELS = {
        "build": "Билд",
        "plan": "План",
        "chat": "Чат",
        "auto": "Авто",
    }

    def __init__(
        self,
        config=None,
        accent: str = "neon",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._config = config
        self._accent = accent or "neon"
        self._attachments: List[str] = []
        self._current_mode_idx = 0
        self._current_model = "gpt-4o"

        self.setObjectName("floatingComposerFrame")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(6)

        # --- Chips Bar (Model + Mode + Thinking) ---
        chips_bar = QHBoxLayout()
        chips_bar.setSpacing(6)

        self.model_chip = QPushButton("gpt-4o", self)
        self.model_chip.setObjectName("composerChip")
        self.model_chip.setToolTip(tr("Выбрать модель или провайдера"))
        self.model_chip.clicked.connect(self.model_switch_requested.emit)
        chips_bar.addWidget(self.model_chip)

        self.mode_chip = QPushButton(self.MODE_LABELS["build"], self)
        self.mode_chip.setObjectName("composerChip")
        self.mode_chip.setToolTip(tr("Режим работы агента (клик переключает)"))
        self.mode_chip.clicked.connect(self._cycle_mode)
        chips_bar.addWidget(self.mode_chip)

        self.thinking_chip = QPushButton(tr("Нормально"), self)
        self.thinking_chip.setObjectName("composerChip")
        self.thinking_chip.setToolTip(tr("Уровень рассуждений модели"))
        self.thinking_chip.clicked.connect(self.thinking_cycle_requested.emit)
        chips_bar.addWidget(self.thinking_chip)

        chips_bar.addStretch(1)

        self.hint_label = QLabel("Enter · Shift+Enter", self)
        self.hint_label.setObjectName("composerHint")
        chips_bar.addWidget(self.hint_label)

        outer.addLayout(chips_bar)

        # --- Pending Attachments Bar ---
        self.attach_tray = QWidget(self)
        self.attach_tray.setObjectName("attachTray")
        self.attach_tray_lay = QHBoxLayout(self.attach_tray)
        self.attach_tray_lay.setContentsMargins(2, 2, 2, 2)
        self.attach_tray_lay.setSpacing(6)
        self.attach_tray.hide()
        outer.addWidget(self.attach_tray)

        # --- Main Input Row ---
        input_row = QHBoxLayout()
        input_row.setSpacing(6)

        # Attach file button
        self.attach_btn = decorate(QPushButton("", self), "attach", 16)
        self.attach_btn.setObjectName("composerActionBtn")
        self.attach_btn.setToolTip(tr("Прикрепить файлы или изображения"))
        self.attach_btn.setFixedSize(36, 36)
        self.attach_btn.clicked.connect(self.attach_requested.emit)
        input_row.addWidget(self.attach_btn)

        # Screenshot button
        self.shot_btn = decorate(QPushButton("", self), "camera", 16)
        self.shot_btn.setObjectName("composerActionBtn")
        self.shot_btn.setToolTip(tr("Сделать скриншот экрана"))
        self.shot_btn.setFixedSize(36, 36)
        self.shot_btn.clicked.connect(self.screenshot_requested.emit)
        input_row.addWidget(self.shot_btn)

        # Central text editor
        self.editor = FloatingPromptInput(self)
        self.editor.submit.connect(self.submit_message)
        self.editor.files_pasted.connect(self.add_attachments)
        input_row.addWidget(self.editor, 1)

        # Voice recording trigger
        self.voice_btn = decorate(QPushButton("", self), "mic", 16)
        self.voice_btn.setObjectName("composerActionBtn")
        self.voice_btn.setToolTip(tr("Голосовой ввод сообщения"))
        self.voice_btn.setFixedSize(36, 36)
        self.voice_btn.clicked.connect(self.voice_requested.emit)
        input_row.addWidget(self.voice_btn)

        # Send button (neon glowing accent)
        self.send_btn = decorate(QPushButton("", self), "send", 16)
        self.send_btn.setObjectName("composerSendBtn")
        self.send_btn.setToolTip(tr("Отправить сообщение (Enter)"))
        self.send_btn.setFixedSize(38, 36)
        self.send_btn.clicked.connect(self.submit_message)
        input_row.addWidget(self.send_btn)

        outer.addLayout(input_row)

        self._corners = None
        if ui_mode_is_tactical(self._config):
            self._corners = HudCorners({"accent": self._accent}, self, length=10, thickness=1, margin=2)
            self._corners.setGeometry(self.rect())
            self._corners.lower()

        self._apply_style()

    def _resolve_primary_accent(self) -> str:
        if self._config is not None:
            try:
                return accent_quad(self._config)[0]
            except Exception:
                pass
        return ACCENTS.get(self._accent, ACCENTS["neon"])[0]

    def refresh_theme(self, config=None):
        if config is not None:
            self._config = config
        self._apply_style()

    def _resolve_palette(self) -> dict:
        theme_key = "aurora_studio"
        if self._config is not None and hasattr(self._config, "get"):
            theme_key = str(self._config.get("theme", "aurora_studio") or "aurora_studio").lower()
        return PALETTES.get(theme_key, PALETTES["aurora_studio"])

    def _apply_style(self):
        primary = self._resolve_primary_accent()
        primary_hover = _mix(primary, "#ffffff", 0.16)
        primary_ink = ink_on(primary)
        pal = self._resolve_palette()
        panel = pal.get("panel", "#121722")
        panel2 = pal.get("panel2", "#171e2c")
        input_bg = pal.get("input", panel2)
        text_col = pal.get("text", "#eef2f8")
        muted_col = pal.get("muted", "#8b9bb4")
        border_col = pal.get("border", "#242e42")
        border_soft = pal.get("border2", border_col)
        font_mono = '"Cascadia Code", "Consolas", monospace'

        self.setStyleSheet(f"""
QFrame#floatingComposerFrame {{
    background: {panel};
    border: 1px solid {border_col};
    border-radius: 14px;
}}
QPushButton#composerChip {{
    font-family: {font_mono};
    font-size: 11px;
    font-weight: 600;
    color: {muted_col};
    background: {panel2};
    border: 1px solid {border_soft};
    border-radius: 7px;
    padding: 3px 9px;
    min-height: 22px;
}}
QPushButton#composerChip:hover {{
    border-color: {primary};
    color: {text_col};
}}
QLabel#composerHint {{
    font-family: {font_mono};
    font-size: 10px;
    color: {muted_col};
    background: transparent;
}}
QPushButton#composerActionBtn {{
    font-size: 14px;
    color: {text_col};
    background: {panel2};
    border: 1px solid {border_soft};
    border-radius: 8px;
}}
QPushButton#composerActionBtn:hover {{
    background: {_rgba(primary, 24)};
    border-color: {primary};
}}
QTextEdit#floatingPromptInput {{
    font-family: "Segoe UI", {font_mono}, sans-serif;
    font-size: 13px;
    color: {text_col};
    background: {input_bg};
    border: 1px solid {border_soft};
    border-radius: 9px;
    padding: 7px 10px;
    selection-background-color: {primary};
    selection-color: {primary_ink};
}}
QTextEdit#floatingPromptInput:focus {{
    border: 1px solid {primary};
}}
QPushButton#composerSendBtn {{
    font-size: 15px;
    font-weight: 700;
    color: {primary_ink};
    background: {primary};
    border: 1px solid {primary};
    border-radius: 8px;
}}
QPushButton#composerSendBtn:hover {{
    background: {primary_hover};
    border-color: {primary_hover};
}}
QPushButton#attachChip {{
    font-family: {font_mono};
    font-size: 10px;
    color: {text_col};
    background: {panel2};
    border: 1px solid {border_soft};
    border-radius: 5px;
    padding: 2px 7px;
}}
""")

    def set_model_name(self, name: str):
        self._current_model = name
        self.model_chip.setText(name)

    def set_mode_name(self, mode: str):
        label = self.MODE_LABELS.get(mode.lower(), mode)
        self.mode_chip.setText(label)

    def set_thinking_level(self, level: str):
        self.thinking_chip.setText(str(level))

    def _cycle_mode(self):
        self._current_mode_idx = (self._current_mode_idx + 1) % len(self.DEFAULT_MODES)
        mode = self.DEFAULT_MODES[self._current_mode_idx]
        self.mode_chip.setText(self.MODE_LABELS[mode])
        self.mode_switch_requested.emit(mode)

    def add_attachments(self, paths: Sequence[str]):
        for path in paths:
            if path and path not in self._attachments:
                self._attachments.append(path)
        self._refresh_attachments_tray()

    def add_attachment(self, path: str):
        self.add_attachments([path])

    def clear_attachments(self):
        self._attachments.clear()
        self._refresh_attachments_tray()

    def attachments(self) -> List[str]:
        return list(self._attachments)

    def _refresh_attachments_tray(self):
        # Clear tray widgets
        while self.attach_tray_lay.count():
            child = self.attach_tray_lay.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()

        if not self._attachments:
            self.attach_tray.hide()
            return

        for p in self._attachments:
            basename = os.path.basename(p) or p
            chip = QPushButton(f"{basename}  ×", self.attach_tray)
            chip.setObjectName("attachChip")
            chip.setToolTip(f"{p}\n(Клик для удаления)")
            chip.clicked.connect(lambda _c=False, target=p: self._remove_attachment(target))
            self.attach_tray_lay.addWidget(chip)

        self.attach_tray_lay.addStretch(1)
        self.attach_tray.show()

    def _remove_attachment(self, path: str):
        if path in self._attachments:
            self._attachments.remove(path)
            self._refresh_attachments_tray()

    def text(self) -> str:
        return self.editor.toPlainText().strip()

    def set_text(self, text: str):
        self.editor.setPlainText(text)

    def clear(self):
        self.editor.clear()
        self.clear_attachments()

    def submit_message(self):
        text = self.text()
        att = list(self._attachments)
        if not text and not att:
            return
        self.submitted.emit(text, att)
        self.clear()

    def reposition(self, container_rect: QRect, margin_bottom: int = 16):
        """Float this composer over the bottom center of ``container_rect``."""
        target_width = min(880, max(520, container_rect.width() - 48))
        self.setFixedWidth(target_width)
        self.adjustSize()
        x = container_rect.x() + (container_rect.width() - self.width()) // 2
        y = container_rect.y() + container_rect.height() - self.height() - margin_bottom
        self.move(x, y)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "_corners", None) is not None:
            self._corners.setGeometry(self.rect())
            self._corners.lower()
