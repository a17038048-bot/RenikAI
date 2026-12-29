# -*- coding: utf-8 -*-
"""Top workspace and task context header bar for RenikAI (Zcode Cockpit style).

Displays the active task title, context folder path, and quick actions
directly above the conversation view.
"""
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
)
from i18n import tr
from .icons import icon, pixmap


class ChatHeaderBar(QFrame):
    """Header strip above the chat showing active task name and workspace path."""

    renameRequested = Signal()
    workspaceClicked = Signal()
    searchClicked = Signal()
    exportClicked = Signal()
    cloudClicked = Signal()
    zenToggled = Signal()
    pinsClicked = Signal()

    def __init__(self, config=None, parent=None):
        super().__init__(parent)
        self.config = config
        self.setObjectName("chatHeaderBar")
        self.setFixedHeight(40)
        self.setStyleSheet("""
            #chatHeaderBar {
                background: transparent;
                border-bottom: 1px solid rgba(255, 255, 255, 0.06);
                padding: 0 16px;
            }
            #headerTaskTitle {
                color: #e2e8f0;
                font-size: 12.5px;
                font-weight: 600;
            }
            #headerFolderBtn {
                background: rgba(255, 255, 255, 0.025);
                border: 1px solid rgba(255, 255, 255, 0.055);
                border-radius: 8px;
                color: #8f9fb5;
                font-size: 11px;
                font-family: 'Cascadia Mono', Consolas, monospace;
                padding: 0 10px;
            }
            #headerFolderBtn:hover {
                background: rgba(255, 255, 255, 0.07);
                color: #e4ebf5;
                border-color: rgba(255, 255, 255, 0.14);
            }
            #headerActionBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 8px;
                color: #8898ae;
                font-size: 11px;
                padding: 0 7px;
            }
            #headerActionBtn:hover {
                background: rgba(255, 255, 255, 0.07);
                border-color: rgba(255, 255, 255, 0.10);
                color: #e7edf6;
            }
            #headerActionBtn:checked {
                background: rgba(125, 211, 252, 0.14);
                border-color: rgba(125, 211, 252, 0.28);
                color: #dbeafe;
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(6)

        # Left: Folder icon + task title
        self.icon_lbl = QLabel()
        self.icon_lbl.setPixmap(pixmap("folder", 14))
        layout.addWidget(self.icon_lbl)

        self.title_lbl = QLabel(tr("Новый чат"))
        self.title_lbl.setObjectName("headerTaskTitle")
        layout.addWidget(self.title_lbl)

        # Task menu button (···)
        self.menu_btn = QToolButton()
        self.menu_btn.setObjectName("headerActionBtn")
        self.menu_btn.setFixedSize(28, 28)
        self.menu_btn.setText("···")
        self.menu_btn.setToolTip(tr("Дії з чатом"))
        self.menu_btn.setCursor(Qt.PointingHandCursor)
        self.menu_btn.clicked.connect(self.renameRequested.emit)
        layout.addWidget(self.menu_btn)

        layout.addStretch(1)

        # Git branch pill (fast non-blocking .git/HEAD read)
        self.git_pill = QLabel("")
        self.git_pill.setFixedHeight(24)
        self.git_pill.setStyleSheet(
            "background: rgba(56, 189, 248, 0.08); border: 1px solid rgba(56, 189, 248, 0.20);"
            "border-radius: 6px; color: #7dd3fc; font-size: 10.5px;"
            "font-family: 'Cascadia Mono', Consolas, monospace; padding: 0 8px;"
        )
        self.git_pill.setToolTip(tr("Активна Git-гілка робочої папки"))
        self.git_pill.hide()
        layout.addWidget(self.git_pill)

        # Right: Workspace folder button
        _init_ws = str((config.get("workspace", "") if config and hasattr(config, "get") else "") or "").strip()
        _init_ws_label = Path(_init_ws).name or _init_ws if _init_ws else tr("Выбрать папку")
        self.workspace_btn = QPushButton(_init_ws_label)
        self.workspace_btn.setIcon(icon("folder"))
        self.workspace_btn.setObjectName("headerFolderBtn")
        self.workspace_btn.setFixedHeight(28)
        self.workspace_btn.setToolTip(tr("Робоча папка проекту · клік для вибору"))
        self.workspace_btn.setCursor(Qt.PointingHandCursor)
        self.workspace_btn.clicked.connect(self.workspaceClicked.emit)
        layout.addWidget(self.workspace_btn)

        # Search shortcut button (Ctrl+F)
        self.search_btn = QToolButton()
        self.search_btn.setObjectName("headerActionBtn")
        self.search_btn.setFixedSize(28, 28)
        self.search_btn.setIcon(icon("search"))
        self.search_btn.setToolTip(tr("Пошук у чаті") + " · Ctrl+F")
        self.search_btn.setCursor(Qt.PointingHandCursor)
        self.search_btn.clicked.connect(self.searchClicked.emit)
        layout.addWidget(self.search_btn)

        # Pinned bookmarks button (shown when chat has pinned messages)
        self.pins_btn = QToolButton()
        self.pins_btn.setObjectName("headerActionBtn")
        self.pins_btn.setFixedHeight(28)
        self.pins_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.pins_btn.setIcon(icon("pin"))
        self.pins_btn.setText("0")
        self.pins_btn.setToolTip(tr("Закріплені повідомлення в чаті"))
        self.pins_btn.setCursor(Qt.PointingHandCursor)
        self.pins_btn.clicked.connect(self.pinsClicked.emit)
        self.pins_btn.hide()
        layout.addWidget(self.pins_btn)

        # Zen Focus Mode button (Ctrl+Shift+Z)
        self.zen_btn = QToolButton()
        self.zen_btn.setObjectName("headerActionBtn")
        self.zen_btn.setFixedSize(28, 28)
        self.zen_btn.setIcon(icon("maximize"))
        self.zen_btn.setCheckable(True)
        self.zen_btn.setToolTip(tr("Дзен-режим фокусу") + " · Ctrl+Shift+Z")
        self.zen_btn.setCursor(Qt.PointingHandCursor)
        self.zen_btn.clicked.connect(self.zenToggled.emit)
        layout.addWidget(self.zen_btn)

        # Export button
        self.export_btn = QToolButton()
        self.export_btn.setObjectName("headerActionBtn")
        self.export_btn.setFixedSize(28, 28)
        self.export_btn.setIcon(icon("download"))
        self.export_btn.setToolTip(tr("Експорт або поділитися чатом"))
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.clicked.connect(self.exportClicked.emit)
        layout.addWidget(self.export_btn)

        # Выгрузка чата в облако: продолжить разговор в Telegram с телефона.
        self.cloud_btn = QToolButton()
        self.cloud_btn.setObjectName("headerActionBtn")
        self.cloud_btn.setFixedSize(28, 28)
        self.cloud_btn.setIcon(icon("cloud"))
        self.cloud_btn.setToolTip(tr("Выгрузить чат в облако и продолжить в Telegram"))
        self.cloud_btn.setCursor(Qt.PointingHandCursor)
        self.cloud_btn.clicked.connect(self.cloudClicked.emit)
        layout.addWidget(self.cloud_btn)
        self._refresh_git_branch(str((config.get("workspace", "") if config and hasattr(config, "get") else "") or ""))

    def _refresh_git_branch(self, path: str):
        branch = ""
        if path:
            try:
                cur = Path(path).resolve()
                for parent in (cur, *cur.parents):
                    head_file = parent / ".git" / "HEAD"
                    if head_file.is_file():
                        raw = head_file.read_text(encoding="utf-8", errors="ignore").strip()
                        if raw.startswith("ref: refs/heads/"):
                            branch = raw[len("ref: refs/heads/"):]
                        elif raw:
                            branch = raw[:7]
                        break
            except Exception:
                branch = ""
        if branch:
            short = branch if len(branch) <= 22 else branch[:19] + "..."
            self.git_pill.setText(f"git · {short}")
            self.git_pill.setToolTip(f"{tr('Активна Git-гілка робочої папки')}: {branch}")
            self.git_pill.show()
        else:
            self.git_pill.hide()

    def retranslate_ui(self):
        self.menu_btn.setToolTip(tr("Дії з чатом"))
        self.workspace_btn.setToolTip(tr("Робоча папка проекту · клік для вибору"))
        self.search_btn.setToolTip(tr("Пошук у чаті") + " · Ctrl+F")
        self.pins_btn.setToolTip(tr("Закріплені повідомлення в чаті"))
        self.zen_btn.setToolTip(tr("Дзен-режим фокусу") + " · Ctrl+Shift+Z")
        self.export_btn.setToolTip(tr("Експорт або поділитися чатом"))
        self.cloud_btn.setToolTip(tr("Выгрузить чат в облако и продолжить в Telegram"))
        if self.title_lbl.text() in ("Новый чат", "Новий чат", "New Chat", "New chat", "Yeni Sohbet", "Yeni sohbet", ""):
            self.title_lbl.setText(tr("Новый чат"))

    def set_title(self, title: str):
        raw = str(title or "").strip()
        if not raw or raw == "Новый чат":
            clean = tr("Новый чат")
        else:
            clean = raw
        if len(clean) > 50:
            clean = clean[:47] + "..."
        self.title_lbl.setText(clean)

    def set_pin_count(self, count: int):
        n = max(0, int(count or 0))
        self.pins_btn.setText(str(n))
        self.pins_btn.setVisible(n > 0)

    def set_workspace(self, path: str):
        if not path:
            self.workspace_btn.setText(tr("Выбрать папку"))
            self.workspace_btn.setToolTip(tr("Робоча папка проекту · клік для вибору"))
            self._refresh_git_branch("")
            return
        p = Path(path)
        name = p.name or str(path)
        self.workspace_btn.setText(name)
        self.workspace_btn.setToolTip(str(path))
        self._refresh_git_branch(str(path))
