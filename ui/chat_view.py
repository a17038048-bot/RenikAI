import html
import json
import math
import re
import time
from functools import lru_cache
from PySide6.QtCore import Qt, QTimer, QElapsedTimer, QPropertyAnimation, QEasingCurve, QPoint, Signal, QEvent, QPointF, QRect, QRectF
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF, QRadialGradient
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QLabel, QVBoxLayout, QHBoxLayout, QWidget, QScrollArea,
    QScrollBar, QSizePolicy, QToolButton, QPushButton, QGraphicsOpacityEffect,
    QAbstractButton, QLineEdit, QTextEdit, QPlainTextEdit,
)

try:
    from shiboken6 import Shiboken

    def widget_alive(widget):
        """True while the underlying C++ widget has not been deleted."""
        return widget is not None and Shiboken.isValid(widget)
except Exception:  # pragma: no cover - shiboken always ships with PySide6
    def widget_alive(widget):
        return widget is not None

from core import links
from core.error_text import humanize
from i18n import tr
from ui import anim
from ui.hud_chrome import GlowHoverOverlay
from ui.icons import decorate, icon, resource_path
from ui.smooth_scroll import install_smooth_scroll
from ui.theme_engine import accent_quad, PALETTES, relative_luminance


MIN_BUBBLE_WIDTH = 190
USER_BUBBLE_LIMIT = 720
BUBBLE_CHROME = 46
BODY_SIDE_MARGIN = 44

CODE_BLOCK_STYLE = (
    "background:#0c0f16;padding:10px 14px;border-radius:8px;white-space:pre-wrap;"
    "border:1px solid rgba(255,255,255,0.07);"
    "color:#e2e8f0;font-family:'Cascadia Mono',Consolas,monospace;font-size:12px;line-height:1.5"
)
INLINE_CODE_STYLE = (
    "background:rgba(255,255,255,0.07);padding:1px 6px;border-radius:5px;"
    "border:1px solid rgba(255,255,255,0.08);"
    "font-family:'Cascadia Mono',Consolas,monospace;font-size:12px;color:#e2e8f0"
)
LINK_STYLE = "color:#6ea8fe;text-decoration:underline"
QUOTE_STYLE = (
    "background:rgba(56,189,248,0.06);border-left:3px solid #38bdf8;"
    "border-radius:6px;padding:7px 12px;margin:6px 0;color:#cbd5e1"
)
HEADING_SIZES = {1: 19, 2: 17, 3: 15, 4: 14, 5: 13, 6: 13}

# Карточки-подсказки пустого экрана: (надпись, текст для композера).
WELCOME_SUGGESTIONS = (
    ("Разобрать код", "Объясни, что делает этот код, и предложи, как его улучшить:\n\n"),
    ("Составить план", "Разложи задачу на шаги и предложи план работы: "),
    ("Найти ошибку", "Помоги найти причину ошибки. Вот что происходит: "),
    ("Кратко о тексте", "Сделай короткое резюме текста в пяти пунктах:\n\n"),
)
WELCOME_SUBTITLES = (
    "Архитектура и рефакторинг",
    "План задачи по шагам",
    "Поиск сбоя и быстрый фикс",
    "Главные тезисы коротко",
)
_CALLOUT_TYPES = {
    "NOTE": ("NOTE", "#38bdf8", "rgba(56,189,248,0.08)"),
    "TIP": ("TIP", "#34d399", "rgba(52,211,153,0.08)"),
    "IMPORTANT": ("IMPORTANT", "#c084fc", "rgba(192,132,252,0.09)"),
    "WARNING": ("WARNING", "#fbbf24", "rgba(251,191,36,0.08)"),
    "CAUTION": ("CAUTION", "#f87171", "rgba(248,113,113,0.09)"),
}

_FENCE_RE = re.compile(r"```([A-Za-z0-9_+.-]*)\n?(.*?)```", re.S)
_OPEN_FENCE_RE = re.compile(r"```([A-Za-z0-9_+.-]*)\n?(.*)\Z", re.S)
_BLOCK_HINT_RE = re.compile(r"^[ \t]*(#{1,6} |[-*+•] |\d{1,3}[.)] |&gt;|.*\|.*\||(?:[-*_][ \t]*){3,}$)", re.M)
_HR_RE = re.compile(r"^(?:[-*_][ \t]*){3,}$")
_TABLE_SEP_RE = re.compile(r"^\|?[ \t]*:?-{2,}:?[ \t]*(\|[ \t]*:?-{2,}:?[ \t]*)+\|?$")
_HEAD_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_QUOTE_RE = re.compile(r"^(?:&gt;|>)\s?(.*)$")
_UL_RE = re.compile(r"^[-*+•]\s+(.*)$")
_OL_RE = re.compile(r"^(\d{1,3})[.)]\s+(.*)$")


_SYNTAX_RE = re.compile(
    r"(?P<comment>#[^\n]*|//[^\n]*)"
    r"|(?P<string>&quot;[^\n]*?&quot;|&#x27;[^\n]*?&#x27;)"
    r"|(?P<kw>\b(?:def|class|return|import|from|async|await|const|let|var|function|"
    r"if|elif|else|for|while|try|except|finally|with|as|pass|raise|yield|"
    r"True|False|None|null|true|false|export|default)\b)"
    r"|(?P<num>\b\d+(?:\.\d+)?\b)"
)


def _highlight_code(escaped_body: str, lang: str = "") -> str:
    """Single-pass lightweight syntax highlighting on already HTML-escaped code."""
    if not escaped_body:
        return ""

    def _repl(m):
        kind = m.lastgroup
        txt = m.group(0)
        if kind == "comment":
            return f'<span style="color:#64748b;font-style:italic">{txt}</span>'
        if kind == "string":
            return f'<span style="color:#86efac">{txt}</span>'
        if kind == "kw":
            return f'<span style="color:#c084fc;font-weight:600">{txt}</span>'
        if kind == "num":
            return f'<span style="color:#fbbf24">{txt}</span>'
        return txt

    return _SYNTAX_RE.sub(_repl, escaped_body)


def _code_html(body, lang="", copy_idx=None):
    line_cnt = max(1, body.rstrip("\n").count("\n") + 1)
    lang_badge = html.escape(lang) if lang else "CODE"
    left = (
        '<span style="background:rgba(56,189,248,0.12);border:1px solid rgba(56,189,248,0.22);'
        'border-radius:4px;color:#7dd3fc;font-size:9.5px;font-weight:700;letter-spacing:0.6px;'
        'font-family:Consolas,monospace;text-transform:uppercase;padding:1px 6px;">%s</span>'
        '<span style="color:#64748b;font-size:10px;font-family:Consolas,monospace;">  ·  %dL</span>'
        % (lang_badge, line_cnt)
    )
    if copy_idx is not None:
        idx_i = int(copy_idx)
        right = (
            '<a href="renik-save:%d" style="color:#8ea0b8;text-decoration:none;font-size:10.5px;font-weight:600;">%s</a>'
            '<span style="color:#3b495e;font-size:10px;">  ·  </span>'
            '<a href="renik-copy:%d" style="color:#bae6fd;text-decoration:none;font-size:10.5px;font-weight:600;">%s</a>'
            % (idx_i, html.escape(tr("В файл")), idx_i, html.escape(tr("Копировать код")))
        )
    else:
        right = ""
    if lang or copy_idx is not None:
        header = (
            '<div style="background:#0f1522;border:1px solid rgba(255,255,255,0.09);border-bottom:1px solid rgba(255,255,255,0.05);'
            'border-top-left-radius:8px;border-top-right-radius:8px;padding:5px 12px;margin:6px 0 0 0">'
            '<table width="100%%" cellpadding="0" cellspacing="0"><tr>'
            '<td align="left">%s</td><td align="right">%s</td>'
            '</tr></table></div>' % (left, right)
        )
        block_style = CODE_BLOCK_STYLE + ";margin:0;border-top:0;border-top-left-radius:0;border-top-right-radius:0"
    else:
        header = ""
        block_style = CODE_BLOCK_STYLE
    return '%s<pre style="%s">%s</pre>' % (header, block_style, _highlight_code(body, lang))


def _inline_markdown(text):
    """Инлайн-разметка: код, ссылки, жирный, курсив, зачёркнутый.

    Готовые фрагменты (код и ссылки) прячем в заглушки, чтобы
    последующие замены не портили их содержимое.
    """
    kept = []

    def hold(fragment):
        kept.append(fragment)
        return "\x00%d\x00" % (len(kept) - 1)

    text = re.sub(
        r"`([^`\n]+)`",
        lambda m: hold('<code style="%s">%s</code>' % (INLINE_CODE_STYLE, m.group(1))),
        text,
    )
    text = re.sub(
        r"\[([^\]\n]+)\]\(\s*((?:https?|file|mailto)[^\s)]*)\s*\)",
        lambda m: hold('<a href="%s" style="%s">%s</a>' % (m.group(2), LINK_STYLE, m.group(1))),
        text,
    )
    text = re.sub(
        r"(?<![=>])(https?://[^\s<>')]+)",
        lambda m: hold('<a href="%s" style="%s">%s</a>' % (m.group(1), LINK_STYLE, m.group(1))),
        text,
    )
    # Локальные пути — после адресов и **только** по уцелевшему тексту: к
    # этому месту код и адреса уже в заглушках, поэтому ``example.com/a.py``
    # внутри адреса сюда не попадёт. Разбор берём из ``core.links``, а не
    # своим образцом: два разбора одного и того же однажды разошлись бы, и
    # ссылкой стало бы то, что модуль ссылкой не считает.
    text = _linkify_paths(text, hold)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"~~(.+?)~~", r"<s>\1</s>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", text)
    for index, fragment in enumerate(kept):
        text = text.replace("\x00%d\x00" % index, fragment)
    return text


def _linkify_paths(text, hold):
    """Пути к файлам → ссылки. Идём с конца, чтобы смещения не поехали.

    ``hold`` — тот же приём, что у остальной разметки: готовый фрагмент
    прячется в заглушку, чтобы ``**жирный**`` ниже его не тронул. Замена
    идёт в обратном порядке нарочно: подстановка меняет длину строки, и
    все смещения после неё съехали бы — а ссылка, ведущая на строку ниже,
    хуже отсутствующей ссылки.
    """
    found = [link for link in links.find_links(text) if link["kind"] == "file"]
    out = text
    for link in reversed(found):
        anchor = '<a href="%s" style="%s">%s</a>' % (
            html.escape(link["href"], quote=True), LINK_STYLE,
            html.escape(link["raw"]))
        out = out[:link["start"]] + hold(anchor) + out[link["end"]:]
    return out


def _split_row(line):
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [cell.strip() for cell in body.split("|")]


def _table_html(header, rows):
    head = "".join(
        '<td bgcolor="#1c2230" style="padding:6px 10px;color:#f0f4fc;border:1px solid #39465a"><b>%s</b></td>' % _inline_markdown(cell)
        for cell in header
    )
    body = []
    for r_idx, row in enumerate(rows):
        cells = list(row) + [""] * max(0, len(header) - len(row))
        bg = "#11141c" if (r_idx % 2 == 0) else "#151924"
        body.append(
            "<tr>%s</tr>"
            % "".join(
                '<td bgcolor="%s" style="padding:6px 10px;color:#dbe2ef;border:1px solid #283040">%s</td>' % (bg, _inline_markdown(cell))
                for cell in cells[: len(header)]
            )
        )
    return (
        '<table border="0" cellspacing="0" cellpadding="0"'
        ' style="margin:8px 0;border-collapse:collapse;border:1px solid #39465a;border-top:1.5px solid #7a8aa8;border-radius:6px"><tr>%s</tr>%s</table>' % (head, "".join(body))
    )


def _render_blocks(chunk, bullet=""):
    """Блочная разметка: заголовки, списки, таблицы, цитаты, разделители.

    ``bullet`` — цвет маркера списка. В rich text Qt нет `list-style-type`,
    поэтому круглая точка браузера заменяется символом-ромбом (ТЗ, раздел В).
    """
    out = []
    para = []
    mode = [None]

    def flush_para():
        if para:
            out.append('<div style="margin:0 0 7px 0">%s</div>' % "<br>".join(para))
            del para[:]

    def close_list():
        if mode[0]:
            out.append("</%s>" % mode[0])
            mode[0] = None

    def open_list(kind):
        if mode[0] != kind:
            close_list()
            out.append('<%s style="margin:2px 0 8px 0;-qt-list-indent:1">' % kind)
            mode[0] = kind

    lines = chunk.split("\n")
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            flush_para()
            close_list()
            continue
        # Таблица: строка с трубами плюс строка-разделитель сразу за ней.
        if "|" in line and index < len(lines) and _TABLE_SEP_RE.match(lines[index].strip()):
            flush_para()
            close_list()
            header = _split_row(line)
            index += 1
            rows = []
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                rows.append(_split_row(lines[index]))
                index += 1
            out.append(_table_html(header, rows))
            continue
        if _HR_RE.match(line):
            flush_para()
            close_list()
            out.append('<hr style="border:0;border-top:1px solid rgba(130,150,180,0.35);margin:10px 0">')
            continue
        found = _HEAD_RE.match(line)
        if found:
            flush_para()
            close_list()
            size = HEADING_SIZES.get(len(found.group(1)), 14)
            out.append(
                '<div style="font-size:%dpx;font-weight:700;margin:11px 0 4px 0">%s</div>'
                % (size, _inline_markdown(found.group(2)))
            )
            continue
        found = _QUOTE_RE.match(line)
        if found:
            flush_para()
            close_list()
            q_body = found.group(1)
            cm = re.match(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$", q_body, re.I)
            if cm:
                c_title, c_col, c_bg = _CALLOUT_TYPES[cm.group(1).upper()]
                rest_html = _inline_markdown(cm.group(2)) if cm.group(2).strip() else ""
                body_part = f'<div style="margin-top:3px;color:#cbd5e1;">{rest_html}</div>' if rest_html else ""
                out.append(
                    f'<div style="background:{c_bg};border-left:3px solid {c_col};border-radius:7px;'
                    f'padding:8px 12px;margin:7px 0;">'
                    f'<div style="color:{c_col};font-size:10.5px;font-weight:700;letter-spacing:0.6px;'
                    f'font-family:\'Cascadia Mono\',Consolas,monospace;">{c_title}</div>'
                    f'{body_part}</div>'
                )
            else:
                out.append('<div style="%s">%s</div>' % (QUOTE_STYLE, _inline_markdown(q_body)))
            continue
        found = _UL_RE.match(line)
        if found:
            flush_para()
            close_list()
            # Ромб вместо круглой точки: Qt не умеет list-style-type, поэтому
            # маркер — символ, а не стиль списка. Отступ слева даёт div.
            marker = ('<span style="color:%s">◆</span>' % bullet) if bullet else "◆"
            out.append('<div style="margin:1px 0 1px 6px">%s&nbsp;&nbsp;%s</div>'
                       % (marker, _inline_markdown(found.group(1))))
            continue
        found = _OL_RE.match(line)
        if found:
            flush_para()
            open_list("ol")
            out.append("<li>%s</li>" % _inline_markdown(found.group(2)))
            continue
        close_list()
        para.append(_inline_markdown(line))
    flush_para()
    close_list()
    return "".join(out)


@lru_cache(maxsize=256)
def _render_markdown_cached(text_val: str, bullet: str = ""):
    value = html.escape(text_val)
    pieces = []
    position = 0
    for match in _FENCE_RE.finditer(value):
        pieces.append(("text", value[position:match.start()], ""))
        pieces.append(("code", match.group(2), match.group(1)))
        position = match.end()
    tail = value[position:]
    unclosed = _OPEN_FENCE_RE.search(tail) if "```" in tail else None
    if unclosed:
        pieces.append(("text", tail[:unclosed.start()], ""))
        pieces.append(("code", unclosed.group(2), unclosed.group(1)))
    else:
        pieces.append(("text", tail, ""))
    parts = []
    cached_blocks = []
    cached_langs = []
    for kind, body, lang in pieces:
        if kind == "code":
            c_idx = len(cached_blocks)
            cached_blocks.append(html.unescape(body))
            cached_langs.append(str(lang or ""))
            parts.append(_code_html(body, lang, copy_idx=c_idx))
            continue
        if not body.strip():
            continue
        if _BLOCK_HINT_RE.search(body):
            parts.append(_render_blocks(body, bullet))
        else:
            parts.append(_inline_markdown(body.strip("\n")).replace("\n", "<br>"))
    return "".join(parts), tuple(cached_blocks), tuple(cached_langs)


def render_markdown(text, bullet="", code_blocks=None, code_langs=None):
    """Markdown → упрощённый HTML для QLabel.

    Поддержаны блоки кода (в том числе незакрытые во время стрима),
    заголовки, маркированные и нумерованные списки, цитаты, разделители,
    ссылки и инлайн-разметка.
    """
    rendered_html, cached_blocks, cached_langs = _render_markdown_cached(
        str(text or ""), str(bullet or "")
    )
    if isinstance(code_blocks, list):
        code_blocks.extend(cached_blocks)
        if isinstance(code_langs, list):
            code_langs.extend(cached_langs)
        return rendered_html
    if not cached_blocks:
        return rendered_html
    # Preserve original copy_idx=None omission when code_blocks list is not requested.
    return _render_markdown_no_copy_buttons(str(text or ""), str(bullet or ""))


@lru_cache(maxsize=64)
def _render_markdown_no_copy_buttons(text_val: str, bullet: str = ""):
    value = html.escape(text_val)
    pieces = []
    position = 0
    for match in _FENCE_RE.finditer(value):
        pieces.append(("text", value[position:match.start()], ""))
        pieces.append(("code", match.group(2), match.group(1)))
        position = match.end()
    tail = value[position:]
    unclosed = _OPEN_FENCE_RE.search(tail) if "```" in tail else None
    if unclosed:
        pieces.append(("text", tail[:unclosed.start()], ""))
        pieces.append(("code", unclosed.group(2), unclosed.group(1)))
    else:
        pieces.append(("text", tail, ""))
    parts = []
    for kind, body, lang in pieces:
        if kind == "code":
            parts.append(_code_html(body, lang, copy_idx=None))
            continue
        if not body.strip():
            continue
        if _BLOCK_HINT_RE.search(body):
            parts.append(_render_blocks(body, bullet))
        else:
            parts.append(_inline_markdown(body.strip("\n")).replace("\n", "<br>"))
    return "".join(parts)


def _tool_icon_name(name: str) -> str:
    """Підбір назви векторної SVG-іконки для інструменту в стилі Google Antigravity."""
    n = (name or "").lower()
    if any(k in n for k in ("web", "browse", "url", "http", "fetch", "net")):
        return "globe"
    if any(k in n for k in ("image", "photo", "pic", "vision", "screenshot", "screen")):
        return "camera"
    if any(k in n for k in ("code", "eval", "python", "script")):
        return "code"
    if any(k in n for k in ("bash", "cmd", "terminal", "exec", "run", "process")):
        return "wrench"
    if any(k in n for k in ("read", "file", "doc", "list", "search", "find", "cat", "view", "session")):
        return "book"
    return "wrench"


def _tool_icon(name: str) -> str:
    """Повертає HTML <img> тег із векторною SVG-іконкою без емодзі."""
    icon_name = _tool_icon_name(name)
    svg_path = str(resource_path(f"assets/icons/{icon_name}.svg")).replace("\\", "/")
    return f'<img src="{svg_path}" width="14" height="14" style="vertical-align:middle;">'


def _mini_fibonacci_sphere(n: int = 22) -> list[tuple[float, float, float]]:
    """Precomputed 3D unit-sphere Fibonacci lattice for Antigravity dot-sphere icon."""
    pts: list[tuple[float, float, float]] = []
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(n):
        y = 1.0 - (i / float(max(1, n - 1))) * 2.0
        r = math.sqrt(max(0.0, 1.0 - y * y))
        theta = golden * i
        pts.append((math.cos(theta) * r, y, math.sin(theta) * r))
    return pts


_SPINNER_POINTS = _mini_fibonacci_sphere(22)


class DottedOrbSpinner(QWidget):
    """Анимированная 3D-сфера из точек в стиле Google Antigravity (`Thinking...`)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._step = 0

    def step(self):
        self._step = (self._step + 1) % 3600
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius = min(cx, cy) - 1.6
        angle_y = self._step * 0.24
        angle_x = 0.42 + 0.14 * math.sin(self._step * 0.09)
        cy_cos, cy_sin = math.cos(angle_y), math.sin(angle_y)
        cx_cos, cx_sin = math.cos(angle_x), math.sin(angle_x)

        projected: list[tuple[float, float, float]] = []
        for ox, oy, oz in _SPINNER_POINTS:
            x1 = ox * cy_cos + oz * cy_sin
            z1 = -ox * cy_sin + oz * cy_cos
            y2 = oy * cx_cos - z1 * cx_sin
            z2 = oy * cx_sin + z1 * cx_cos
            projected.append((z2, cx + x1 * radius, cy + y2 * radius))

        projected.sort(key=lambda item: item[0])
        painter.setPen(Qt.NoPen)
        for z_val, px, py in projected:
            depth = (z_val + 1.0) * 0.5  # 0 (back) .. 1 (front)
            alpha = int(55 + 190 * (depth ** 1.25))
            dot_r = 0.65 + 0.62 * depth
            # Muted cool slate in back -> luminous ice-white at front
            r_col = int(120 + 130 * depth)
            g_col = int(138 + 114 * depth)
            b_col = int(162 + 93 * depth)
            painter.setBrush(QColor(r_col, g_col, b_col, max(40, min(255, alpha))))
            painter.drawEllipse(QPointF(px, py), dot_r, dot_r)
        painter.end()


class ThinkingShimmerLabel(QLabel):
    """Метка статуса мышления с бегущим световым переливом как в Antigravity (`Thinking... >`)."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._shimmer_pos = 0.0
        self._shimmer_active = False
        self._shimmer_text = ""
        self.setCursor(Qt.PointingHandCursor)

    def set_shimmer_text(self, text: str, active: bool = True, step: int = 0):
        clean = str(text or "")
        self._shimmer_text = clean
        self._shimmer_active = bool(active)
        self._shimmer_pos = ((step * 0.055) % 1.8) - 0.4
        if self.text() != clean:
            super().setText(clean)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        if not self._shimmer_active or not self._shimmer_text:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setFont(self.font())
        rect = self.contentsRect()
        w = max(1, rect.width())
        c = self._shimmer_pos
        grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
        base = QColor("#7c8798")
        peak = QColor("#f8fafc")
        band = 0.24
        grad.setColorAt(0.0, base)
        if 0.0 < c - band < 1.0:
            grad.setColorAt(c - band, base)
        if 0.0 <= c <= 1.0:
            grad.setColorAt(c, peak)
        elif c < 0.0 and c + band > 0.0:
            grad.setColorAt(0.0, QColor("#cbd5e1"))
        elif c > 1.0 and c - band < 1.0:
            grad.setColorAt(1.0, QColor("#cbd5e1"))
        if 0.0 < c + band < 1.0:
            grad.setColorAt(c + band, base)
        grad.setColorAt(1.0, base)
        painter.setPen(QPen(QBrush(grad), 0))
        painter.drawText(rect, int(Qt.AlignVCenter | Qt.AlignLeft), self._shimmer_text)
        painter.end()


def _parse_todo_steps(body: str) -> list[dict]:
    """Parse markdown checklist lines from <todo> blocks into Antigravity step dicts."""
    steps: list[dict] = []
    for raw in str(body or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        status = "pending"
        text = line
        m_box = re.match(r"^(?:[-*]|\d+[.)])?\s*\[([ xX~!/\-])\]\s*(.+)$", line)
        if m_box:
            mark = m_box.group(1).lower()
            text = m_box.group(2).strip()
            if mark == "x":
                status = "done"
            elif mark in ("~", "/"):
                status = "in_progress"
            elif mark == "!":
                status = "failed"
            elif mark == "-":
                status = "skipped"
        else:
            text = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", line).strip()
        if text:
            steps.append({"title": text, "status": status})
    return steps


class _StepStatusGlyph(QWidget):
    """Vector step status indicator matching Antigravity checklist (check / active dots / circle)."""

    def __init__(self, status: str = "pending", parent=None):
        super().__init__(parent)
        self._status = str(status or "pending").lower()
        self.setFixedSize(16, 16)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = 8.0, 8.0
        st = self._status
        if st == "done":
            col = QColor("#8ea3bf")
            p.setPen(QPen(col, 1.3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
            p.setPen(QPen(col, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(5.2, 8.2), QPointF(7.2, 10.2))
            p.drawLine(QPointF(7.2, 10.2), QPointF(10.8, 5.8))
        elif st == "in_progress":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#cbd5e1"))
            for dx in (-2.4, 0.8):
                for dy in (-3.2, -0.4, 2.4):
                    p.drawEllipse(QPointF(cx + dx + 0.6, cy + dy + 0.4), 1.05, 1.05)
        elif st == "failed":
            col = QColor("#f87171")
            p.setPen(QPen(col, 1.3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
            p.drawLine(QPointF(5.5, 5.5), QPointF(10.5, 10.5))
            p.drawLine(QPointF(10.5, 5.5), QPointF(5.5, 10.5))
        elif st == "skipped":
            col = QColor("#64748b")
            p.setPen(QPen(col, 1.2))
            p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
            p.drawLine(QPointF(5.2, 8.0), QPointF(10.8, 8.0))
        else:
            col = QColor("#64748b")
            p.setPen(QPen(col, 1.25))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(2.5, 2.5, 11.0, 11.0))
        p.end()


class _PlanCardWidget(QFrame):
    """Bordered Antigravity-style live step checklist card inside ProcessPanel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("processPlanCard")
        self.setStyleSheet(
            "QFrame#processPlanCard {"
            "background: rgba(11, 14, 21, 224);"
            "border: 1px solid rgba(255, 255, 255, 0.085);"
            "border-radius: 10px;"
            "}"
        )
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(12, 9, 12, 9)
        self._lay.setSpacing(6)
        self._title_lbl = QLabel()
        self._title_lbl.setStyleSheet(
            "color:#9fb0c8;font-size:11px;font-weight:700;background:transparent;"
        )
        self._title_lbl.hide()
        self._lay.addWidget(self._title_lbl)
        self._rows_host = QWidget()
        self._rows_host.setStyleSheet("background:transparent;")
        self._rows_lay = QVBoxLayout(self._rows_host)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(5)
        self._lay.addWidget(self._rows_host)
        self._steps: list[dict] = []
        self.hide()

    def set_steps(self, steps: list[dict], title: str = "") -> None:
        cleaned = []
        for s in (steps or []):
            if isinstance(s, dict):
                t = str(s.get("title") or "").strip()
                st = str(s.get("status") or "pending").strip().lower()
                if t:
                    cleaned.append({"title": t, "status": st})
        self._steps = cleaned
        while self._rows_lay.count():
            ch = self._rows_lay.takeAt(0)
            w = ch.widget() if ch is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if not cleaned:
            self.hide()
            return
        clean_title = str(title or "").strip()
        if clean_title:
            self._title_lbl.setText(clean_title)
            self._title_lbl.show()
        else:
            self._title_lbl.hide()

        for item in cleaned:
            row_w = QWidget()
            r_lay = QHBoxLayout(row_w)
            r_lay.setContentsMargins(0, 1, 0, 1)
            r_lay.setSpacing(9)
            glyph = _StepStatusGlyph(item["status"], row_w)
            r_lay.addWidget(glyph, 0, Qt.AlignVCenter)
            lbl = QLabel(item["title"])
            lbl.setWordWrap(True)
            st = item["status"]
            if st == "in_progress":
                col = "#eef2f8"
                weight = "600"
            elif st == "done":
                col = "#93a3b8"
                weight = "400"
            else:
                col = "#7e8ea5"
                weight = "400"
            lbl.setStyleSheet(
                f"color:{col};font-size:12px;font-weight:{weight};background:transparent;"
            )
            r_lay.addWidget(lbl, 1)
            self._rows_lay.addWidget(row_w)
        self.show()


class AskUserCard(QFrame):
    """Inline interactive multi-choice question card (Antigravity ask_user style)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("askUserCard")
        self.setStyleSheet(
            "QFrame#askUserCard {"
            "background: rgba(14, 19, 29, 238);"
            "border: 1px solid rgba(125, 211, 252, 0.24);"
            "border-radius: 12px;"
            "}"
        )
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(14, 12, 14, 12)
        self._lay.setSpacing(10)
        self._submit_cb = None
        self._question_controls: list[dict] = []
        self.hide()

    def present(self, questions: list[dict], on_done) -> None:
        self._submit_cb = on_done
        self._question_controls.clear()
        while self._lay.count():
            ch = self._lay.takeAt(0)
            w = ch.widget() if ch is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            sub = ch.layout() if ch is not None else None
            if sub is not None:
                while sub.count():
                    sc = sub.takeAt(0)
                    sw = sc.widget() if sc is not None else None
                    if sw is not None:
                        sw.hide()
                        sw.setParent(None)
                        sw.deleteLater()

        head = QLabel(tr("Уточняющие вопросы"))
        head.setStyleSheet("color:#7dd3fc;font-size:11.5px;font-weight:700;background:transparent;")
        self._lay.addWidget(head)

        btn_css = (
            "QPushButton { background:rgba(255,255,255,0.04);color:#dce5f2;"
            "border:1px solid rgba(255,255,255,0.10);border-radius:9px;"
            "padding:5px 11px;font-size:12px;text-align:left; }"
            "QPushButton:hover { background:rgba(255,255,255,0.09);border-color:rgba(125,211,252,0.45); }"
            "QPushButton:checked { background:rgba(56,189,248,0.18);border-color:#38bdf8;color:#ffffff;font-weight:600; }"
        )

        for idx, q in enumerate(questions[:4], 1):
            q_text = str(q.get("question") or "").strip()
            options = [str(x).strip() for x in (q.get("options") or []) if str(x).strip()]
            multi = bool(q.get("multi_select", False))
            ql = QLabel(f"{idx}. {q_text}")
            ql.setWordWrap(True)
            ql.setStyleSheet("color:#f1f5f9;font-size:12.5px;font-weight:600;background:transparent;")
            self._lay.addWidget(ql)

            opt_buttons: list[QPushButton] = []
            opts_col = QVBoxLayout()
            opts_col.setSpacing(5)
            for opt in options[:6]:
                btn = QPushButton(opt)
                btn.setCheckable(True)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet(btn_css)
                if not multi:
                    btn.clicked.connect(
                        lambda checked, group=opt_buttons, me=btn: [
                            b.setChecked(False) for b in group if b is not me and checked
                        ]
                    )
                opts_col.addWidget(btn)
                opt_buttons.append(btn)
            self._lay.addLayout(opts_col)

            custom = QLineEdit()
            custom.setPlaceholderText(tr("Свой вариант (необязательно)..."))
            custom.setStyleSheet(
                "QLineEdit { background:rgba(8,11,18,230);color:#eef2f8;"
                "border:1px solid rgba(255,255,255,0.10);border-radius:8px;padding:5px 9px;font-size:12px; }"
                "QLineEdit:focus { border:1px solid #38bdf8; }"
            )
            self._lay.addWidget(custom)
            self._question_controls.append({
                "question": q_text,
                "buttons": opt_buttons,
                "custom": custom,
            })

        foot = QHBoxLayout()
        foot.addStretch(1)
        skip_btn = QPushButton(tr("Пропустить"))
        skip_btn.setCursor(Qt.PointingHandCursor)
        skip_btn.setStyleSheet(
            "QPushButton { background:rgba(255,255,255,0.04);color:#94a3b8;border:1px solid rgba(255,255,255,0.08);"
            "border-radius:9px;padding:6px 12px;font-size:12px; }"
            "QPushButton:hover { color:#f1f5f9;background:rgba(255,255,255,0.08); }"
        )
        skip_btn.clicked.connect(lambda: self._finish(skipped=True))
        foot.addWidget(skip_btn)

        send_btn = QPushButton(tr("Отправить ответ"))
        send_btn.setCursor(Qt.PointingHandCursor)
        send_btn.setStyleSheet(
            "QPushButton { background:#38bdf8;color:#06121f;border:none;border-radius:9px;"
            "padding:6px 14px;font-size:12px;font-weight:700; }"
            "QPushButton:hover { background:#7dd3fc; }"
        )
        send_btn.clicked.connect(lambda: self._finish(skipped=False))
        foot.addWidget(send_btn)
        self._lay.addLayout(foot)
        self.show()

    def _finish(self, skipped: bool = False) -> None:
        answers = []
        summary_parts = []
        for entry in self._question_controls:
            chosen = [b.text() for b in entry["buttons"] if b.isChecked()]
            custom_txt = entry["custom"].text().strip()
            if custom_txt:
                chosen.append(custom_txt)
            answers.append({
                "question": entry["question"],
                "selected": chosen,
                "skipped": bool(skipped),
            })
            if chosen:
                summary_parts.append(f"{entry['question']} -> {', '.join(chosen)}")
        while self._lay.count():
            ch = self._lay.takeAt(0)
            w = ch.widget() if ch is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            sub = ch.layout() if ch is not None else None
            if sub is not None:
                while sub.count():
                    sc = sub.takeAt(0)
                    sw = sc.widget() if sc is not None else None
                    if sw is not None:
                        sw.hide()
                        sw.setParent(None)
                        sw.deleteLater()
        done_txt = (
            tr("Вопросы пропущены пользователем")
            if skipped or not summary_parts
            else tr("Ответ отправлен: ") + " · ".join(summary_parts)
        )
        done_lbl = QLabel(done_txt)
        done_lbl.setWordWrap(True)
        done_lbl.setStyleSheet("color:#93c5fd;font-size:11.5px;font-weight:600;background:transparent;")
        self._lay.addWidget(done_lbl)
        cb = self._submit_cb
        self._submit_cb = None
        if callable(cb):
            cb({"skipped": bool(skipped), "answers": answers})


class ProcessPanel(QFrame):
    """Ход работы агента: фаза, живой поток мыслей и список действий.

    Панель по умолчанию была свёрнута, поэтому вызовы инструментов и
    рассуждения модели пользователь просто не видел — он видел только итог,
    который агент писал сам про себя. Отсюда и жалоба «пишет, что сделал, а не
    сделал»: доказательств работы на экране не было.

    Теперь панель раскрывается сама, пока идёт работа, показывает фазу с
    секундомером, стримит рассуждения по мере поступления (а не выдаёт их
    куском раз в 220 символов) и считает выполненные действия прямо в
    заголовке — чтобы даже свёрнутая панель говорила, что работа идёт.
    """

    def __init__(self):
        super().__init__()
        self.setObjectName("processPanel")
        self.lines = []
        self.action_count = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)

        self.plan_card = _PlanCardWidget(self)
        lay.addWidget(self.plan_card)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(6)

        self.spinner = DottedOrbSpinner(self)
        header_row.addWidget(self.spinner, 0, Qt.AlignVCenter)

        self.live = ThinkingShimmerLabel()
        self.live.setObjectName("processLive")
        self.live.setProperty("muted", True)
        self.live.setStyleSheet("color: #cbd5e1; font-size: 12.5px; font-weight: 500; padding: 0 2px;")
        header_row.addWidget(self.live, 0, Qt.AlignVCenter)

        self.toggle = QToolButton()
        self.toggle.setText("›")
        self.toggle.setToolTip(tr("Детали мыслей и вызовов"))
        self.toggle.setCheckable(True)
        self.toggle.setChecked(False)
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setStyleSheet("""
            QToolButton {
                background: transparent;
                border: none;
                color: #8b949e;
                font-size: 13px;
                font-weight: 600;
                padding: 1px 4px;
            }
            QToolButton:hover {
                color: #f8fafc;
            }
        """)
        self.toggle.clicked.connect(self.switch)
        self.live.clicked.connect(self.toggle.click)
        header_row.addWidget(self.toggle, 0, Qt.AlignVCenter)
        header_row.addStretch(1)

        lay.addLayout(header_row)

        # Живая мысль: то, что модель думает прямо сейчас. Отдельная строка, а
        # не часть списка — она меняется на каждом куске рассуждений и не
        # должна оседать в истории десятками обрывков.
        self.thought = QLabel()
        self.thought.setObjectName("processThought")
        self.thought.setWordWrap(True)
        self.thought.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.thought.hide()
        lay.addWidget(self.thought)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.details.setProperty("muted", True)
        self.details.hide()
        lay.addWidget(self.details)
        self.live_timer = QTimer(self)
        # 60 ms keeps the progress bar smooth while cutting repaints in half
        # versus the previous 30 ms tick during long streaming responses.
        self.live_timer.setInterval(60)
        self.live_timer.timeout.connect(self._animate_live)
        self.elapsed = QElapsedTimer()
        self._start_wall_time = None
        self.phase = tr("Анализирую запрос")
        self.frame = 0
        # Вызывается, когда панель свернул/развернул сам пользователь (не код).
        self.on_user_toggle = None
        self.hide()

    def _get_elapsed_seconds(self) -> float:
        if getattr(self, "_start_wall_time", None) is not None:
            return max(0.0, time.time() - self._start_wall_time)
        if hasattr(self, "elapsed") and self.elapsed.isValid():
            return self.elapsed.elapsed() / 1000.0
        return 0.0

    def start_live(self, phase="Анализирую запрос", open_panel=True, started_at=None):
        self.phase = phase
        self.frame = 0
        if started_at is not None:
            self._start_wall_time = float(started_at)
        elif self._start_wall_time is None:
            self._start_wall_time = time.time()
        self.elapsed.start()
        self.spinner.show()
        self.live.show()
        self.show()
        if open_panel:
            self.set_open(True)
        self.live_timer.start()
        self._animate_live()

    def set_phase(self, phase):
        self.phase = phase
        if not self.live_timer.isActive():
            self.start_live(phase, open_panel=False)

    def _animate_live(self):
        self.frame += 1
        self.spinner.step()
        seconds = self._get_elapsed_seconds()
        if seconds >= 60:
            sec_text = f"{int(seconds // 60)}m {int(seconds % 60)}s"
        else:
            sec_text = f"{int(seconds)} с"
        self._last_time_str = sec_text
        phase_label = self.phase
        if phase_label in ("Анализирую запрос", "Аналізую запит", "Думаю", "Thinking..."):
            phase_label = tr("Думаю...")
        else:
            phase_label = tr(str(phase_label or "Думаю..."))
        if hasattr(self.live, "set_shimmer_text"):
            self.live.set_shimmer_text(f"{phase_label}  {sec_text}", active=True, step=self.frame)
        else:
            self.live.setText(
                f'<span style="color:#e2e8f0;font-size:12px;font-weight:500;">{phase_label}  {sec_text}</span>'
            )

    def stop_live(self):
        self.live_timer.stop()
        self.spinner.hide()
        if hasattr(self.live, "set_shimmer_text"):
            self.live.set_shimmer_text("", active=False, step=0)
        if hasattr(self, "_last_time_str"):
            self.live.setText(f'<span style="color:#8b949e;font-size:11px;">{tr("Завершено")} · {self._last_time_str}</span>')
        self.clear_thought()
        self._sync_toggle_label()
        if not self.lines and not getattr(self.plan_card, "_steps", []):
            self.hide()

    def set_plan_steps(self, steps: list[dict], title: str = ""):
        self.plan_card.set_steps(steps, title=title)
        if steps:
            self.show()

    def switch(self, opened):
        """Свернуть или развернуть содержимое (клик по заголовку)."""
        self.set_open(opened)
        if self.on_user_toggle is not None:
            try:
                self.on_user_toggle(bool(opened))
            except Exception:
                # Чужой колбэк не должен ломать отрисовку панели.
                pass

    def set_open(self, opened):
        """Открыть/закрыть панель без обхода через клик."""
        opened = bool(opened)
        if self.toggle.isChecked() != opened:
            self.toggle.setChecked(opened)
        self.details.setVisible(opened)
        self.toggle.setText("▾" if opened else "▸")
        self._sync_toggle_label()

    def set_action_count(self, count):
        """Задать число выполненных действий (обновляет и заголовок)."""
        try:
            self.action_count = max(0, int(count or 0))
        except (TypeError, ValueError):
            self.action_count = 0
        self._sync_toggle_label()

    def _sync_toggle_label(self):
        """Заголовок показывает, сколько действий уже сделано и время работы."""
        arrow = "▾" if self.toggle.isChecked() else "▸"
        base_title = f"{arrow}  {tr('Мысли')}"
        if self.action_count:
            self.toggle.setText(tr("%s  ·  действий: %d") % (base_title, self.action_count))
        else:
            self.toggle.setText(base_title)

    def set_thought(self, text):
        """Показать текущую мысль модели, не откладывая её в историю."""
        text = " ".join(str(text or "").split())
        if not text:
            self.clear_thought()
            return
        if len(text) > 600:
            text = text[-600:]
        self.thought.setText(text)
        self.thought.show()
        self.show()

    def clear_thought(self):
        self.thought.clear()
        self.thought.hide()

    def refresh(self):
        """Перерисовать список из `self.lines` в виде Antigravity карточек."""
        if self.lines:
            rendered_parts = []
            for line in self.lines:
                line_str = str(line).strip()
                m = re.match(r"^\*\*([^*]+)\*\*\s*—\s*(.*)$", line_str, re.DOTALL)
                if m:
                    t_name = m.group(1).strip()
                    t_body = m.group(2).strip()
                    icon_glyph = _tool_icon(t_name)
                    sub_lines = []
                    main_body = []
                    for bl in t_body.splitlines():
                        bl = bl.strip()
                        if bl.startswith("- `") or bl.startswith("* `") or bl.startswith("- "):
                            sub_lines.append(html.escape(bl))
                        else:
                            main_body.append(html.escape(bl))
                    main_summary = " ".join(main_body)
                    details_html = "<br>".join(sub_lines)
                    sub = f'<div style="color:#8b949e; font-size:11px; margin-top:3px;">{details_html}</div>' if details_html else ''
                    card = (
                        f'<table width="100%" cellpadding="7" cellspacing="0" border="0" '
                        f'style="background:#0d121c; border:1px solid rgba(255,255,255,0.075); border-radius:9px; margin:3px 0;">'
                        f'<tr>'
                        f'<td width="24" style="border:0; color:#38bdf8; font-size:13px; vertical-align:middle; text-align:center;">{icon_glyph}</td>'
                        f'<td width="114" style="border:0; color:#e7edf6; font-weight:600; font-size:11.5px; vertical-align:middle; font-family:\'Cascadia Mono\', Consolas, monospace;">{html.escape(t_name)}</td>'
                        f'<td style="border:0; color:#94a3b8; font-size:11.5px; vertical-align:middle; font-family:\'Segoe UI\', sans-serif;">{main_summary}{sub}</td>'
                        f'<td width="20" align="right" style="border:0; color:#64748b; font-size:13px; vertical-align:middle; padding-right:4px;">›</td>'
                        f'</tr>'
                        f'</table>'
                    )
                    rendered_parts.append(card)
                else:
                    rendered_parts.append(render_markdown(line_str))

            rendered = "\n".join(rendered_parts)
            self.details.setText(rendered)
            self.show()
        else:
            self.details.clear()
        self._sync_toggle_label()

    def add(self, text):
        text = str(text).strip()
        if not text:
            return
        if self.lines and self.lines[-1] == text:
            return
        self.lines.append(text)
        self.refresh()


class _ErrorAlertIcon(QWidget):
    """Crisp 20x20 anti-aliased exclamation badge inside error cards."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(20, 20)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        col = QColor("#f87171")
        p.setPen(QPen(col, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(2.5, 2.5, 15.0, 15.0))
        p.setPen(QPen(col, 1.7, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(10.0, 6.2), QPointF(10.0, 10.6))
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(10.0, 13.6), 1.0, 1.0)
        p.end()


def _parse_error_payload(text: str):
    """Return ``(title, code, summary, raw, hint)`` if text is an error, else ``None``."""
    raw = str(text or "").strip()
    if not raw:
        return None
    prefixes = (
        "Не удалось получить ответ",
        "Не вдалося отримати відповідь",
        "Задача прервана",
        "Задача перервана",
        "Ошибка провайдера",
        "Помилка провайдера",
        "Ошибка:",
        "Помилка:",
        "Error:",
        # Провайдер иногда отдаёт сообщение без обёртки — иначе карточка
        # ошибки не собиралась и в чат шёл сырой текст с номером ключа.
        "RenikAI:",
        "RenikAI :",
    )
    if not any(raw.startswith(p) for p in prefixes):
        return None
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    first = lines[0] if lines else raw
    code_m = re.search(r"\b(400|401|403|404|408|429|500|502|503|504)\b", raw)
    code = code_m.group(1) if code_m else ""
    # Сырой ответ провайдера остаётся только в «подробностях»: в основной
    # строке не должно быть ни «ключ 1:», ни JSON, ни &quot;.
    summary, hint = humanize(raw)
    title = tr("Задача перервана") if ("задач" in first.lower() or "получить ответ" in first.lower() or "отримати відповідь" in first.lower()) else tr("Помилка виконання")
    return title, code, tr(summary), raw, tr(hint) if hint else ""



class Bubble(QFrame):
    #: Нажатие на ссылку. Решение принимает окно, а не ярлык: у ярлыка нет
    #: ни рабочей папки, ни права спросить человека, а местный файл нельзя
    #: отдавать системе без этого решения.
    linkActivated = Signal(str)
    editRequested = Signal(str)
    retryRequested = Signal()
    codeCopied = Signal(str)
    saveCodeRequested = Signal(str, str)
    speakRequested = Signal(str)
    followupChosen = Signal(str)
    branchRequested = Signal(object)
    undoRequested = Signal(object)
    pinToggled = Signal(object, bool)

    def __init__(self, role, text="", attachments=None, max_width=860, branded=False,
                 accent="", config=None):
        super().__init__()
        self.role = role
        self.config = config
        # ``branded`` принимается ради совместимости вызовов и больше ни на что
        # не влияет: раньше он включал подписи «USER // TRANSMISSION» и
        # «RENIK_AI // CORE_RESPONSE» — декорацию под терминал, которая ничего
        # не сообщала о сообщении и не переводилась.
        # Цвет маркера списка. Приходит из темы (одно место — accent_rgb),
        # потому что rich text не видит QSS.
        self._accent = accent
        self.opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.opacity_effect)
        self.opacity_effect.setOpacity(0.0)
        self.entrance_animation = QPropertyAnimation(self.opacity_effect, b"opacity", self)
        self.entrance_animation.setDuration(260)
        self.entrance_animation.setStartValue(0.0)
        self.entrance_animation.setEndValue(1.0)
        self.entrance_animation.setEasingCurve(QEasingCurve.OutCubic)
        # Контекст таймера — сам пузырь. Без него вызов придёт и после того,
        # как пузырь удалили вместе с анимацией: PySide бросит «Internal C++
        # object (QPropertyAnimation) already deleted», отложит ошибку и
        # выбросит её на следующем вызове в C++ — то есть в чужой строке
        # соседнего теста. С контекстом Qt отменяет таймер вместе с пузырём.
        QTimer.singleShot(0, self, self.entrance_animation.start)
        # QGraphicsEffect forces an expensive raster indirection for every
        # repaint of the bubble. Drop it once the fade-in has finished so
        # long chats scroll and re-render fast.
        self.entrance_animation.finished.connect(self._drop_entrance_effect)
        self.setObjectName("userBubble" if role == "user" else "aiBubble")
        self._plain = ""
        self._has_rendered = False
        self._rendered_accent = None
        self.setMaximumWidth(max_width if role != "user" else min(USER_BUBBLE_LIMIT, max_width))
        self.setMinimumWidth(MIN_BUBBLE_WIDTH)
        compact = bool(self.config and hasattr(self.config, "get") and str(self.config.get("density", "")).lower() == "compact")
        lay = QVBoxLayout(self)
        pad_h = 12 if compact else 15
        pad_v = 6 if compact else 9
        lay.setContentsMargins(pad_h, pad_v, pad_h, pad_v)
        lay.setSpacing(5 if compact else 7)
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(8)
        # Подписи пузырей одинаковы во всех темах: имя автора, а не
        # псевдотерминальный ярлык.
        head_text = tr("Вы") if role == "user" else "RenikAI"
        head = QLabel(head_text)
        head.setObjectName("bubbleHeader")
        # Colour is driven by the QSS for #bubbleHeader inside #aiBubble / #userBubble.
        head_row.addWidget(head)
        head_row.addStretch(1)
        self.copy_button = QToolButton()
        self.copy_button.setObjectName("bubbleCopy")
        self.copy_button.setText(tr("Копировать"))
        self.copy_button.setCursor(Qt.PointingHandCursor)
        self.copy_button.setToolTip(tr("Скопировать текст сообщения"))
        self.copy_button.clicked.connect(self.copy_to_clipboard)
        # Место под кнопку зарезервировано всегда, иначе пузырь
        # дёргался бы по высоте при наведении мыши.
        policy = self.copy_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.copy_button.setSizePolicy(policy)
        self.copy_button.hide()
        head_row.addWidget(self.copy_button)
        if role == "user":
            self.edit_button = QToolButton()
            self.edit_button.setObjectName("bubbleEdit")
            self.edit_button.setText(tr("Редактировать"))
            self.edit_button.setCursor(Qt.PointingHandCursor)
            self.edit_button.setToolTip(tr("Редактировать сообщение"))
            self.edit_button.clicked.connect(self._request_edit)
            policy_edit = self.edit_button.sizePolicy()
            policy_edit.setRetainSizeWhenHidden(True)
            self.edit_button.setSizePolicy(policy_edit)
            self.edit_button.hide()
            head_row.addWidget(self.edit_button)
        else:
            self.edit_button = None
        self.head_wrap = QWidget()
        self.head_wrap.setLayout(head_row)
        lay.addWidget(self.head_wrap)
        self.process = ProcessPanel()
        if role != "user":
            lay.addWidget(self.process)
        self.attachment_box = QWidget()
        self.attachment_box.setObjectName("attachmentBar")
        self.attachment_layout = QVBoxLayout(self.attachment_box)
        self.attachment_layout.setContentsMargins(0, 0, 0, 0)
        self.attachment_layout.setSpacing(7)
        self.image_row = QWidget()
        self.image_layout = QHBoxLayout(self.image_row)
        self.image_layout.setContentsMargins(0, 0, 0, 0)
        self.image_layout.setSpacing(7)
        self.file_row = QWidget()
        self.file_layout = QHBoxLayout(self.file_row)
        self.file_layout.setContentsMargins(0, 0, 0, 0)
        self.file_layout.setSpacing(6)
        self.attachment_layout.addWidget(self.image_row)
        self.attachment_layout.addWidget(self.file_row)
        lay.addWidget(self.attachment_box)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.RichText)
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        # Не ``True``: иначе Qt открывает ссылку сама, и местный файл уходил
        # бы в систему мимо окна. Теперь всё нажатие идёт одним путём —
        # через ``linkActivated``.
        self._code_blocks = []
        self._code_langs = []
        self.label.setOpenExternalLinks(False)
        self.label.linkActivated.connect(self._on_label_link)
        lay.addWidget(self.label)

        self.ask_card = AskUserCard(self)
        lay.addWidget(self.ask_card)

        # Quiet editorial footer row for AI replies & Antigravity "Undo to this point" pill for user messages
        self.is_pinned = False
        self.footer_wrap = None
        self.user_footer_wrap = None
        self.undo_button = None
        if role == "user":
            self.user_footer_wrap = QWidget()
            u_row = QHBoxLayout(self.user_footer_wrap)
            u_row.setContentsMargins(0, 4, 0, 1)
            u_row.setSpacing(6)
            self.undo_button = QToolButton()
            self.undo_button.setObjectName("bubbleUndo")
            self.undo_button.setText(tr("Откатить сюда"))
            self.undo_button.setFixedHeight(23)
            self.undo_button.setCursor(Qt.PointingHandCursor)
            self.undo_button.setToolTip(tr("Откатить диалог и изменения файлов к этому сообщению"))
            self.undo_button.setStyleSheet(
                "QToolButton#bubbleUndo {"
                "background: rgba(24, 27, 35, 228);"
                "border: 1px solid rgba(255, 255, 255, 0.13);"
                "border-radius: 11px;"
                "color: #d7dfeb;"
                "font-size: 11px;"
                "font-weight: 500;"
                "padding: 0 11px;"
                "}"
                "QToolButton#bubbleUndo:hover {"
                "background: rgba(38, 44, 58, 242);"
                "border-color: rgba(125, 211, 252, 0.42);"
                "color: #f8fafc;"
                "}"
            )
            self.undo_button.clicked.connect(lambda: self.undoRequested.emit(self))
            u_row.addWidget(self.undo_button)
            u_row.addStretch(1)
            u_ts = QLabel(time.strftime("%H:%M"))
            u_ts.setStyleSheet("color:#7b8aa0;font-size:10px;background:transparent;padding-left:4px;")
            u_row.addWidget(u_ts)
            lay.addWidget(self.user_footer_wrap)
        else:
            self.footer_wrap = QWidget()
            f_row = QHBoxLayout(self.footer_wrap)
            f_row.setContentsMargins(0, 6, 0, 2)
            f_row.setSpacing(5)
            f_btn_css = (
                "QToolButton { background:transparent;border:1px solid transparent;"
                "border-radius:7px;padding:0; }"
                "QToolButton:hover { background:rgba(255,255,255,0.075);border-color:rgba(255,255,255,0.10); }"
                "QToolButton:checked { background:rgba(125,211,252,0.14);border-color:rgba(125,211,252,0.28); }"
            )
            f_copy = decorate(QToolButton(), "prompt", 12)
            f_copy.setFixedSize(25, 25)
            f_copy.setCursor(Qt.PointingHandCursor)
            f_copy.setToolTip(tr("Скопировать текст сообщения"))
            f_copy.setStyleSheet(f_btn_css)
            f_copy.clicked.connect(self.copy_to_clipboard)
            f_row.addWidget(f_copy)

            f_retry = decorate(QToolButton(), "loop", 12)
            f_retry.setFixedSize(25, 25)
            f_retry.setCursor(Qt.PointingHandCursor)
            f_retry.setToolTip(tr("Повторити"))
            f_retry.setStyleSheet(f_btn_css)
            f_retry.clicked.connect(self.retryRequested.emit)
            f_row.addWidget(f_retry)

            f_speak = decorate(QToolButton(), "sound", 12)
            f_speak.setFixedSize(25, 25)
            f_speak.setCursor(Qt.PointingHandCursor)
            f_speak.setToolTip(tr("Озвучить ответ"))
            f_speak.setStyleSheet(f_btn_css)
            f_speak.clicked.connect(lambda: self.speakRequested.emit(self._plain) if self._plain.strip() else None)
            f_row.addWidget(f_speak)

            f_branch = decorate(QToolButton(), "branch", 12)
            f_branch.setFixedSize(25, 25)
            f_branch.setCursor(Qt.PointingHandCursor)
            f_branch.setToolTip(tr("Ответвить диалог отсюда"))
            f_branch.setStyleSheet(f_btn_css)
            f_branch.clicked.connect(lambda: self.branchRequested.emit(self))
            f_row.addWidget(f_branch)

            self.f_pin = decorate(QToolButton(), "pin", 12)
            self.f_pin.setFixedSize(25, 25)
            self.f_pin.setCheckable(True)
            self.f_pin.setCursor(Qt.PointingHandCursor)
            self.f_pin.setToolTip(tr("Закрепить в закладках"))
            self.f_pin.setStyleSheet(f_btn_css)
            self.f_pin.clicked.connect(lambda checked: self.set_pinned(checked))
            f_row.addWidget(self.f_pin)

            f_row.addSpacing(4)
            pill_css = (
                "QToolButton { background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);"
                "border-radius:11px;color:#9eb0c9;font-size:10.5px;font-weight:500;padding:0 11px; }"
                "QToolButton:hover { background:rgba(255,255,255,0.08);border-color:rgba(255,255,255,0.18);color:#e8eff7; }"
            )
            # Подсказки-продолжения живут до первого наведения: постоянно
            # висящие под каждым ответом «Поясни проще / Следующий шаг» — тот
            # самый чат-ботовский шум, от которого просили избавиться.
            self._followup_pills = []
            for lbl_txt, p_prompt in (
                (tr("Поясни проще"), tr("Объясни это ещё проще и короче:")),
                (tr("Следующий шаг"), tr("Что делаем следующим шагом?")),
            ):
                qb = QToolButton()
                qb.setFixedHeight(23)
                qb.setText(lbl_txt)
                qb.setCursor(Qt.PointingHandCursor)
                qb.setStyleSheet(pill_css)
                qb.clicked.connect(lambda _c=False, p_val=p_prompt: self.followupChosen.emit(p_val))
                policy = qb.sizePolicy()
                policy.setRetainSizeWhenHidden(True)
                qb.setSizePolicy(policy)
                qb.hide()
                self._followup_pills.append(qb)
                f_row.addWidget(qb)

            f_row.addStretch(1)
            ts_lbl = QLabel(time.strftime("%H:%M"))
            ts_lbl.setStyleSheet("color:#7b8aa0;font-size:10.5px;background:transparent;padding-left:6px;")
            f_row.addWidget(ts_lbl)
            lay.addWidget(self.footer_wrap)

        # Obsidian Error Callout Card (shown automatically for provider/task errors)
        self._is_error_card = False
        self.error_box = QFrame()
        self.error_box.setObjectName("errorCard")
        self.error_box.setStyleSheet(
            "QFrame#errorCard {"
            "background: rgba(34, 13, 17, 232);"
            "border: 1px solid rgba(239, 68, 68, 0.34);"
            "border-radius: 11px;"
            "}"
        )
        eb_lay = QVBoxLayout(self.error_box)
        eb_lay.setContentsMargins(14, 12, 14, 10)
        eb_lay.setSpacing(8)

        err_head = QHBoxLayout()
        err_head.setSpacing(9)
        err_head.addWidget(_ErrorAlertIcon(self.error_box), 0, Qt.AlignTop)
        err_col = QVBoxLayout()
        err_col.setSpacing(4)

        err_title_row = QHBoxLayout()
        err_title_row.setSpacing(8)
        self.error_title_lbl = QLabel(tr("Задача перервана"))
        self.error_title_lbl.setStyleSheet("color:#f8fafc;font-size:13px;font-weight:700;background:transparent;")
        err_title_row.addWidget(self.error_title_lbl)

        self.error_code_pill = QLabel("")
        self.error_code_pill.setStyleSheet(
            "color:#fca5a5;background:rgba(239,68,68,0.14);border:1px solid rgba(239,68,68,0.32);"
            "border-radius:4px;padding:1px 6px;font-family:'Cascadia Mono',Consolas,monospace;font-size:10.5px;font-weight:700;"
        )
        self.error_code_pill.hide()
        err_title_row.addWidget(self.error_code_pill)
        err_title_row.addStretch(1)
        err_col.addLayout(err_title_row)

        self.error_summary_lbl = QLabel("")
        self.error_summary_lbl.setWordWrap(True)
        self.error_summary_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.error_summary_lbl.setStyleSheet("color:#cbd5e1;font-size:12.5px;line-height:1.45;background:transparent;")
        err_col.addWidget(self.error_summary_lbl)

        # Что нажать, а не только «что сломалось». Скрыта, если совета нет.
        self.error_hint_lbl = QLabel("")
        self.error_hint_lbl.setWordWrap(True)
        self.error_hint_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.error_hint_lbl.setStyleSheet(
            "color:#fcd34d;font-size:11.5px;line-height:1.4;background:rgba(251,191,36,0.08);"
            "border:1px solid rgba(251,191,36,0.22);border-radius:6px;padding:6px 9px;"
        )
        self.error_hint_lbl.hide()
        err_col.addWidget(self.error_hint_lbl)

        self.error_details_box = QLabel("")
        self.error_details_box.setWordWrap(True)
        self.error_details_box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.error_details_box.setStyleSheet(
            "background:#0c0709;border:1px solid rgba(239,68,68,0.18);border-radius:7px;"
            "color:#94a3b8;font-family:'Cascadia Mono',Consolas,monospace;font-size:11px;padding:8px 10px;"
        )
        self.error_details_box.hide()
        err_col.addWidget(self.error_details_box)

        err_actions = QHBoxLayout()
        err_actions.setSpacing(14)
        btn_css = (
            "QToolButton { background:transparent;border:0;color:#94a3b8;font-size:11.5px;font-weight:600;padding:3px 4px; }"
            "QToolButton:hover { color:#f8fafc; }"
        )
        self.error_toggle_btn = QToolButton()
        self.error_toggle_btn.setText("›  " + tr("Показати подробиці"))
        self.error_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.error_toggle_btn.setStyleSheet(btn_css)
        self.error_toggle_btn.clicked.connect(self._toggle_error_details)
        err_actions.addWidget(self.error_toggle_btn)

        self.error_copy_btn = decorate(QToolButton(), "prompt", 12)
        self.error_copy_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.error_copy_btn.setText(" " + tr("Копіювати текст помилки"))
        self.error_copy_btn.setCursor(Qt.PointingHandCursor)
        self.error_copy_btn.setStyleSheet(btn_css)
        self.error_copy_btn.clicked.connect(self._copy_error_text)
        err_actions.addWidget(self.error_copy_btn)

        self.error_retry_btn = decorate(QToolButton(), "loop", 12)
        self.error_retry_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.error_retry_btn.setText(" " + tr("Повторити"))
        self.error_retry_btn.setCursor(Qt.PointingHandCursor)
        self.error_retry_btn.setStyleSheet(btn_css)
        self.error_retry_btn.clicked.connect(self.retryRequested.emit)
        err_actions.addWidget(self.error_retry_btn)

        err_actions.addStretch(1)
        err_col.addLayout(err_actions)
        err_head.addLayout(err_col, 1)
        eb_lay.addLayout(err_head)
        self.error_box.hide()
        lay.addWidget(self.error_box)

        self.set_attachments(attachments or [])
        self.set_text(text)

    def _drop_entrance_effect(self):
        effect = self.graphicsEffect()
        if effect is not None:
            try:
                effect.setOpacity(1.0)
            except Exception:
                pass
            self.setGraphicsEffect(None)

    def set_text(self, text):
        text_str = str(text or "")
        if self._has_rendered and text_str == self._plain and self._accent == self._rendered_accent:
            return
        self._has_rendered = True
        self._rendered_accent = self._accent
        self._plain = text_str
        parsed_err = _parse_error_payload(self._plain) if self.role != "user" else None
        if parsed_err is not None:
            title, code, summary, full_raw, hint = parsed_err
            self._is_error_card = True
            self.setObjectName("errorBubble")
            self.setStyleSheet("QFrame#errorBubble { background: transparent; border: none; padding: 0; }")
            self.head_wrap.hide()
            self.label.hide()
            if self.footer_wrap is not None:
                self.footer_wrap.hide()
            self.error_title_lbl.setText(title)
            if code:
                self.error_code_pill.setText(code)
                self.error_code_pill.show()
            else:
                self.error_code_pill.hide()
            self.error_summary_lbl.setText(summary)
            if hint:
                self.error_hint_lbl.setText(hint)
                self.error_hint_lbl.show()
            else:
                self.error_hint_lbl.hide()
            self.error_details_box.setText(full_raw)
            self.error_box.show()
        else:
            if self._is_error_card:
                self._is_error_card = False
                self.setObjectName("userBubble" if self.role == "user" else "aiBubble")
                self.setStyleSheet("")
                self.error_box.hide()
                self.head_wrap.show()
            if self.footer_wrap is not None:
                self.footer_wrap.setVisible(bool(text))
            self._code_blocks = []
            self._code_langs = []
            self.label.setText(render_markdown(text, self._accent, code_blocks=self._code_blocks, code_langs=self._code_langs))
            self.label.setVisible(bool(text))
        self._sync_width()

    def _on_label_link(self, url: str):
        if isinstance(url, str) and url.startswith("renik-copy:"):
            try:
                idx = int(url.split(":", 1)[1])
                raw_code = self._code_blocks[idx]
                clipboard = QGuiApplication.clipboard()
                if clipboard is not None:
                    clipboard.setText(raw_code)
                self.copy_button.setText(tr("Скопировано"))
                self.copy_button.show()
                self.codeCopied.emit(raw_code)
                QTimer.singleShot(1400, self, self._reset_copy_label)
            except Exception:
                pass
            return
        if isinstance(url, str) and url.startswith("renik-save:"):
            try:
                idx = int(url.split(":", 1)[1])
                raw_code = self._code_blocks[idx]
                lang = self._code_langs[idx] if idx < len(self._code_langs) else ""
                self.saveCodeRequested.emit(raw_code, lang)
            except Exception:
                pass
            return
        self.linkActivated.emit(url)

    def _toggle_error_details(self):
        shown = self.error_details_box.isHidden()
        self.error_details_box.setVisible(shown)
        self.error_toggle_btn.setText(
            ("▾  " + tr("Сховати подробиці")) if shown else ("›  " + tr("Показати подробиці"))
        )

    def _copy_error_text(self):
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._plain)
        self.error_copy_btn.setText(" " + tr("Скопировано"))
        QTimer.singleShot(1500, self, self._reset_error_copy_label)

    def _reset_error_copy_label(self):
        if widget_alive(self.error_copy_btn):
            self.error_copy_btn.setText(" " + tr("Копіювати текст помилки"))

    def apply_max_width(self, max_width):
        """Ограничить пузырь текущей шириной окна, а не только настройкой."""
        limit = int(max_width)
        if self.role == "user":
            limit = min(USER_BUBBLE_LIMIT, limit)
        self.setMaximumWidth(max(MIN_BUBBLE_WIDTH, limit))
        self._sync_width()

    def _sync_width(self):
        """Растянуть пузырь под самую длинную строку, но не шире максимума.

        QLabel с word-wrap отдаёт почти квадратный sizeHint, из-за которого
        длинные ответы рисовались узкой колонкой в ~250 px посреди пустого
        окна. Ширину считаем по метрикам шрифта: это на порядок дешевле
        раскладки QTextDocument на каждый чанк стрима.
        """
        metrics = self.label.fontMetrics()
        widest = 0
        for line in self._plain.split("\n")[:400]:
            widest = max(widest, metrics.horizontalAdvance(line[:260]))
            if widest >= 3000:
                break
        want = min(self.maximumWidth(), max(MIN_BUBBLE_WIDTH, widest + BUBBLE_CHROME))
        if want != self.minimumWidth():
            self.setMinimumWidth(want)

    def copy_to_clipboard(self):
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._plain)
        self.copy_button.setText(tr("Скопировано"))
        QTimer.singleShot(1500, self, self._reset_copy_label)

    def _reset_copy_label(self):
        if widget_alive(self.copy_button):
            self.copy_button.setText(tr("Копировать"))

    def _request_edit(self):
        if self._plain:
            self.editRequested.emit(self._plain)

    def enterEvent(self, event):
        has_text = bool(self._plain.strip()) and not getattr(self, "_is_error_card", False)
        self.copy_button.setVisible(has_text)
        if self.edit_button is not None:
            self.edit_button.setVisible(has_text)
        for pill in getattr(self, "_followup_pills", ()):
            pill.setVisible(has_text)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.copy_button.hide()
        if self.edit_button is not None:
            self.edit_button.hide()
        for pill in getattr(self, "_followup_pills", ()):
            pill.hide()
        super().leaveEvent(event)

    def set_attachments(self, attachments):
        for target in (self.image_layout, self.file_layout):
            while target.count():
                item = target.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
        image_count = 0
        file_count = 0
        for attachment in attachments:
            if attachment.get("kind") == "image" and image_count < 4:
                pixmap = QPixmap(attachment.get("path", ""))
                # Игнорируем изображения меньше 4px — они выглядят как пустые квадраты
                if not pixmap.isNull() and pixmap.width() >= 4 and pixmap.height() >= 4:
                    preview = QLabel()
                    preview.setObjectName("imagePreview")
                    preview.setPixmap(pixmap.scaled(260, 190, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    preview.setToolTip(attachment.get("name", "изображение"))
                    preview.setAlignment(Qt.AlignCenter)
                    self.image_layout.addWidget(preview)
                    image_count += 1
                    continue
            if file_count < 8:
                kind = attachment.get("kind")
                # Видео — отдельная метка: из него уходят кадры, и человек
                # должен видеть, что приложен ролик, а не «файл».
                icon_label = ("[IMG]" if kind == "image"
                              else "[VID]" if kind == "video" else "[FILE]")
                chip = QLabel(f"{icon_label}  {attachment.get('name', 'файл')}")
                chip.setObjectName("attachmentChip")
                chip.setToolTip(attachment.get("path", ""))
                self.file_layout.addWidget(chip)
                file_count += 1
        if len(attachments) > image_count + file_count:
            more = QLabel(f"+{len(attachments) - image_count - file_count}")
            more.setObjectName("attachmentChip")
            self.file_layout.addWidget(more)
        self.image_layout.addStretch()
        self.file_layout.addStretch()
        self.image_row.setVisible(image_count > 0)
        self.file_row.setVisible(file_count > 0 or len(attachments) > image_count + file_count)
        self.attachment_box.setVisible(bool(attachments))

    def add_process(self, text):
        if self.role != "user":
            self.process.add(text)

    def set_pinned(self, pinned: bool):
        state = bool(pinned)
        if state == self.is_pinned and getattr(self, "f_pin", None) is not None:
            return
        self.is_pinned = state
        if getattr(self, "f_pin", None) is not None:
            self.f_pin.setChecked(state)
        if not self._is_error_card:
            if state:
                obj = self.objectName() or "aiBubble"
                self.setStyleSheet(f"QFrame#{obj} {{ border-top: 2px solid rgba(56, 189, 248, 0.38); }}")
            else:
                self.setStyleSheet("")
        self.pinToggled.emit(self, state)


class StreamState:
    """Buffered render target of a running generation.

    The generation coroutine writes here instead of touching a Bubble
    directly, so the stream survives chat switches: while its chat is not
    on screen the text / phase / work-log simply accumulate in the buffer;
    when the user opens that chat again the state replays into a fresh
    Bubble via :meth:`attach`. All widget access is guarded against the
    underlying C++ object being deleted mid-stream.
    """

    # Метка списка шагов в журнале «Мыслей». По ней старая версия списка
    # находится и заменяется новой, чтобы панель не зарастала копиями плана.
    TODO_MARK = "**План задачи:**"

    def __init__(self, chat_id, phase="Анализирую запрос"):
        self.chat_id = str(chat_id)
        self.phase = str(phase)
        self.start_timestamp = time.time()
        self.visible = ""            # last rendered assistant text
        self.process_lines = []      # "Ход работы" entries (oldest first)
        self.bubble = None           # live Bubble while its chat is visible
        self.finished = False        # flipped right before the task ends
        self.current_thought = ""    # live reasoning shown above the log
        self.action_count = 0        # how many tools were executed
        self.todo_body = ""          # last rendered <todo> checklist
        self.plan_steps = []         # Antigravity checklist steps
        self.plan_title = ""
        # Панель сама раскрывается в начале работы; дальше уважаем выбор
        # пользователя — если он её свернул, не разворачиваем насильно.
        self.panel_open = True
        # Накопитель живой мысли до ближайшей паузы (точка/перевод строки).
        # Не переигрывается в attach(): на экране уже есть current_thought,
        # а буфер нужен только чтобы не дёргать панель на каждом токене.
        self._reasoning_buffer = ""
        # 33ms (~30 FPS) stream coalescer: leading update renders immediately,
        # rapid token bursts batch to eliminate markdown relayout stutter.
        self._min_render_interval = 0.033
        self._last_say_ts = 0.0
        self._pending_say = False
        self._say_timer_pending = False
        self._last_thought_ts = 0.0
        self._pending_thought = False
        self._thought_timer_pending = False

    def alive(self):
        return widget_alive(self.bubble)

    def _flush_pending(self):
        self._pending_say = False
        self._pending_thought = False
        if self.alive():
            if self.visible or self.bubble._plain:
                self.bubble.set_text(self.visible)
            if self.current_thought:
                try:
                    self.bubble.process.set_thought(self.current_thought)
                except RuntimeError:
                    self.bubble = None

    def _on_say_timer(self):
        self._say_timer_pending = False
        if not self._pending_say:
            return
        self._pending_say = False
        if self.alive():
            self._last_say_ts = time.monotonic()
            self.bubble.set_text(self.visible)

    def _on_thought_timer(self):
        self._thought_timer_pending = False
        if not self._pending_thought:
            return
        self._pending_thought = False
        if self.alive():
            self._last_thought_ts = time.monotonic()
            try:
                self.bubble.process.set_thought(self.current_thought)
            except RuntimeError:
                self.bubble = None

    def detach(self):
        """Drop the widget reference before its chat view gets cleared."""
        self._flush_pending()
        self._say_timer_pending = False
        self._thought_timer_pending = False
        self.bubble = None

    def attach(self, bubble):
        """Replay buffered state into a freshly created ``bubble``."""
        self._pending_say = False
        self._pending_thought = False
        # Таймер, отменённый вместе со старым пузырём, оставил бы флаг
        # взведённым навсегда — и поток перестал бы перерисовываться.
        self._say_timer_pending = False
        self._thought_timer_pending = False
        self.bubble = bubble
        if not self.alive():
            return
        panel = bubble.process
        self._last_say_ts = time.monotonic() if self.visible else 0.0
        bubble.set_text(self.visible)
        panel.lines = list(self.process_lines)
        panel.set_action_count(self.action_count)
        panel.on_user_toggle = self._remember_panel_state
        panel.refresh()
        if getattr(self, "plan_steps", None):
            panel.set_plan_steps(self.plan_steps, title=getattr(self, "plan_title", ""))
        if panel.lines or getattr(self, "plan_steps", None):
            panel.show()
            panel.set_open(self.panel_open)
        panel.start_live(self.phase, open_panel=self.panel_open, started_at=self.start_timestamp)
        if self.current_thought:
            panel.set_thought(self.current_thought)

    def _remember_panel_state(self, opened):
        """Запомнить выбор пользователя: свернул — значит свернул."""
        self.panel_open = bool(opened)

    def note_action(self, name=None):
        """Отметить выполненное действие — счётчик виден в заголовке.

        Заголовок свёрнутой панели показывает число действий, поэтому счётчик
        надо обновлять даже когда панель закрыта: иначе она выглядит пустой.
        """
        self.action_count += 1
        if self.alive():
            try:
                self.bubble.process.set_action_count(self.action_count)
            except RuntimeError:
                self.bubble = None

    def say(self, text):
        self.visible = str(text or "")
        if not self.alive():
            return
        now = time.monotonic()
        if (now - self._last_say_ts) >= self._min_render_interval:
            self._pending_say = False
            self._last_say_ts = now
            self.bubble.set_text(self.visible)
            return
        self._pending_say = True
        if not self._say_timer_pending:
            self._say_timer_pending = True
            # Контекст — сам пузырь: Qt отменит таймер вместе с ним, иначе
            # колбэк прилетит в удалённый C++-объект и всплывёт в чужом кадре.
            QTimer.singleShot(33, self.bubble, self._on_say_timer)

    def set_phase(self, phase):
        self.phase = str(phase or "")
        if self.alive():
            try:
                self.bubble.process.set_phase(self.phase)
            except RuntimeError:
                self.bubble = None

    def thought(self, text):
        """Живая мысль: показать сейчас, не копить в истории.

        Раньше рассуждения набирались в буфер по 220 символов и падали в
        список заметками — из-за этого текст появлялся рывками, а по буферу
        было непонятно, о чём модель думает в эту секунду.
        """
        self.current_thought = str(text or "")
        if not self.alive():
            return
        now = time.monotonic()
        if (now - self._last_thought_ts) >= self._min_render_interval:
            self._pending_thought = False
            self._last_thought_ts = now
            try:
                self.bubble.process.set_thought(self.current_thought)
            except RuntimeError:
                self.bubble = None
            return
        self._pending_thought = True
        if not self._thought_timer_pending:
            self._thought_timer_pending = True
            QTimer.singleShot(33, self.bubble, self._on_thought_timer)

    def clear_thought(self):
        self._pending_thought = False
        self.current_thought = ""
        if self.alive():
            try:
                self.bubble.process.clear_thought()
            except RuntimeError:
                self.bubble = None

    def set_todo(self, body):
        """Заменить список шагов задачи, а не копить его копии.

        Модель обновляет `<todo>` по ходу работы, поэтому в «Мыслях» должен
        оставаться один актуальный список: десяток его версий подряд превратил
        бы панель в мусор.
        """
        body = str(body or "").strip()
        if not body or body == self.todo_body:
            return
        self.todo_body = body
        entry = self.TODO_MARK + "\n" + body
        self.process_lines = [line for line in self.process_lines
                              if not line.startswith(self.TODO_MARK)]
        self.process_lines.append(entry)
        if self.alive():
            try:
                panel = self.bubble.process
                panel.lines = list(self.process_lines)
                panel.set_plan_steps(_parse_todo_steps(body))
                panel.refresh()
            except RuntimeError:
                self.bubble = None

    def set_plan_steps(self, steps: list[dict], title: str = ""):
        """Update the live Antigravity checklist card inside ProcessPanel."""
        self.plan_steps = list(steps or [])
        self.plan_title = str(title or "")
        if self.alive():
            try:
                self.bubble.process.set_plan_steps(self.plan_steps, title=self.plan_title)
            except RuntimeError:
                self.bubble = None

    async def ask_questions(self, questions: list[dict]) -> dict:
        """Show inline Antigravity question card in the active bubble and await answers."""
        import asyncio
        if not self.alive() or not hasattr(self.bubble, "ask_card"):
            return {"skipped": True, "answers": []}
        loop = asyncio.get_running_loop()
        fut = loop.create_future()

        def _done(payload):
            if not fut.done():
                fut.set_result(payload)

        self.bubble.ask_card.present(questions, _done)
        return await fut

    def log(self, line):
        line = str(line or "").strip()
        if not line:
            return
        if self.process_lines and self.process_lines[-1] == line:
            return
        self.process_lines.append(line)
        if self.alive():
            try:
                self.bubble.add_process(line)
            except RuntimeError:
                self.bubble = None

    def stop_live(self):
        """Stop the progress animation if the widget still exists."""
        if self._pending_say and self.alive():
            self._pending_say = False
            self._last_say_ts = time.monotonic()
            self.bubble.set_text(self.visible)
        self.clear_thought()
        if self.alive():
            try:
                self.bubble.process.stop_live()
            except RuntimeError:
                pass


class _ReactorEmblem(QWidget):
    """Animated miniature plasma & hex core emblem replacing static hero glyph."""

    clicked = Signal()

    def __init__(self, accent: str = "#00f0ff", parent=None):
        super().__init__(parent)
        self._accent = accent or "#00f0ff"
        self._phase = 0.0
        self._hover = False
        self._hover_t = 0.0
        self.setFixedSize(72, 58)
        self.setCursor(Qt.PointingHandCursor)
        self._timer = QTimer(self)
        # 12 кадр/с: каждое движение эмблемы перерисовывает всё полупрозрачное окно.
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def enterEvent(self, event):
        self._hover = True
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self):
        if not widget_alive(self):
            return
        win = self.window()
        if win is not None and (win.isMinimized() or not win.isActiveWindow()):
            return
        self._phase += 0.022 + (0.025 if self._hover else 0.0)
        target = 1.0 if self._hover else 0.0
        self._hover_t += (target - self._hover_t) * 0.12
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        col = QColor(self._accent)

        # Ambient plasma halo
        rad = 26.0 + 4.0 * self._hover_t
        grad = QRadialGradient(QPointF(cx, cy), rad)
        c0 = QColor(col)
        c0.setAlpha(int(88 + 70 * self._hover_t))
        c1 = QColor(col)
        c1.setAlpha(int(26 + 25 * self._hover_t))
        c2 = QColor(col)
        c2.setAlpha(0)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(0.55, c1)
        grad.setColorAt(1.0, c2)
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(QPointF(cx, cy), rad, rad)

        # Two counter-rotating orbital gyro arcs
        p.setBrush(Qt.NoBrush)
        arc_deg = (self._phase * 48.0) % 360.0
        for idx, (r, span, tilt, sign) in enumerate(((21.0, 125, 22.0, 1.0), (16.5, 95, -34.0, -1.3))):
            p.save()
            p.translate(cx, cy)
            p.rotate(tilt)
            c = QColor(col if idx == 0 else QColor("#eaf7ff"))
            c.setAlpha(int((185 if idx == 0 else 135) + 45 * self._hover_t))
            p.setPen(QPen(c, 1.4, Qt.SolidLine, Qt.RoundCap))
            start = (arc_deg * sign + idx * 140.0) % 360.0
            p.drawArc(QRectF(-r, -r * 0.48, r * 2.0, r * 0.96), int(start * 16), int(span * 16))
            p.restore()

        # Brushed hexagonal crystalline knot
        hr = 10.5 + 1.0 * math.sin(self._phase * 2.0) + 1.2 * self._hover_t
        poly = QPolygonF([
            QPointF(cx + hr * math.cos(math.radians(90 + 60 * k)),
                    cy - hr * math.sin(math.radians(90 + 60 * k)))
            for k in range(6)
        ])
        fill = QRadialGradient(QPointF(cx, cy - hr * 0.3), hr * 1.4)
        top_c = QColor(col).lighter(150)
        top_c.setAlpha(240)
        mid_c = QColor(col)
        mid_c.setAlpha(205)
        edge_c = QColor(12, 16, 26, 235)
        fill.setColorAt(0.0, top_c)
        fill.setColorAt(0.55, mid_c)
        fill.setColorAt(1.0, edge_c)
        p.setBrush(fill)
        p.setPen(QPen(QColor(235, 248, 255, int(155 + 80 * self._hover_t)), 1.1))
        p.drawPolygon(poly)
        p.end()


class ScrollBottomButton(QToolButton):
    """Floating circular scroll-to-bottom button centered above composer."""

    def __init__(self, accent: str = "#00f0ff", parent=None):
        super().__init__(parent)
        self._accent = accent or "#00f0ff"
        self._hover = False
        self.setObjectName("scrollBottomBtn")
        self.setFixedSize(34, 34)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tr("Донизу") + " ↓")
        self.hide()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        bg = QColor("#181b24" if self._hover else "#12151e")
        bg.setAlpha(242)
        border = QColor(self._accent if self._hover else "#ffffff")
        border.setAlpha(155 if self._hover else 34)
        p.setBrush(bg)
        p.setPen(QPen(border, 1.2))
        p.drawEllipse(r)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        arrow_col = QColor("#ffffff" if self._hover else "#cbd5e1")
        p.setPen(QPen(arrow_col, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(cx, cy - 5.0), QPointF(cx, cy + 5.0))
        p.drawLine(QPointF(cx - 4.2, cy + 1.0), QPointF(cx, cy + 5.2))
        p.drawLine(QPointF(cx + 4.2, cy + 1.0), QPointF(cx, cy + 5.2))
        p.end()


class ChatFindBar(QFrame):
    """Floating Obsidian search bar inside chat for finding text across messages."""

    closed = Signal()

    def __init__(self, chat_view: "ChatView", parent=None):
        super().__init__(parent)
        self._chat = chat_view
        self.setObjectName("chatFindBar")
        self.setFixedHeight(36)
        self.setMaximumWidth(520)
        self.setStyleSheet(
            "QFrame#chatFindBar {"
            "background: rgba(13, 16, 23, 242);"
            "border: 1px solid rgba(255, 255, 255, 0.12);"
            "border-radius: 9px;"
            "}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 8, 4)
        lay.setSpacing(6)

        from PySide6.QtWidgets import QLineEdit
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText(tr("Поиск в текущем чате…"))
        self.query_edit.setStyleSheet(
            "QLineEdit { background: transparent; border: 0; color: #e7edf6; font-size: 12px; padding: 0; }"
        )
        self.query_edit.textChanged.connect(self._run_search)
        self.query_edit.returnPressed.connect(lambda: self.step(1))
        lay.addWidget(self.query_edit, 1)

        self.count_lbl = QLabel("0 / 0")
        self.count_lbl.setStyleSheet("color:#8ea0b8;font-size:11px;font-family:'Cascadia Mono',Consolas,monospace;padding:0 4px;")
        lay.addWidget(self.count_lbl)

        btn_css = (
            "QToolButton { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.09);"
            "border-radius: 6px; color: #cbd5e1; font-size: 11px; padding: 0; }"
            "QToolButton:hover { background: rgba(255,255,255,0.12); color: #ffffff; }"
        )
        self.prev_btn = QToolButton()
        self.prev_btn.setText("↑")
        self.prev_btn.setFixedSize(24, 24)
        self.prev_btn.setCursor(Qt.PointingHandCursor)
        self.prev_btn.setStyleSheet(btn_css)
        self.prev_btn.clicked.connect(lambda: self.step(-1))
        lay.addWidget(self.prev_btn)

        self.next_btn = QToolButton()
        self.next_btn.setText("↓")
        self.next_btn.setFixedSize(24, 24)
        self.next_btn.setCursor(Qt.PointingHandCursor)
        self.next_btn.setStyleSheet(btn_css)
        self.next_btn.clicked.connect(lambda: self.step(1))
        lay.addWidget(self.next_btn)

        self.close_btn = QToolButton()
        self.close_btn.setText("✕")
        self.close_btn.setFixedSize(24, 24)
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setStyleSheet(
            "QToolButton { background: transparent; border: 0; border-radius: 6px; color: #94a3b8; font-size: 11px; padding: 0; }"
            "QToolButton:hover { background: rgba(248,113,113,0.14); color: #fca5a5; }"
        )
        self.close_btn.clicked.connect(self.dismiss)
        lay.addWidget(self.close_btn)

        self._matches = []
        self._cursor_idx = -1
        self._active_bubble = None
        self.hide()

    def open_find(self):
        self.show()
        self.raise_()
        self.query_edit.setFocus()
        self.query_edit.selectAll()
        if self.query_edit.text():
            self._run_search(self.query_edit.text())

    def dismiss(self):
        self._clear_highlight()
        self.hide()
        self.closed.emit()

    def _clear_highlight(self):
        b = self._active_bubble
        if b is not None and widget_alive(b):
            if getattr(b, "_is_error_card", False):
                b.setStyleSheet("QFrame#errorBubble { background: transparent; border: none; padding: 0; }")
            else:
                b.setStyleSheet("")
        self._active_bubble = None

    def _run_search(self, text: str):
        self._clear_highlight()
        q = str(text or "").strip().lower()
        self._matches = []
        self._cursor_idx = -1
        if not q or self._chat is None:
            self.count_lbl.setText("0 / 0")
            return
        for w in getattr(self._chat, "messages", []):
            lay = w.layout()
            b = None
            if lay is not None:
                for i in range(lay.count()):
                    cand = lay.itemAt(i).widget()
                    if isinstance(cand, Bubble):
                        b = cand
                        break
            if b is not None and q in str(getattr(b, "_plain", "") or "").lower():
                self._matches.append((w, b))
        if self._matches:
            self._cursor_idx = 0
            self._focus_match()
        else:
            self.count_lbl.setText("0 / 0")

    def step(self, delta: int):
        if not self._matches:
            return
        self._cursor_idx = (self._cursor_idx + int(delta)) % len(self._matches)
        self._focus_match()

    def _focus_match(self):
        if not self._matches or self._cursor_idx < 0:
            return
        self._clear_highlight()
        wrapper, bubble = self._matches[self._cursor_idx]
        self.count_lbl.setText(f"{self._cursor_idx + 1} / {len(self._matches)}")
        if widget_alive(bubble) and not getattr(bubble, "_is_error_card", False):
            obj = bubble.objectName() or "aiBubble"
            bubble.setStyleSheet(f"QFrame#{obj} {{ border: 1px solid rgba(56, 189, 248, 0.30); border-radius: 12px; }}")
            self._active_bubble = bubble
        if widget_alive(wrapper) and self._chat is not None:
            self._chat.ensureWidgetVisible(wrapper, 0, 90)


class ChatView(QScrollArea):
    # Qt cannot render widgets taller than 32767 px: beyond that messages get
    # clipped and "disappear" while scrolling long chats. Instead of keeping
    # every bubble attached we detach the oldest ones from the layout (they stay
    # alive in memory) and offer a "show previous" bar at the top.
    MAX_ATTACHED_MESSAGES = 50
    KEEP_ATTACHED_MESSAGES = 25
    RESTORE_CHUNK = 25
    # Отсоединённые обёртки раньше жили в self.messages вечно: очень долгий
    # чат (тысячи сообщений) держал тысячи QWidget с QLabel и картинками.
    # Держим ограниченный хвост — остальное уже сохранено в SQLite и
    # доступно перезагрузкой чата.
    MAX_RETAINED_MESSAGES = 300

    # Нажатие на карточку-подсказку на пустом экране.
    suggestionChosen = Signal(str)

    # Нажатие на ссылку в ответе. Что с ней делать — решает окно.
    linkClicked = Signal(str)
    hasMessagesChanged = Signal(bool)

    # Редактирование пользовательского сообщения в поле ввода.
    editRequested = Signal(str)

    # Відкриття Jarvis Hub / Нейромережі з привітального екрану.
    jarvisHubRequested = Signal()
    openSetupRequested = Signal()
    undoRequested = Signal(object)

    # Повторна відправка запиту зі збійної картки.
    retryRequested = Signal()
    codeCopied = Signal(str)
    saveCodeRequested = Signal(str, str)
    speakRequested = Signal(str)
    followupChosen = Signal(str)
    branchRequested = Signal(object)
    pinChanged = Signal()
    openInboxRequested = Signal()
    openTasksRequested = Signal()

    def __init__(self, max_width=860, config=None):
        super().__init__()
        # Настройки нужны только чтобы уважать выключенные анимации;
        # без них (например в тестах) вид ведёт себя как раньше.
        self.config = config
        compact = bool(self.config and hasattr(self.config, "get") and str(self.config.get("density", "")).lower() == "compact")
        self.message_width = max_width
        self._effective_width = 0
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.body = QWidget()
        self.layout = QVBoxLayout(self.body)
        self.layout.setAlignment(Qt.AlignTop)
        side_margin = 24 if compact else BODY_SIDE_MARGIN
        v_margin = 12 if compact else 22
        self.layout.setContentsMargins(side_margin, v_margin, side_margin, v_margin)
        self.layout.setSpacing(8 if compact else 14)
        self._drag_filtered = set()
        self.setWidget(self.body)
        self.messages = []          # every wrapper ever added (oldest first)
        self._attached_from = 0     # index of the first wrapper attached to layout
        self.archive_bar = None
        self.welcome_widget = None

        # Drag-to-scroll / hand panning (захват интерфейса и свободная прокрутка курсором)
        self._drag_pressed = False
        self._drag_active = False
        self._drag_from_text = False
        self._space_held = False
        self._drag_start_pos = QPoint()
        self._last_drag_pos = QPoint()
        self._drag_start_scroll_y = 0
        self._drag_start_scroll_x = 0
        self._drag_velocity = 0.0
        self._last_drag_time = 0.0
        self._inertia_timer = QTimer(self)
        self._inertia_timer.setInterval(16)
        self._inertia_timer.timeout.connect(self._step_drag_inertia)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.body.setMouseTracking(True)
        self._attach_drag_subtree(self.body)
        try:
            install_smooth_scroll(self, enable_drag=False, config=self.config)
        except Exception:
            pass

        acc_hex = accent_quad(self.config)[0] if self.config is not None else "#3b82f6"
        self.scroll_bottom_btn = ScrollBottomButton(acc_hex, self)
        self.scroll_bottom_btn.clicked.connect(lambda: self.scroll_to_bottom(smooth=True))
        self.verticalScrollBar().valueChanged.connect(lambda _v: self._sync_scroll_btn())
        self.verticalScrollBar().rangeChanged.connect(lambda _a, _b: self._sync_scroll_btn())

        self.show_welcome()

    def _step_drag_inertia(self):
        val = self.verticalScrollBar().value()
        step = int(self._drag_velocity * 0.016)
        new_val = val - step
        self.verticalScrollBar().setValue(new_val)
        self._drag_velocity *= 0.91
        if abs(self._drag_velocity) < 6 or self.verticalScrollBar().value() in (0, self.verticalScrollBar().maximum()):
            self._drag_velocity = 0.0
            self._inertia_timer.stop()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_held = True
            self.viewport().setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_held = False
            if not self._drag_active:
                self.viewport().unsetCursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    _DRAG_SKIP_TYPES = (
        QAbstractButton, QPushButton, QToolButton,
        QLineEdit, QTextEdit, QPlainTextEdit, QScrollBar,
    )

    def _attach_drag_subtree(self, root):
        if not widget_alive(root):
            return
        stack = [root]
        while stack:
            w = stack.pop()
            if not widget_alive(w):
                continue
            if isinstance(w, self._DRAG_SKIP_TYPES):
                continue
            wid = id(w)
            if wid not in self._drag_filtered:
                self._drag_filtered.add(wid)
                w.installEventFilter(self)
                w.setMouseTracking(True)
            for ch in w.children():
                if isinstance(ch, QWidget):
                    stack.append(ch)

    @staticmethod
    def _event_global_pos(obj, event) -> QPoint:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if isinstance(obj, QWidget) and obj.isVisible():
            return obj.mapToGlobal(pos)
        if hasattr(event, "globalPosition"):
            gp = event.globalPosition().toPoint()
            if not gp.isNull():
                return gp
        if hasattr(event, "globalPos"):
            gp = event.globalPos()
            if not gp.isNull():
                return gp
        return pos

    def eventFilter(self, obj, event):
        t = event.type()
        if t == QEvent.ChildAdded and isinstance(obj, QWidget):
            ch = event.child() if hasattr(event, "child") else None
            if isinstance(ch, QWidget):
                QTimer.singleShot(0, self, lambda target=ch: self._attach_drag_subtree(target))
            return super().eventFilter(obj, event)
        if id(obj) in getattr(self, "_drag_filtered", ()) and t in (
            QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease
        ):
            if self._handle_drag_event(obj, event):
                return True
        return super().eventFilter(obj, event)

    def _handle_drag_event(self, obj, event) -> bool:
        t = event.type()
        if t == QEvent.MouseButtonPress:
            if event.button() in (Qt.LeftButton, Qt.MiddleButton):
                local_pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
                child = self.viewport().childAt(local_pos) if obj is self.viewport() else obj
                is_middle = event.button() == Qt.MiddleButton
                is_space = getattr(self, "_space_held", False)
                if not is_middle and not is_space:
                    if isinstance(child, self._DRAG_SKIP_TYPES):
                        return False
                    if isinstance(child, QLabel):
                        try:
                            if child.anchorAt(local_pos):
                                return False
                        except Exception:
                            pass
                gpos = self._event_global_pos(obj, event)
                self._drag_pressed = True
                self._drag_active = bool(is_middle or is_space)
                self._drag_from_text = (
                    not is_middle
                    and not is_space
                    and isinstance(child, QLabel)
                    and bool(child.textInteractionFlags() & Qt.TextSelectableByMouse)
                )
                self._drag_start_pos = gpos
                self._last_drag_pos = gpos
                self._drag_start_scroll_y = self.verticalScrollBar().value()
                self._drag_start_scroll_x = self.horizontalScrollBar().value()
                self._drag_velocity = 0.0
                self._last_drag_time = time.time()
                self._inertia_timer.stop()
                if self._drag_active:
                    self.viewport().setCursor(Qt.ClosedHandCursor)
                    try:
                        self.viewport().grabMouse()
                    except Exception:
                        pass
                    return True
                if not self._drag_from_text:
                    self.viewport().setCursor(Qt.ClosedHandCursor)
        elif t == QEvent.MouseMove:
            gpos = self._event_global_pos(obj, event)
            if self._drag_pressed:
                delta_y = gpos.y() - self._drag_start_pos.y()
                delta_x = gpos.x() - self._drag_start_pos.x()
                if not self._drag_active:
                    if self._drag_from_text:
                        if abs(delta_x) >= 10 and abs(delta_x) > abs(delta_y) * 1.4:
                            self._drag_pressed = False
                            return False
                        should_start = abs(delta_y) >= 6 and abs(delta_y) >= abs(delta_x)
                    else:
                        should_start = (abs(delta_y) + abs(delta_x)) >= 4
                    if should_start:
                        self._drag_active = True
                        if isinstance(obj, QLabel) and hasattr(obj, "setSelection"):
                            try:
                                obj.setSelection(0, 0)
                            except Exception:
                                pass
                        self.viewport().setCursor(Qt.ClosedHandCursor)
                        try:
                            self.viewport().grabMouse()
                        except Exception:
                            pass
                if self._drag_active:
                    self.verticalScrollBar().setValue(self._drag_start_scroll_y - delta_y)
                    now = time.time()
                    dt = now - self._last_drag_time
                    if dt > 0.002:
                        v = (gpos.y() - self._last_drag_pos.y()) / dt
                        self._drag_velocity = 0.6 * self._drag_velocity + 0.4 * v
                    self._last_drag_time = now
                    self._last_drag_pos = gpos
                    event.accept()
                    return True
            else:
                if getattr(self, "_space_held", False):
                    self.viewport().setCursor(Qt.OpenHandCursor)
                else:
                    local_pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
                    child = self.viewport().childAt(local_pos) if obj is self.viewport() else obj
                    if child in (None, self.body):
                        self.viewport().setCursor(Qt.OpenHandCursor)
                    elif not isinstance(child, self._DRAG_SKIP_TYPES):
                        if not (isinstance(child, QLabel) and (child.textInteractionFlags() & Qt.TextSelectableByMouse)):
                            self.viewport().setCursor(Qt.OpenHandCursor)
                        else:
                            self.viewport().unsetCursor()
                    else:
                        self.viewport().unsetCursor()
        elif t == QEvent.MouseButtonRelease:
            if self._drag_pressed:
                was_active = self._drag_active
                self._drag_pressed = False
                self._drag_active = False
                self._drag_from_text = False
                try:
                    self.viewport().releaseMouse()
                except Exception:
                    pass
                if getattr(self, "_space_held", False):
                    self.viewport().setCursor(Qt.OpenHandCursor)
                else:
                    self.viewport().unsetCursor()
                if was_active:
                    if abs(self._drag_velocity) > 50 and (time.time() - self._last_drag_time) < 0.08:
                        self._inertia_timer.start()
                    event.accept()
                    return True
        return False

    def viewportEvent(self, event):
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
            if self._handle_drag_event(self.viewport(), event):
                return True
        return super().viewportEvent(event)

    def set_message_width(self, width):
        self.message_width = max(520, min(1200, int(width)))
        self._effective_width = 0
        self._sync_effective_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_effective_width()
        self._position_scroll_btn()

    def _position_scroll_btn(self):
        btn = getattr(self, "scroll_bottom_btn", None)
        if btn is None:
            return
        vp = self.viewport()
        x = max(8, vp.width() - btn.width() - 18)
        y = max(8, vp.height() - btn.height() - 14)
        btn.move(x, y)
        btn.raise_()

    def _sync_scroll_btn(self):
        btn = getattr(self, "scroll_bottom_btn", None)
        if btn is None:
            return
        bar = self.verticalScrollBar()
        show = (
            self.welcome_widget is None
            and bar.maximum() > 24
            and bar.value() < (bar.maximum() - 28)
        )
        if show:
            self._position_scroll_btn()
            btn.show()
            btn.raise_()
        else:
            btn.hide()

    def _sync_effective_width(self):
        """Центральная колонка диалога плюс лимит ширины пузырей.

        На широком мониторе сообщения растаскивало по краям окна;
        держим их в читаемой колонке по центру.
        """
        width = self.viewport().width()
        compact = bool(self.config and hasattr(self.config, "get") and str(self.config.get("density", "")).lower() == "compact")
        side_margin = 24 if compact else BODY_SIDE_MARGIN
        v_margin = 12 if compact else 22
        column = min(self.message_width + 130, max(360, width - 2 * side_margin))
        side = max(side_margin, (width - column) // 2)
        margins = self.layout.contentsMargins()
        if margins.left() != side or margins.top() != v_margin or margins.bottom() != v_margin:
            self.layout.setContentsMargins(side, v_margin, side, v_margin)
        limit = min(self.message_width, max(360, column - 24))
        if limit == self._effective_width:
            return
        self._effective_width = limit
        for wrapper in getattr(self, "messages", [])[getattr(self, "_attached_from", 0):]:
            bubble = wrapper.findChild(Bubble)
            if bubble:
                bubble.apply_max_width(limit)

    def _refresh_surface(self):
        """Обновить буфер окна только в области чата, не трогая боковые панели.

        Окно без рамки с WA_TranslucentBackground, а оболочка и вьюпорт
        чата полупрозрачные. Частичная перерисовка одного дочернего виджета
        без пересчёта предков может оставлять «призраки» старого текста при
        прокрутке; ограничение прямоугольником ``self`` заставляет Qt очистить
        композитный буфер ровно под областью чата без перерисовки всего окна.
        """
        window = self.window()
        if window is not None:
            if window is self:
                window.update()
            else:
                rect = QRect(self.mapTo(window, QPoint(0, 0)), self.size()).intersected(window.rect())
                if not rect.isEmpty():
                    window.update(rect)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self._refresh_surface()

    def clear_chat(self):
        for wrapper in self.messages:
            self.layout.removeWidget(wrapper)
            # setParent(None) до deleteLater: отсоединённые обёртки иначе
            # оставались владением body до следующего цикла событий.
            wrapper.setParent(None)
            wrapper.deleteLater()
        self.messages = []
        self._attached_from = 0
        self._remove_archive_bar()
        if self.welcome_widget:
            self.layout.removeWidget(self.welcome_widget)
            self.welcome_widget.hide()
            self.welcome_widget.setParent(None)
            self.welcome_widget.deleteLater()
            self.welcome_widget = None
        self.hasMessagesChanged.emit(False)
        self.pinChanged.emit()
        self._refresh_surface()

    def show_welcome(self):
        self.clear_chat()
        wrap = QWidget()
        wrap.setObjectName("welcome")
        wrap.setMinimumWidth(320)
        compact = bool(self.config and hasattr(self.config, "get") and str(self.config.get("density", "")).lower() == "compact")
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(16, 18 if compact else 32, 16, 14 if compact else 18)
        lay.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        lay.setSpacing(6 if compact else 8)
        accent_hex = accent_quad(self.config)[0] if self.config is not None else "#3b82f6"
        logo = _ReactorEmblem(accent_hex, wrap)
        logo.setObjectName("welcomeLogo")
        logo.setToolTip(tr("Подключение программ и нейросеть (Ctrl+Shift+J)"))
        logo.clicked.connect(self.jarvisHubRequested.emit)
        lay.addSpacing(4 if compact else 8)
        lay.addWidget(logo, 0, Qt.AlignHCenter)
        lay.addSpacing(2)
        # Раньше здесь стояло «Чем могу помочь?» — стандартная реплика
        # чат-бота. Экран встречи должен называть человека или продукт, а не
        # предлагать помощь.
        user_name = ""
        try:
            if self.config is not None and hasattr(self.config, "get"):
                user_name = str(self.config.get("user_name", "") or "").strip()
        except Exception:
            user_name = ""
        title = QLabel(user_name or "RenikAI")
        title.setObjectName("welcomeTitle")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title, 0, Qt.AlignHCenter)
        sub = QLabel(tr("Модели, файлы и инструменты в одном рабочем пространстве"))
        sub.setObjectName("welcomeSub")
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(sub, 0, Qt.AlignHCenter)
        lay.addSpacing(12 if compact else 18)
        chips = QWidget()
        chips.setObjectName("welcomeGrid")
        grid = QGridLayout(chips)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        chip_icons = ("code", "tasks", "wrench", "prompt")
        try:
            _theme_key = str(self.config.get("theme", "aurora_studio")) if (self.config and hasattr(self.config, "get")) else "aurora_studio"
            _pal = PALETTES.get(_theme_key, PALETTES.get("standard_dark", {}))
            light_surface = relative_luminance(_pal.get("bg", "#0b0e14")) > 0.45
        except Exception:
            _pal = PALETTES.get("standard_dark", {})
            light_surface = False
        _panel_col = _pal.get("panel", "#ffffff" if light_surface else "#121722")
        _panel2_col = _pal.get("panel2", "#f1f5f9" if light_surface else "#171e2c")
        _border_col = _pal.get("border2", "#e2e8f0" if light_surface else "#1f293d")
        _txt_col = _pal.get("text", "#0f172a" if light_surface else "#eef2f8")
        _muted_col = _pal.get("muted", "#475569" if light_surface else "#8b9bb4")
        chip_tints = (
            (_panel2_col, _border_col),
            (_panel2_col, _border_col),
            (_panel2_col, _border_col),
            (_panel2_col, _border_col),
        )
        chip_css = (
            "QPushButton#welcomeChip {"
            f"background: {_panel_col};"
            f"border: 1px solid {_border_col};"
            "border-radius: 12px; min-height: 74px; padding: 0px; margin: 0px; text-align: left;"
            "}"
            "QPushButton#welcomeChip:hover {"
            f"background: {_panel2_col};"
            f"border: 1px solid {accent_hex};"
            "}"
        )
        for index, (caption, prompt) in enumerate(WELCOME_SUGGESTIONS):
            chip = QPushButton("")
            chip.setObjectName("welcomeChip")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setToolTip(prompt.strip() or caption)
            chip.setMinimumWidth(276)
            chip.setFixedHeight(74)
            chip.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            chip.setStyleSheet(chip_css)
            c_lay = QHBoxLayout(chip)
            c_lay.setContentsMargins(14, 12, 16, 12)
            c_lay.setSpacing(12)
            c_lay.setAlignment(Qt.AlignVCenter)

            bg_tint, br_tint = chip_tints[index % len(chip_tints)]
            badge = QToolButton()
            badge.setFixedSize(36, 36)
            badge.setFocusPolicy(Qt.NoFocus)
            badge.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            # decorate() а не setPixmap(): при смене темы иконка перекрасится
            # вместе с остальными, иначе на светлой карточке оставался белый штрих.
            decorate(badge, chip_icons[index % len(chip_icons)], 17)
            badge.setStyleSheet(
                f"QToolButton {{ background: {bg_tint};"
                f"border: 1px solid {br_tint};"
                "border-radius: 10px; padding: 0px; margin: 0px; }"
            )
            c_lay.addWidget(badge, 0, Qt.AlignVCenter)

            txt_col = QVBoxLayout()
            txt_col.setContentsMargins(0, 0, 0, 0)
            txt_col.setSpacing(2)
            txt_col.setAlignment(Qt.AlignVCenter)
            t_lbl = QLabel(tr(caption))
            t_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            t_col = _txt_col
            s_col = _muted_col
            a_col = accent_hex
            t_lbl.setStyleSheet(f"color:{t_col};font-size:12.5px;font-weight:700;background:transparent;padding:0px;margin:0px;")
            s_lbl = QLabel(tr(WELCOME_SUBTITLES[index % len(WELCOME_SUBTITLES)]))
            s_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            s_lbl.setStyleSheet(f"color:{s_col};font-size:10.5px;background:transparent;padding:0px;margin:0px;")
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(s_lbl)
            c_lay.addLayout(txt_col, 1)
            c_lay.setAlignment(txt_col, Qt.AlignVCenter)

            arr_lbl = QLabel("›")
            arr_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            arr_lbl.setStyleSheet(f"color:{a_col};font-size:16px;font-weight:600;background:transparent;padding:0px;margin:0px;")
            c_lay.addWidget(arr_lbl, 0, Qt.AlignVCenter)

            chip.clicked.connect(lambda _checked=False, value=prompt: self.suggestionChosen.emit(tr(value)))
            pass
            grid.addWidget(chip, index // 2, index % 2)
        lay.addWidget(chips, 0, Qt.AlignHCenter)
        lay.addSpacing(12)
        hub_text = "  " + tr("Нейросеть и приложения")
        actions_pill_row = QHBoxLayout()
        actions_pill_row.setSpacing(8)
        actions_pill_row.addStretch(1)

        welcome_pill_css = (
            f"QPushButton {{ background: {_panel_col}; border: 1px solid {_border_col};"
            f"border-radius: 10px; color: {_muted_col}; font-size: 11.5px; font-weight: 600; padding: 0 14px; min-height: 30px; }}"
            f"QPushButton:hover {{ background: {_panel2_col}; border-color: {accent_hex}; color: {_txt_col}; }}"
        )
        hub_pill = decorate(QPushButton(hub_text), "visual", 12)
        hub_pill.setObjectName("welcomeHubPill")
        hub_pill.setFixedHeight(30)
        hub_pill.setCursor(Qt.PointingHandCursor)
        hub_pill.setToolTip(tr("Подключение программ и нейросеть") + " · Ctrl+Shift+J")
        hub_pill.setStyleSheet(welcome_pill_css)
        hub_pill.clicked.connect(self.jarvisHubRequested.emit)
        actions_pill_row.addWidget(hub_pill)

        inbox_pill = decorate(QPushButton(" " + tr("Вхідні")), "info", 12)
        inbox_pill.setObjectName("welcomeActionBtn")
        inbox_pill.setFixedHeight(30)
        inbox_pill.setCursor(Qt.PointingHandCursor)
        inbox_pill.setStyleSheet(welcome_pill_css)
        inbox_pill.clicked.connect(self.openInboxRequested.emit)
        actions_pill_row.addWidget(inbox_pill)

        tasks_pill = decorate(QPushButton(" " + tr("Задачі")), "tasks", 12)
        tasks_pill.setObjectName("welcomeActionBtn")
        tasks_pill.setFixedHeight(30)
        tasks_pill.setCursor(Qt.PointingHandCursor)
        tasks_pill.setStyleSheet(welcome_pill_css)
        tasks_pill.clicked.connect(self.openTasksRequested.emit)
        actions_pill_row.addWidget(tasks_pill)

        setup_pill = decorate(QPushButton(" " + tr("Мастер настройки")), "sparkles", 12)
        setup_pill.setObjectName("welcomeSetupPill")
        setup_pill.setFixedHeight(30)
        setup_pill.setCursor(Qt.PointingHandCursor)
        setup_pill.setStyleSheet(welcome_pill_css)
        setup_pill.clicked.connect(self.openSetupRequested.emit)
        actions_pill_row.addWidget(setup_pill)

        actions_pill_row.addStretch(1)
        lay.addLayout(actions_pill_row)

        self.welcome_widget = wrap
        self.layout.addWidget(wrap)
        self._attach_drag_subtree(wrap)
        self._refresh_surface()

    def add_message(self, role, text="", attachments=None):
        if self.welcome_widget:
            self.layout.removeWidget(self.welcome_widget)
            self.welcome_widget.hide()
            self.welcome_widget.setParent(None)
            self.welcome_widget.deleteLater()
            self.welcome_widget = None
        theme = str(self.config.get("theme", "")) if self.config else ""
        branded = theme == "renikai"
        accent = ""
        if self.config:
            try:
                from .theme_engine import accent_rgb
                accent = "#%02x%02x%02x" % tuple(accent_rgb(self.config))
            except Exception:                               # noqa: BLE001
                accent = ""
        bubble = Bubble(role, text, attachments or [], self._effective_width or self.message_width, branded=branded, accent=accent, config=self.config)
        bubble.linkActivated.connect(self.linkClicked.emit)
        bubble.editRequested.connect(self.editRequested.emit)
        bubble.retryRequested.connect(self.retryRequested.emit)
        bubble.codeCopied.connect(self.codeCopied.emit)
        bubble.saveCodeRequested.connect(self.saveCodeRequested.emit)
        bubble.speakRequested.connect(self.speakRequested.emit)
        bubble.followupChosen.connect(self.followupChosen.emit)
        bubble.branchRequested.connect(self.branchRequested.emit)
        bubble.undoRequested.connect(self.undoRequested.emit)
        bubble.pinToggled.connect(lambda _b, _p: self.pinChanged.emit())
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1 if role == "user" else 0)
        row.addWidget(bubble)
        row.addStretch(0 if role == "user" else 1)
        wrapper = QWidget()
        wrapper.setLayout(row)
        self.messages.append(wrapper)
        self.layout.addWidget(wrapper)
        self._attach_drag_subtree(wrapper)
        self._archive_overflow()
        # Проверка дешёвая (два сравнения), зато хвост держится ровно в
        # пределах лимита, а не «до следующего срабатывания архивации».
        self._drop_ancient_messages()
        anim.grow_in(wrapper, anim.FAST, self.config)
        self.hasMessagesChanged.emit(True)
        self._refresh_surface()
        if role == "user":
            QTimer.singleShot(0, self, self.scroll_to_bottom)
        else:
            QTimer.singleShot(0, self, self.scroll_if_near_bottom)
        return bubble

    def scroll_if_near_bottom(self, threshold: int = 160):
        """Follow bottom only when reader hasn't scrolled up to read earlier messages."""
        bar = self.verticalScrollBar()
        if (bar.maximum() - bar.value()) <= threshold:
            self.scroll_to_bottom(smooth=True)

    @property
    def bubbles(self):
        return [
            b for w in getattr(self, "messages", [])
            for b in [w.findChild(Bubble)]
            if b is not None and widget_alive(b)
        ]

    def pinned_bubbles(self):
        return [b for b in self.bubbles if getattr(b, "is_pinned", False)]

    def truncate_from_bubble(self, bubble) -> bool:
        """Detach and remove ``bubble`` and all subsequent messages from the view."""
        target_idx = None
        for idx, wrapper in enumerate(self.messages):
            inner = wrapper.findChild(Bubble) if widget_alive(wrapper) else None
            if inner is bubble:
                target_idx = idx
                break
        if target_idx is None:
            return False
        to_remove = self.messages[target_idx:]
        del self.messages[target_idx:]
        self._attached_from = min(self._attached_from, len(self.messages))
        for wrapper in to_remove:
            if widget_alive(wrapper):
                self.layout.removeWidget(wrapper)
                wrapper.hide()
                wrapper.setParent(None)
                wrapper.deleteLater()
        self._update_archive_bar()
        has_msgs = bool(self.messages)
        self.hasMessagesChanged.emit(has_msgs)
        self.pinChanged.emit()
        self._refresh_surface()
        return True

    def scroll_to_bubble(self, bubble):
        if not widget_alive(bubble):
            return
        parent = bubble.parentWidget() or bubble
        self.ensureWidgetVisible(parent, 0, 80)

    def scroll_to_bottom(self, smooth=True):
        """Доехать до конца диалога — плавно, чтобы взгляд не терял место."""
        bar = self.verticalScrollBar()
        if smooth:
            anim.smooth_scroll(bar, bar.maximum(), anim.NORMAL, self.config)
        else:
            bar.setValue(bar.maximum())

    def _archive_overflow(self):
        """Detach oldest wrappers so the rendered height stays under Qt limits."""
        attached = len(self.messages) - self._attached_from
        if attached <= self.MAX_ATTACHED_MESSAGES:
            return
        for _ in range(attached - self.KEEP_ATTACHED_MESSAGES):
            wrapper = self.messages[self._attached_from]
            self.layout.removeWidget(wrapper)
            wrapper.setVisible(False)
            self._attached_from += 1
        self._drop_ancient_messages()
        self._update_archive_bar()
        self._refresh_surface()

    def _drop_ancient_messages(self):
        """Освободить самые старые отсоединённые обёртки (утечка памяти).

        Сообщения остаются в БД: кнопка «Показать предыдущие» перестаёт
        доставать только то, что вышло за MAX_RETAINED_MESSAGES — такую
        историю пользователь всё равно смотрит перезагрузкой чата.
        """
        excess = len(self.messages) - self.MAX_RETAINED_MESSAGES
        if excess <= 0:
            return
        # Удаляем только то, что уже отсоединено от layout.
        excess = min(excess, self._attached_from)
        if excess <= 0:
            return
        for wrapper in self.messages[:excess]:
            wrapper.setParent(None)
            wrapper.deleteLater()
        del self.messages[:excess]
        self._attached_from -= excess

    def _update_archive_bar(self):
        if self._attached_from <= 0:
            self._remove_archive_bar()
            return
        if not self.archive_bar:
            self.archive_bar = QPushButton()
            self.archive_bar.setObjectName("archiveBar")
            self.archive_bar.setCursor(Qt.PointingHandCursor)
            self.archive_bar.clicked.connect(self._restore_archive)
        self.archive_bar.setText(f"↑  Показать предыдущие сообщения ({self._attached_from})")
        if self.layout.indexOf(self.archive_bar) < 0:
            self.layout.insertWidget(0, self.archive_bar)
        self.layout.setAlignment(self.archive_bar, Qt.AlignHCenter)
        self.archive_bar.setVisible(True)

    def _remove_archive_bar(self):
        if self.archive_bar:
            self.layout.removeWidget(self.archive_bar)
            self.archive_bar.setVisible(False)

    def _restore_archive(self):
        if self._attached_from <= 0:
            return
        count = min(self.RESTORE_CHUNK, self._attached_from)
        start = self._attached_from - count
        batch = self.messages[start:self._attached_from]
        first_attached = self.messages[self._attached_from] if self._attached_from < len(self.messages) else None
        old_y = first_attached.mapTo(self.body, QPoint(0, 0)).y() if first_attached else 0
        bar_old = self.verticalScrollBar().value()
        base = 1 if (self.archive_bar and self.archive_bar.isVisible()) else 0
        for offset, wrapper in enumerate(batch):
            self.layout.insertWidget(base + offset, wrapper)
            wrapper.setVisible(True)
        self._attached_from = start
        self._update_archive_bar()

        def anchor():
            if first_attached:
                new_y = first_attached.mapTo(self.body, QPoint(0, 0)).y()
                self.verticalScrollBar().setValue(max(0, bar_old + new_y - old_y))
        QTimer.singleShot(0, self, anchor)