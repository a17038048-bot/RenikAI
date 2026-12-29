"""Theme engine for RenikAI.

The default theme is a quiet, editor-like workspace. Cinematic and neon themes
remain available for users who explicitly choose them.
"""
from __future__ import annotations

from core import app_profile


THEME_NAMES = {
    "opencode": "OpenCode · Graphite",
    "tactical_hud": "Tactical HUD",
    "standard_dark": "Standard · Dark",
    "standard_light": "Standard · Light",
    "minimax_chat": "Minimax Code · Clean",
    "chatgpt_style": "ChatGPT-style · Centered",
    "ember_hud": "Ember HUD · Cinematic",
    "neon_glass": "Neon Glass",
    "kimi_dark": "Kimi Night",
    "chatgpt_graphite": "ChatGPT Graphite",
    "amoled": "AMOLED Black",
    "light": "Светлая",
    "aurora_studio": "Aurora · Studio",
    # Фирменная тема RenikAi: бездна #010103, неоновый циан #00f0ff,
    # стеклянные панели и гексагональное ядро. См. PALETTES["renikai"].
    "renikai": "RenikAi · God Mode",
    # Тема из Enigma CS2: жидкое матовое стекло, алые капсулы и сглаженные слайдеры
    "liquid_glass": "Liquid Glass · Enigma",
    # Эффект Mica Windows 11 с глубоким матовым размытием
    "mica_blur": "Mica Blur · Frosted",
    "default_dark": "Default Dark",
    "catppuccin": "Catppuccin · Mocha",
    "dracula": "Dracula",
    "everforest": "Everforest",
    "gruvbox_material": "Gruvbox Material",
    "monokai": "Monokai",
    "nord": "Nord",
    "one_dark_pro": "One Dark Pro",
    "tokyo_night": "Tokyo Night",
    "solarized_dark": "Solarized Dark",
    "vesper": "Vesper",
    # Палитры Cozy были в PALETTES, но не в списке тем: пресеты ссылались на
    # них, а выбрать тему в списке было нельзя. `tests/test_regressions.py`
    # сверяет два набора — теперь они совпадают.
    "astra_graphite": "Графит · Cozy",
    "astra_charcoal": "Уголь · Cozy",
    "astra_mist": "Дымка · Cozy",
    "astra_paper": "Бумага · Cozy",
}

# The navigation surface has a dedicated contrast pair; it does not overwrite the user's accent.
GLASS_ACCENT = "#4da3ff"
GLASS_LIME = GLASS_ACCENT  # старое имя: на него ещё ссылаются тесты и модули
GLASS_INK = "#0b1a2e"

ACCENT_NAMES = {
    "cyan": "Cyber cyan",
    "magenta": "Magenta Ops",
    "mavis": "Mavis · signature",
    "amber": "Amber HUD",
    "violet": "Violet",
    "green": "Green",
    "rose": "Rose",
    "blue": "Studio blue",
    "aurora": "Aurora teal",
    # Алый акцент Liquid Glass / Enigma
    "crimson": "Liquid Crimson",
    # Фирменный акцент RenikAi — неоновый циан #00f0ff («кровь бренда»).
    "neon": "RenikAi · Neon Core",
}

# Each accent is (primary, hover, dim, foreground).
ACCENTS = {
    "cyan": ("#00d4ff", "#36e3ff", "#0a2a36", "#d6f8ff"),
    "magenta": ("#ff3df0", "#ff6df4", "#3a0f3a", "#ffd6f8"),
    # Mavis signature: warm pink-magenta with a cool cyan edge — distinguishable
    # from the standard magenta so a user can pick "the Mavis look" at a glance.
    "mavis": ("#ff4fb1", "#ff7ac6", "#3a0f29", "#ffe0f1"),
    "amber": ("#ff9a3c", "#ffba66", "#3a2410", "#ffe6cc"),
    "violet": ("#6d5dfc", "#7d70ff", "#2a2457", "#c9c3ff"),
    "green": ("#10a37f", "#19b990", "#153f36", "#b9f3e3"),
    "rose": ("#e4528d", "#ef6fa3", "#57233a", "#ffd0e2"),
    # Studio blue — спокойный рабочий акцент для светлых и нейтральных тем.
    "blue": ("#3b82f6", "#5b9bff", "#12233f", "#dbeafe"),
    # Aurora teal — прохладный «северный» акцент темы Aurora Studio.
    "aurora": ("#35d0ba", "#5fe0cd", "#0e2f2b", "#d6fff7"),
    # Liquid Crimson — сочный алый акцент стиля Liquid Glass / Enigma
    "crimson": ("#ff3355", "#ff5c77", "#3a0e18", "#ffe5eb"),
    # RenikAi · Neon Core — фирменный циан бренда (#00f0ff) с холодным
    # свечением. Основной акцент темы "renikai".
    "neon": ("#00f0ff", "#5ff7ff", "#04262b", "#d6feff"),
}

# Ключ «свой цвет»: производные оттенки считаются из accent_custom.
CUSTOM_ACCENT = "custom"
ACCENT_NAMES[CUSTOM_ACCENT] = "Свой цвет…"


def _hex_to_rgb(value: str):
    value = str(value or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        raise ValueError(f"bad hex: {value!r}")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def ink_on(color: str) -> str:
    """Краска для текста на сплошной заливке ``color``.

    Считается по относительной яркости (WCAG). Белый текст на неоновом
    #00f0ff даёт контраст 1.2:1 — подпись «Включить» сливается с заливкой,
    хотя кнопка выглядит ярко. Тёмная краска на том же фоне даёт 11:1.
    """
    try:
        r, g, b = _hex_to_rgb(color)
    except ValueError:
        return "#f2fbff"

    def channel(value):
        v = value / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    lum = (0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b))
    return "#04121a" if lum > 0.32 else "#f2fbff"


def _rgb_to_hex(r, g, b) -> str:
    clamp = lambda v: max(0, min(255, int(round(v))))  # noqa: E731
    return f"#{clamp(r):02x}{clamp(g):02x}{clamp(b):02x}"


def _mix(color: str, other: str, amount: float) -> str:
    """amount=0 → color, amount=1 → other."""
    r1, g1, b1 = _hex_to_rgb(color)
    r2, g2, b2 = _hex_to_rgb(other)
    k = max(0.0, min(1.0, float(amount)))
    return _rgb_to_hex(r1 + (r2 - r1) * k, g1 + (g2 - g1) * k, b1 + (b2 - b1) * k)


def relative_luminance(color: str) -> float:
    """WCAG-яркость 0..1 — по ней выбираем читаемый текст на акценте."""
    channels = []
    for value in _hex_to_rgb(color):
        srgb = value / 255.0
        channels.append(srgb / 12.92 if srgb <= 0.03928 else ((srgb + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def derive_accent(color: str):
    """Полная акцентная четвёрка из ОДНОГО цвета.

    Возвращает (primary, hover, dim, foreground) — как в ACCENTS, поэтому
    остальной движок тем не знает, откуда цвет: из пресета или от юзера.
    * hover — светлее на 18% (к белому);
    * dim   — тёмная подложка (к почти-чёрному), для chip/selected;
    * fg    — читаемый текст поверх акцента (WCAG-яркость).
    """
    try:
        primary = _rgb_to_hex(*_hex_to_rgb(color))
    except ValueError:
        primary = ACCENTS["cyan"][0]
    hover = _mix(primary, "#ffffff", 0.18)
    dim = _mix(primary, "#0b0d10", 0.80)
    foreground = _mix(primary, "#ffffff", 0.72) if relative_luminance(primary) < 0.42 \
        else _mix(primary, "#05090c", 0.78)
    return primary, hover, dim, foreground


def accent_quad(config):
    """Акцент активной конфигурации: пресет ACCENTS или свой цвет."""
    theme = str(_merged(config, "theme", "") or "").lower()
    default_accent = "crimson" if theme in ("liquid_glass", "enigma") else "cyan"
    key = _merged(config, "accent", default_accent)
    if key in ("cyan", "neon") and theme in ("liquid_glass", "enigma"):
        key = "crimson"
    if key == "neon" and theme == "standard_dark":
        # Синее стекло standard_dark: старый акцент «neon» (#00f0ff) давал
        # бирюзовые кнопки рядом с синей навигацией — сводим к одному цвету.
        return derive_accent(GLASS_ACCENT)
    if key == CUSTOM_ACCENT:
        return derive_accent(config.get("accent_custom", "#ff3355" if theme in ("liquid_glass", "enigma") else "#00d4ff"))
    return ACCENTS.get(key, ACCENTS[default_accent])


def accent_rgb(config):
    """(r, g, b) активного акцента — для виджетов, что рисуют себя сами.

    Одно место на весь интерфейс: HUD-хром (``ui/hud_chrome.py``) и
    кинематографический слой (``ui/cinematic.py``) берут акцент отсюда, а не
    держат собственные таблицы. Иначе новый акцент (например, фирменный
    ``neon``) дорисовывался бы старым цветом в тех слоях, куда его не вписали.
    """
    return _hex_to_rgb(accent_quad(config)[0])


# Готовые «образы» интерфейса для студии оформления: одним кликом
# согласованный набор (тема + акцент + геометрия + плотность).
APPEARANCE_PRESETS = {
    "renikai_godmode": {
        "label": "RenikAi · God Mode",
        "hint": "Фирменный стиль RenikAi: бездна #010103, неоновый циан #00f0ff, "
                "стеклянные панели, гексагональное ядро и HUD-хром",
        "values": {"theme": "renikai", "accent": "neon", "corner_radius": 10,
                   "neon_strength": 88, "density": "comfortable", "ui_mode": "tactical",
                   "glass_opacity": 58, "font_size": 14},
    },
    "aurora_studio": {
        "label": "Aurora Studio · рабочая",
        "hint": "Студийная тёмная тема: глубокий графит, бирюзовый акцент, без неона — для кода, Blender и монтажа",
        "values": {"theme": "aurora_studio", "accent": "aurora", "corner_radius": 12,
                   "neon_strength": 22, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "graphite_calm": {
        "label": "Graphite · спокойный",
        "hint": "Тихая рабочая среда: мягкий графит, зелёный акцент, без неона",
        "values": {"theme": "opencode", "accent": "green", "corner_radius": 8,
                   "neon_strength": 0, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "neon_night": {
        "label": "Neon Night · синее свечение",
        "hint": "Тёмно-синяя ночь, яркий cyan, стеклянные панели",
        "values": {"theme": "neon_glass", "accent": "cyan", "corner_radius": 16,
                   "neon_strength": 85, "density": "comfortable", "ui_mode": "tactical",
                   "glass_opacity": 88, "font_size": 14},
    },
    "tactical_ops": {
        "label": "Tactical Ops · HUD",
        "hint": "Боевой HUD: скобки, моно-чипы, максимум акцентных рамок",
        "values": {"theme": "tactical_hud", "accent": "cyan", "corner_radius": 8,
                   "neon_strength": 75, "density": "compact", "ui_mode": "tactical",
                   "glass_opacity": 94, "font_size": 13},
    },
    "ember_cinema": {
        "label": "Ember · кинематограф",
        "hint": "Тёплый янтарь на угле, крупные скругления",
        "values": {"theme": "ember_hud", "accent": "amber", "corner_radius": 18,
                   "neon_strength": 70, "density": "comfortable", "ui_mode": "tactical",
                   "glass_opacity": 92, "font_size": 14},
    },
    "amoled_pure": {
        "label": "AMOLED · чистый чёрный",
        "hint": "Абсолютный чёрный фон, экономия батареи, один акцент",
        "values": {"theme": "amoled", "accent": "cyan", "corner_radius": 12,
                   "neon_strength": 35, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "mavis_signature": {
        "label": "Mavis · подпись",
        "hint": "Розово-магентовый почерк RenikAI на графите",
        "values": {"theme": "kimi_dark", "accent": "mavis", "corner_radius": 14,
                   "neon_strength": 55, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 96, "font_size": 14},
    },
    "daylight_clean": {
        "label": "Daylight · светлый",
        "hint": "Светлая чистая тема для яркой комнаты",
        "values": {"theme": "chatgpt_style", "accent": "green", "corner_radius": 14,
                   "neon_strength": 10, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "liquid_glass": {
        "label": "Liquid Glass · Enigma",
        "hint": "Тёмный матовый акрил с жидким стеклом, алыми капсулами и сглаженными слайдерами из Enigma CS2",
        "values": {"theme": "liquid_glass", "accent": "crimson", "corner_radius": 12,
                   "neon_strength": 65, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 75, "font_size": 14},
    },
    "mica_blur": {
        "label": "Mica Blur · Frosted",
        "hint": "Эффект матового стекла Mica с глубоким размытием и неоновым свечением",
        "values": {"theme": "mica_blur", "accent": "neon", "corner_radius": 14,
                   "neon_strength": 75, "density": "comfortable", "ui_mode": "tactical",
                   "glass_opacity": 60, "font_size": 14},
    },
    "default_dark": {
        "label": "Default Dark · Obsidian",
        "hint": "Классическая глубокая тема (#070708) с синим акцентом и мягким контрастом",
        "values": {"theme": "default_dark", "accent": "blue", "corner_radius": 12,
                   "neon_strength": 15, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "catppuccin": {
        "label": "Catppuccin · Mocha",
        "hint": "Пастельно-лавандовый графит с мягкими контурами — комфорт для долгой работы",
        "values": {"theme": "catppuccin", "accent": "violet", "corner_radius": 12,
                   "neon_strength": 18, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "dracula": {
        "label": "Dracula",
        "hint": "Знаковая фиолетово-угольная палитра Dracula с высокой читаемостью кода",
        "values": {"theme": "dracula", "accent": "violet", "corner_radius": 11,
                   "neon_strength": 24, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "everforest": {
        "label": "Everforest",
        "hint": "Спокойный лесной оливково-графитовый фон с тёплым зелёным акцентом",
        "values": {"theme": "everforest", "accent": "green", "corner_radius": 12,
                   "neon_strength": 12, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "gruvbox_material": {
        "label": "Gruvbox Material",
        "hint": "Тёплый винтажный уголь и мягкий янтарный акцент без утомления глаз",
        "values": {"theme": "gruvbox_material", "accent": "amber", "corner_radius": 11,
                   "neon_strength": 14, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "nord": {
        "label": "Nord · Arctic",
        "hint": "Холодный скандинавский сине-серый шифер и арктический бирюзовый",
        "values": {"theme": "nord", "accent": "cyan", "corner_radius": 12,
                   "neon_strength": 16, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "tokyo_night": {
        "label": "Tokyo Night",
        "hint": "Ночной индиго-графит с неоновым синим акцентом для кода",
        "values": {"theme": "tokyo_night", "accent": "blue", "corner_radius": 12,
                   "neon_strength": 22, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "vesper": {
        "label": "Vesper",
        "hint": "Минималистичный почти чёрный (#0b0b0b) с мягким пепельным янтарём",
        "values": {"theme": "vesper", "accent": "amber", "corner_radius": 12,
                   "neon_strength": 10, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
    "astra_graphite": {
        "label": "Графит (Cozy)",
        "hint": "Уютная графитовая база с мягким лавандовым акцентом",
        "values": {"theme": "astra_graphite", "accent": "violet", "corner_radius": 14,
                   "neon_strength": 18, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 92, "font_size": 14},
    },
    "astra_charcoal": {
        "label": "Уголь (Cozy)",
        "hint": "Глубокий тёплый уголь и мягкий бирюзовый акцент без нагрузки на глаза",
        "values": {"theme": "astra_charcoal", "accent": "cyan", "corner_radius": 14,
                   "neon_strength": 15, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 95, "font_size": 14},
    },
    "astra_mist": {
        "label": "Дымка (Cozy)",
        "hint": "Спокойная дымчато-серая палитра с тёплым золотым акцентом",
        "values": {"theme": "astra_mist", "accent": "amber", "corner_radius": 14,
                   "neon_strength": 12, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 90, "font_size": 14},
    },
    "astra_paper": {
        "label": "Бумага (Cozy Light)",
        "hint": "Тёплая светлая бумага с мягким контрастом для долгого чтения",
        "values": {"theme": "astra_paper", "accent": "violet", "corner_radius": 14,
                   "neon_strength": 8, "density": "comfortable", "ui_mode": "standard",
                   "glass_opacity": 100, "font_size": 14},
    },
}


# Per-theme palette. Kept compact: only colours that actually drive the look.
PALETTES = {
    "opencode": {
        "bg": "#0f1011",
        "panel": "#151617",
        "panel2": "#1c1d1f",
        "toolbar": "#121314",
        "shell": "#0f1011",
        "border": "#303235",
        "border2": "#242628",
        "text": "#e7e7e7",
        "muted": "#8b8d91",
        "ai": "#0f1011",
        "input": "#191a1c",
        "user": "#252729",
        "white": "#ffffff",
        "warn": "#d7a94b",
    },
    "tactical_hud": {
        "bg": "#0a0d12",
        "panel": "#10141c",
        "panel2": "#161b25",
        "toolbar": "#0c1018",
        "shell": "#0a0d12",
        "border": "#243043",
        "border2": "#1a2030",
        "text": "#e6edf6",
        "muted": "#7e8a9c",
        "ai": "#11161f",
        "input": "#131923",
        "user": "#00d4ff",
        "white": "#ffffff",
        "warn": "#ffb86b",
    },
    "standard_dark": {
        # Deep glass-blue dark: matches the navigation glass and is not a black slab.
        "bg": "#0f141d",
        "panel": "#151c28",
        "panel2": "#1b2331",
        "toolbar": "#111823",
        "shell": "#0f141d",
        "border": "#2a3648",
        "border2": "#1f2a3a",
        "text": "#eef3fa",
        "muted": "#98a7bd",
        "ai": "#171f2c",
        "input": "#141b27",
        "user": "#22304a",
        "white": "#ffffff",
        "warn": "#f0b45a",
    },
    "standard_light": {
        # Light counterpart of standard_dark.
        "bg": "#f4f4f5",
        "panel": "#ffffff",
        "panel2": "#f7f7f8",
        "toolbar": "#fafafa",
        "shell": "#f4f4f5",
        "border": "#dadce0",
        "border2": "#e6e7eb",
        "text": "#1f2024",
        "muted": "#6b7280",
        "ai": "#ffffff",
        "input": "#ffffff",
        "user": "#3284ff",
        "white": "#ffffff",
        "warn": "#b45309",
    },
    "minimax_chat": {
        # A clean, IDE-flavoured client: white panels on a soft grey background.
        "bg": "#f3f4f6",
        "panel": "#ffffff",
        "panel2": "#f8fafc",
        "toolbar": "#ffffff",
        "shell": "#f3f4f6",
        "border": "#d1d5db",
        "border2": "#e5e7eb",
        "text": "#111827",
        "muted": "#6b7280",
        "ai": "#f8fafc",
        "input": "#ffffff",
        "user": "#4338ca",
        "white": "#ffffff",
        "warn": "#b45309",
    },
    "chatgpt_style": {
        # Centered canvas with subtle two-tone bubbles, similar to ChatGPT web.
        "bg": "#f7f7f8",
        "panel": "#ffffff",
        "panel2": "#f4f4f5",
        "toolbar": "#ffffff",
        "shell": "#ececec",
        "border": "#d4d4d8",
        "border2": "#e4e4e7",
        "text": "#202123",
        "muted": "#6b7280",
        "ai": "#f7f7f8",
        "input": "#ffffff",
        "user": "#d1d5db",
        "white": "#ffffff",
        "warn": "#b45309",
    },
    "ember_hud": {
        "bg": "#05070b", "panel": "#0d1119", "panel2": "#151b25", "toolbar": "#090d14",
        "shell": "#05070b",
        "border": "#815142", "border2": "#243343", "text": "#f5f7f8", "muted": "#9eabb7",
        "ai": "#0d141d", "input": "#111922", "user": "#ff6338", "white": "#ffffff",
        "warn": "#ffb86b",
    },
    "neon_glass": {
        "bg": "#070a11", "panel": "#101827", "panel2": "#172238", "toolbar": "#0d1422",
        "shell": "#070a11",
        "border": "#46618b", "border2": "#263a5a", "text": "#f7faff", "muted": "#a9b9d2",
        "ai": "#111a2a", "input": "#121c2c", "user": "#00cfee", "white": "#ffffff",
        "warn": "#ffb86b",
    },
    "kimi_dark": {
        "bg": "#0b0e13", "panel": "#10141b", "panel2": "#151a22", "toolbar": "#0e1218",
        "shell": "#0b0e13",
        "border": "#2b3340", "border2": "#202631", "text": "#e9edf5", "muted": "#8c96a8",
        "ai": "#141922", "input": "#151a22", "user": "#6d5dfc", "white": "#ffffff",
        "warn": "#ffb86b",
    },
    "chatgpt_graphite": {
        "bg": "#171717", "panel": "#212121", "panel2": "#2f2f2f", "toolbar": "#1b1b1b",
        "shell": "#171717",
        "border": "#414141", "border2": "#303030", "text": "#ececec", "muted": "#a7a7a7",
        "ai": "#212121", "input": "#2f2f2f", "user": "#10a37f", "white": "#ffffff",
        "warn": "#ffb86b",
    },
    "amoled": {
        "bg": "#000000", "panel": "#070707", "panel2": "#101010", "toolbar": "#050505",
        "shell": "#000000",
        "border": "#292929", "border2": "#1b1b1b", "text": "#f3f3f3", "muted": "#929292",
        "ai": "#0c0c0c", "input": "#101010", "user": "#00cfee", "white": "#ffffff",
        "warn": "#ffb86b",
    },
    "light": {
        "bg": "#f7f7f8", "panel": "#ffffff", "panel2": "#ffffff", "toolbar": "#ffffff",
        "shell": "#f7f7f8",
        "border": "#d9dde5", "border2": "#e5e7ec", "text": "#202123", "muted": "#6b7280",
        "ai": "#ffffff", "input": "#ffffff", "user": "#3284ff", "white": "#ffffff",
        "warn": "#b45309",
    },
    # Aurora Studio — «студийная» тёмная тема: глубокая сине-графитовая база,
    # прохладный бирюзовый акцент, мягкие границы и без агрессивного неона.
    # Рассчитана на длинную работу: код, Blender, монтаж, автоматизация.
    "aurora_studio": {
        "bg": "#0b0f14", "panel": "#121820", "panel2": "#182029", "toolbar": "#0e141b",
        "shell": "#0b0f14",
        "border": "#2b3a4a", "border2": "#1e2833", "text": "#eaf2f8", "muted": "#93a4b5",
        "ai": "#141b24", "input": "#161e27", "user": "#35d0ba", "white": "#ffffff",
        "warn": "#f0b46b",
    },
    # RenikAi · God Mode — фирменная тема бренда.
    # Якоря палитры заданы гайдом (gemini-code-1791733491350):
    #   * фон — бездна #010103 (Deep Space Black, НИКОГДА не чистый #000000);
    #   * акцент — неоновый циан #00f0ff (жизненная сила бренда);
    #   * warn — Quantum Red #ff0055, и ТОЛЬКО он: ошибки, перегрузка, «Warp».
    # Панели — «стекло»: база #05080f (гайд: rgba(5,8,15,.5)), прозрачность
    # задаёт настройка glass_opacity (по умолчанию 58 → панель полупрозрачна).
    # Границы — циан на 20% (гайд: rgba(0,240,255,.2)), отсюда холодные
    # #123a45 / #0b2229: QSS не умеет alpha в hex, поэтому берём уже смешанный.
    "renikai": {
        "bg": "#010103", "panel": "#060a12", "panel2": "#0c121d", "toolbar": "#04070e",
        "shell": "#010103",
        "border": "#193642", "border2": "#0f222a", "text": "#e4edf7", "muted": "#88a0b5",
        "ai": "#070b13", "input": "#080d16", "user": "#00f0ff", "white": "#ffffff",
        "warn": "#ff0055",
    },
    # Liquid Glass из Enigma CS2: титан, шлифованный металл, зеркальные фасеты и алый неон
    "liquid_glass": {
        "bg": "#12141c", "panel": "#1d212d", "panel2": "#282e3e", "toolbar": "#1a1d27",
        "shell": "#12141c",
        "border": "#3c455b", "border2": "#262b3a", "text": "#f4f6fa", "muted": "#96a1b5",
        "ai": "#1c202b", "input": "#222735", "user": "#ff3355", "white": "#ffffff",
        "warn": "#ff3355",
    },
    # Mica Blur: эффект матового стекла с глубоким размытием и неоновым свечением
    "mica_blur": {
        "bg": "#0d1017", "panel": "#131822", "panel2": "#1a2130", "toolbar": "#0f131c",
        "shell": "#0d1017",
        "border": "#2a3547", "border2": "#1c2432", "text": "#eef3fb", "muted": "#8290a6",
        "ai": "#121722", "input": "#151b26", "user": "#00f0ff", "white": "#ffffff",
        "warn": "#ff3355",
    },
    "default_dark": {
        "bg": "#070708", "panel": "#101114", "panel2": "#181a1f", "toolbar": "#0c0d10",
        "shell": "#070708",
        "border": "#272a32", "border2": "#1c1f25", "text": "#f1f5f9", "muted": "#8e96a4",
        "ai": "#111318", "input": "#14161b", "user": "#2F71E3", "white": "#ffffff",
        "warn": "#ef4444",
    },
    "catppuccin": {
        "bg": "#11111b", "panel": "#181825", "panel2": "#1e1e2e", "toolbar": "#141420",
        "shell": "#11111b",
        "border": "#313244", "border2": "#252636", "text": "#cdd6f4", "muted": "#9399b2",
        "ai": "#181825", "input": "#1e1e2e", "user": "#cba6f7", "white": "#cdd6f4",
        "warn": "#f38ba8",
    },
    "dracula": {
        "bg": "#191a21", "panel": "#21222c", "panel2": "#282a36", "toolbar": "#1d1e27",
        "shell": "#191a21",
        "border": "#3b3f52", "border2": "#2b2e3d", "text": "#f8f8f2", "muted": "#8d96b8",
        "ai": "#21222c", "input": "#262833", "user": "#bd93f9", "white": "#f8f8f2",
        "warn": "#ff5555",
    },
    "everforest": {
        "bg": "#1e2326", "panel": "#272e33", "panel2": "#2e383c", "toolbar": "#22282c",
        "shell": "#1e2326",
        "border": "#414b50", "border2": "#323a3f", "text": "#d3c6aa", "muted": "#859289",
        "ai": "#252c30", "input": "#2b3338", "user": "#a7c080", "white": "#e5dec9",
        "warn": "#e67e80",
    },
    "gruvbox_material": {
        "bg": "#141617", "panel": "#1d2021", "panel2": "#282828", "toolbar": "#191b1c",
        "shell": "#141617",
        "border": "#3c3836", "border2": "#2c2928", "text": "#d4be98", "muted": "#928374",
        "ai": "#1d2021", "input": "#252423", "user": "#d8a657", "white": "#ebdbb2",
        "warn": "#ea6962",
    },
    "monokai": {
        "bg": "#171814", "panel": "#22231e", "panel2": "#2b2c25", "toolbar": "#1c1d18",
        "shell": "#171814",
        "border": "#3e4035", "border2": "#2d2e26", "text": "#f8f8f2", "muted": "#909184",
        "ai": "#21221d", "input": "#272822", "user": "#a6e22e", "white": "#f8f8f2",
        "warn": "#f92672",
    },
    "nord": {
        "bg": "#242933", "panel": "#2e3440", "panel2": "#3b4252", "toolbar": "#292f3a",
        "shell": "#242933",
        "border": "#434c5e", "border2": "#353c4b", "text": "#eceff4", "muted": "#8e9bb0",
        "ai": "#2e3440", "input": "#333947", "user": "#88c0d0", "white": "#eceff4",
        "warn": "#bf616a",
    },
    "one_dark_pro": {
        "bg": "#181a1f", "panel": "#21252b", "panel2": "#282c34", "toolbar": "#1c1f25",
        "shell": "#181a1f",
        "border": "#383e4a", "border2": "#2b303a", "text": "#abb2bf", "muted": "#7d8594",
        "ai": "#21252b", "input": "#252931", "user": "#61afef", "white": "#e5e9f0",
        "warn": "#e06c75",
    },
    "tokyo_night": {
        "bg": "#13141c", "panel": "#1a1b26", "panel2": "#24283b", "toolbar": "#161720",
        "shell": "#13141c",
        "border": "#343a55", "border2": "#24283b", "text": "#c0caf5", "muted": "#7aa2f7",
        "ai": "#1a1b26", "input": "#1f2230", "user": "#7aa2f7", "white": "#e0e8ff",
        "warn": "#f7768e",
    },
    "solarized_dark": {
        "bg": "#001e26", "panel": "#002b36", "panel2": "#073642", "toolbar": "#00242e",
        "shell": "#001e26",
        "border": "#194a57", "border2": "#0b3b47", "text": "#eee8d5", "muted": "#839496",
        "ai": "#002b36", "input": "#04323d", "user": "#2aa198", "white": "#fdf6e3",
        "warn": "#dc322f",
    },
    "vesper": {
        "bg": "#0b0b0b", "panel": "#101010", "panel2": "#1a1a1a", "toolbar": "#0e0e0e",
        "shell": "#0b0b0b",
        "border": "#262626", "border2": "#1a1a1a", "text": "#f4f4f5", "muted": "#8b8b90",
        "ai": "#111111", "input": "#161616", "user": "#ffc799", "white": "#ffffff",
        "warn": "#ff6b6b",
    },
    "astra_graphite": {
        "bg": "#181a20", "panel": "#1f222a", "panel2": "#272b36", "toolbar": "#1b1d24",
        "shell": "#181a20",
        "border": "#323746", "border2": "#262a35", "text": "#eceef4", "muted": "#9aa3b8",
        "ai": "#1e2129", "input": "#242832", "user": "#c4b5fd", "white": "#f8fafc",
        "warn": "#f87171",
    },
    "astra_charcoal": {
        "bg": "#121316", "panel": "#191b1f", "panel2": "#21242a", "toolbar": "#15171a",
        "shell": "#121316",
        "border": "#2b2f38", "border2": "#20232a", "text": "#e6edf3", "muted": "#8b949e",
        "ai": "#17191d", "input": "#1e2026", "user": "#67e8f9", "white": "#f0f6fc",
        "warn": "#f87171",
    },
    "astra_mist": {
        "bg": "#1f242d", "panel": "#262c37", "panel2": "#2f3644", "toolbar": "#222731",
        "shell": "#1f242d",
        "border": "#3b4354", "border2": "#2e3543", "text": "#edf2f7", "muted": "#a0aec0",
        "ai": "#242a35", "input": "#2b323f", "user": "#fcd34d", "white": "#ffffff",
        "warn": "#fc8181",
    },
    "astra_paper": {
        "bg": "#f6f3ec", "panel": "#fffdf8", "panel2": "#ede8dd", "toolbar": "#f1ede4",
        "shell": "#f6f3ec",
        "border": "#ddd5c7", "border2": "#e6dfd3", "text": "#2c2825", "muted": "#756c62",
        "ai": "#fffdf8", "input": "#ffffff", "user": "#7c3aed", "white": "#1a1816",
        "warn": "#dc2626",
    },
}


# Per-theme default values used when the user has not picked anything yet.
THEME_DEFAULTS = {
    "opencode":       {"accent": "green", "neon_strength": 0, "corner_radius": 6, "font_size": 14, "density": "comfortable"},
    "tactical_hud": {"accent": "cyan", "neon_strength": 70, "corner_radius": 8, "font_size": 13, "density": "comfortable"},
    "standard_dark":    {"accent": "blue", "neon_strength": 15, "corner_radius": 10, "font_size": 14, "density": "comfortable"},
    "standard_light":   {"accent": "blue", "neon_strength": 12, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "minimax_chat":     {"accent": "violet", "neon_strength": 18, "corner_radius": 10, "font_size": 14, "density": "comfortable"},
    "chatgpt_style":    {"accent": "green", "neon_strength": 10, "corner_radius": 14, "font_size": 14, "density": "comfortable"},
    "ember_hud":    {"accent": "amber", "neon_strength": 78, "corner_radius": 14, "font_size": 14, "density": "comfortable"},
    "neon_glass":   {"accent": "cyan",  "neon_strength": 85, "corner_radius": 16, "font_size": 14, "density": "comfortable"},
    "kimi_dark":    {"accent": "violet","neon_strength": 50, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "chatgpt_graphite": {"accent": "green", "neon_strength": 35, "corner_radius": 14, "font_size": 14, "density": "comfortable"},
    "amoled":       {"accent": "cyan",  "neon_strength": 40, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "light":        {"accent": "cyan",  "neon_strength": 25, "corner_radius": 10, "font_size": 14, "density": "comfortable"},
    "aurora_studio": {"accent": "aurora", "neon_strength": 22, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    # Фирменная тема: максимум неона и «стекло» — это и есть God Mode.
    "renikai":      {"accent": "neon", "neon_strength": 88, "corner_radius": 10, "font_size": 14, "density": "comfortable"},
    "liquid_glass": {"accent": "crimson", "neon_strength": 65, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "mica_blur":    {"accent": "neon", "neon_strength": 75, "corner_radius": 14, "font_size": 14, "density": "comfortable"},
    "default_dark": {"accent": "blue", "neon_strength": 15, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "catppuccin":   {"accent": "violet", "neon_strength": 18, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "dracula":      {"accent": "violet", "neon_strength": 24, "corner_radius": 11, "font_size": 14, "density": "comfortable"},
    "everforest":   {"accent": "green", "neon_strength": 12, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "gruvbox_material": {"accent": "amber", "neon_strength": 14, "corner_radius": 11, "font_size": 14, "density": "comfortable"},
    "monokai":      {"accent": "amber", "neon_strength": 16, "corner_radius": 10, "font_size": 14, "density": "comfortable"},
    "nord":         {"accent": "cyan", "neon_strength": 16, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "one_dark_pro": {"accent": "blue", "neon_strength": 18, "corner_radius": 11, "font_size": 14, "density": "comfortable"},
    "tokyo_night":  {"accent": "blue", "neon_strength": 22, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "solarized_dark": {"accent": "aurora", "neon_strength": 14, "corner_radius": 11, "font_size": 14, "density": "comfortable"},
    "vesper":       {"accent": "amber", "neon_strength": 10, "corner_radius": 12, "font_size": 14, "density": "comfortable"},
    "astra_graphite": {"accent": "violet", "neon_strength": 18, "corner_radius": 14, "font_size": 14, "density": "comfortable"},
    "astra_charcoal": {"accent": "cyan",   "neon_strength": 15, "corner_radius": 14, "font_size": 14, "density": "comfortable"},
    "astra_mist":     {"accent": "amber",  "neon_strength": 12, "corner_radius": 14, "font_size": 14, "density": "comfortable"},
    "astra_paper":    {"accent": "violet", "neon_strength": 8,  "corner_radius": 14, "font_size": 14, "density": "comfortable"},
}


# UI mode governs which chrome is visible. ``tactical`` is the gaming HUD
# with corner brackets, particles, letterbox glow, etc. ``standard`` keeps
# the same widgets but kills the gaming-only effects, so the app looks
# closer to a familiar chat client.
UI_MODES = ("tactical", "standard")


def ui_mode_is_tactical(config) -> bool:
    """Return True when the user wants the full gaming HUD experience."""
    try:
        if config is not None:
            theme = str(config.get("theme", "") or "").lower()
            if theme in ("liquid_glass", "enigma", "mica_blur"):
                return False
        mode = str(config.get("ui_mode", "standard") or "standard").lower()
    except Exception:
        mode = "standard"
    return mode != "standard"


def _rgba(color: str, opacity: float) -> str:
    color = color.lstrip("#")
    r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
    # Клампируем opacity на входе (0–100), затем конвертируем в Qt-диапазон 0–255
    opacity = max(0.0, min(100.0, float(opacity)))
    return f"rgba({r},{g},{b},{round(opacity * 2.55)})"


def _clamp(value, lo, hi, default):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _merged(config, key, default):
    """Get a config value or fall back to the active theme's default.

    The active theme's defaults only kick in when the key has *never* been
    explicitly set. To stay safe with config objects that do not support
    ``in``, we check by sentinel: a key that maps to a private sentinel
    means "not present".
    """
    sentinel = object()
    value = config.get(key, sentinel)
    if value is not sentinel:
        return value
    theme = config.get("theme", "opencode")
    theme_default = THEME_DEFAULTS.get(theme, {}).get(key)
    if theme_default is not None:
        return theme_default
    return default


# QSS rebuild is expensive (~10-30 ms of string templating) and dialogs call
# build_theme() on every open. Cache the result keyed by every style-affecting
# config value so repeated calls are free. Держим несколько последних наборов:
# окно и диалоги могут чередовать конфигурации, и один слот тогда постоянно
# перезаписывался бы.
_THEME_CACHE: dict = {}
_THEME_CACHE_LIMIT = 8

_THEME_KEYS = (
    "theme", "accent", "accent_custom", "font_size", "density", "corner_radius",
    "window_opacity", "glass_opacity", "neon_strength", "ui_mode",
    "message_width",
    "background_enabled", "background_fit", "background_opacity",
    "background_dim", "background_tint", "background_tint_strength",
    "background_blur", "background_fallback",
    "effects_enabled", "visual_performance", "particles_enabled",
    "particle_count", "grid_strength", "scanline_strength",
    "edge_glow_strength", "effect_speed",
    "trail_enabled", "trail_length", "trail_lifetime", "trail_strength",
)


def _theme_signature(config):
    try:
        # Имя профиля — часть подписи: копия программы смотрит другим стилем, и
        # кэш не должен отдавать ей оформление оригинала.
        return (app_profile.name(),
                tuple((key, config.get(key)) for key in _THEME_KEYS))
    except Exception:
        return None


def build_theme(config) -> str:
    sig = _theme_signature(config)
    if sig is not None:
        cached = _THEME_CACHE.get(sig)
        if cached is not None:
            return cached
    css = _build_theme_impl(config)
    if sig is not None:
        if len(_THEME_CACHE) >= _THEME_CACHE_LIMIT:
            _THEME_CACHE.pop(next(iter(_THEME_CACHE)))
        _THEME_CACHE[sig] = css
    return css


#: Что сейчас стоит в приложении. ``QApplication.setStyleSheet`` перелицовывает
#: **все** виджеты процесса, а не только своё окно: пока форма одна, это дёшево,
#: но каждое новое окно и каждый диалог звали его заново с той же строкой, и
#: цена росла квадратично. В прогоне это выглядело как зависание на создании
#: тысячного окна: тот же стиль, та же строка, минуты работы.
_APPLIED_CSS = {"value": None}


def apply_to_application(config) -> bool:
    """Поставить тему приложению. ``True`` — если стиль действительно сменился."""
    if config is None:
        # Без настроек нечего надевать: тема — функция от них.
        return False
    try:
        from PySide6.QtWidgets import QApplication
    except Exception:                                          # pragma: no cover
        return False
    app = QApplication.instance()
    if app is None:
        return False
    css = build_theme(config)
    # Сверяемся и с приложением: стиль мог сбросить кто-то другой.
    if _APPLIED_CSS["value"] == css and app.styleSheet() == css:
        return False
    app.setStyleSheet(css)
    _APPLIED_CSS["value"] = css
    return True


def reset_applied_theme():
    """Забыть, что надето (смена профиля, чистый старт в тестах)."""
    _APPLIED_CSS["value"] = None


def _build_theme_impl(config) -> str:
    theme = config.get("theme", "opencode")
    if theme not in PALETTES:
        theme = "opencode"
    p = PALETTES[theme]

    accent, accent_hover, accent_dim, accent_text = accent_quad(config)
    # Текст на сплошной заливке акцентом — отдельная краска: accent_text
    # рассчитан на тёмную подложку accent_dim и на ярком неоне не читается.
    accent_ink = ink_on(accent)

    size     = _clamp(_merged(config, "font_size", 13), 11, 19, 13)
    radius   = _clamp(_merged(config, "corner_radius", 8), 0, 30, 8)
    glass    = _clamp(config.get("glass_opacity", 92), 45, 100, 92)
    neon     = _clamp(config.get("neon_strength", 70), 0, 100, 70)

    # Объединённый стиль: спокойные углы и приглушённый неон. Значения берутся
    # только пока человек не тронул ползунки сам — иначе пресет спорил бы с
    # настройками, которые он выставил руками.
    # По умолчанию: в чистой копии — объединённый стиль, в оригинале — прежний.
    # Так просьба «сделай в новой программе» не меняет вид той, которой уже
    # пользуются.
    style = str(config.get("visual_style")
                or ("merged" if app_profile.is_custom() else "classic"))
    if style == "merged":
        if radius == 8:
            radius = 14
        if neon == 70:
            neon = 55
        if glass == 92:
            glass = 88
    density  = config.get("density", "comfortable")
    compact  = density == "compact"

    # When a background image is enabled, the panel itself becomes more transparent
    # so the user actually sees the art they picked.
    bg_enabled = bool(config.get("background_enabled", True))
    shell_alpha   = max(8, glass - 30) if bg_enabled else 99
    panel_alpha   = glass
    panel2_alpha  = min(100, glass + 4)
    toolbar_alpha = min(100, glass + 2)
    ai_alpha      = glass
    input_alpha   = min(100, glass + 3)

    panel   = _rgba(p["panel"], panel_alpha)
    shell   = _rgba(p["shell"], shell_alpha)
    panel2  = _rgba(p["panel2"], panel2_alpha)
    toolbar = _rgba(p["toolbar"], toolbar_alpha)
    ai_bg   = _rgba(p["ai"], ai_alpha)
    input_bg = _rgba(p["input"], input_alpha)

    style_extra = ""
    if style == "merged":
        # Три языка в одном: подписи — моноширинные и с разрядкой (Codex),
        # поверхности — мягкие и с крупным радиусом (Apple), акцент и глубина —
        # фирменные (RenikAI), движение уже даёт 3D-слой.
        style_extra = f"""
#sectionTitle {{
    font-family: "Cascadia Mono", "Consolas", "SF Mono", monospace;
    font-size: {max(10, size - 1)}px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
}}
#pageTitle {{
    letter-spacing: -0.01em;
    font-weight: 700;
}}
QFrame#card {{
    border-radius: {max(10, radius + 4)}px;
}}
QToolTip {{
    border-radius: 8px;
    padding: 6px 10px;
}}
"""

    neon_border = _rgba(accent, max(20, neon))
    neon_strong = _rgba(accent, max(40, neon + 10))
    accent_chip = _rgba(accent, max(25, neon - 5))
    user_grad_a = _rgba(accent_hover, 95)
    user_grad_b = _rgba(accent, 95)

    # Gaming: tight, sharper paddings. Compact mode just shrinks them a touch.
    pad_btn_v = 4 if compact else 7
    pad_btn_h = 12
    pad_input_v = 5 if compact else 8

    # Gaming UI uses a monospace face for status / metrics / chips.
    # Фирменные шрифты идут первыми (см. ui/fonts.py), системные — запасными.
    # Если файлы не положены в assets/fonts, Qt возьмёт системный шрифт, и
    # вид окна останется прежним: подстановка ничего не ломает.
    from ui.fonts import stack as _font_stack
    mono_stack = _font_stack("mono")
    sans_stack = _font_stack("sans")
    head_stack = _font_stack("head")

    # In "standard" mode the gaming-only chrome (corner brackets, monospace
    # chips, neon trail effect, uppercase labels) is dialed back. The user
    # still gets the same colour palette and the same widgets, but with
    # normal typography and softer accent borders.
    standard_mode = not ui_mode_is_tactical(config)
    opencode = theme == "opencode"

    if standard_mode:
        # Soften the neon, drop the gaming title case, keep the radius
        # but lose the hairline accent.
        neon_border = _rgba(accent, max(15, neon // 3))
        neon_strong = _rgba(accent, max(28, neon // 2))
        accent_chip = _rgba(accent, max(15, neon // 4))
        user_grad_a = _rgba(accent_hover, 95)
        user_grad_b = _rgba(accent, 95)
        # Brand uses mixed case, not ALL CAPS.
        title_transform = "none"
    else:
        title_transform = "uppercase"

    # === Design-system tokens ============================================
    # Единая шкала скруглений и «дорогая» глубина: панели и карты получают
    # мягкий вертикальный градиент вместо плоской заливки.
    ctl_radius = max(7, min(10, radius))
    card_radius = max(12, radius + 5)
    bubble_radius = max(15, radius + 6)
    grad_panel = f'qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {toolbar}, stop:1 {panel})'
    grad_card = f'qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {panel}, stop:1 {panel2})'
    grad_primary = f'qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent_hover}, stop:1 {accent})'
    hover_border = _rgba(accent, 130)

    is_light = relative_luminance(p["bg"]) > 0.45
    if is_light:
        menu_bg = "#ffffff"
        menu_border = p["border"]
        menu_text = p["text"]
        menu_hover_bg = _rgba(accent, 22)
        menu_hover_text = p["text"]
        menu_sel_bg = _rgba(accent, 35)
        menu_sel_text = p["text"]
        menu_indicator_bg = "#ffffff"
        menu_indicator_border = p["border"]
        menubar_bg = _rgba(p["toolbar"], 96)
        menubar_border = p["border2"]
        menubar_sel_bg = _rgba(accent, 25)
        menubar_sel_border = _rgba(accent, 55)
        menubar_sel_text = p["text"]
        combo_view_bg = "#ffffff"
        combo_item_hover_bg = _rgba(accent, 20)
        combo_item_hover_text = p["text"]
    else:
        menu_bg = "#0c0f17"
        menu_border = "rgba(255, 255, 255, 0.11)" if standard_mode else _rgba(accent, 55)
        menu_text = p["text"]
        menu_hover_bg = "rgba(255, 255, 255, 0.07)" if standard_mode else _rgba(accent, 18)
        menu_hover_text = "#ffffff"
        menu_sel_bg = _rgba(accent, 26)
        menu_sel_text = "#ffffff"
        menu_indicator_bg = "#0d1018"
        menu_indicator_border = "rgba(255, 255, 255, 0.18)" if standard_mode else _rgba(accent, 55)
        menubar_bg = "rgba(10, 12, 18, 220)"
        menubar_border = "rgba(255, 255, 255, 0.07)" if standard_mode else _rgba(accent, 25)
        menubar_sel_bg = _rgba(accent, 20)
        menubar_sel_border = _rgba(accent, 40)
        menubar_sel_text = "#ffffff"
        combo_view_bg = "#0c0f17"
        combo_item_hover_bg = "rgba(255, 255, 255, 0.07)" if standard_mode else _rgba(accent, 18)
        combo_item_hover_text = "#ffffff"

    from ui.icons import resource_path as _res_path
    svg_check = str(_res_path("assets/icons/check.svg")).replace("\\", "/")
    svg_chev_dn = str(_res_path("assets/icons/chevron-down.svg")).replace("\\", "/")
    svg_chev_up = str(_res_path("assets/icons/chevron-up.svg")).replace("\\", "/")
    dark_icons_css = "" if is_light else f'''
QComboBox::down-arrow {{ image: url("{svg_chev_dn}"); width: 13px; height: 13px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{svg_chev_up}"); width: 11px; height: 11px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{svg_chev_dn}"); width: 11px; height: 11px; }}
'''
    check_img_css = f'image: url("{svg_check}");' if svg_check else ""

    return f'''
* {{
    font-family: {sans_stack};
    font-size: {size}px;
    color: {p["text"]};
    outline: 0;
}}
QWidget {{
    background: transparent;
}}
QMainWindow {{
    background: transparent;
}}
QDialog {{
    background: {panel};
    border: 1px solid {p["border2"]};
}}

/* === Shell / chrome =================================================== */
#appShell {{
    background: {shell};
    border: 1px solid {p["border2"] if opencode else neon_border};
    border-radius: {radius}px;
}}
#topbar {{
    background: {toolbar};
    border-bottom: 1px solid {p["border2"] if opencode else neon_strong};
    border-top-left-radius: {radius}px;
    border-top-right-radius: {radius}px;
}}
#brand {{
    font-family: {"'Segoe UI Variable Display', 'Segoe UI', sans-serif" if opencode else head_stack};
    font-size: {size + 2}px;
    font-weight: 700;
    color: {p["text"]};
    letter-spacing: {0 if opencode else 1.6}px;
    text-transform: {title_transform};
}}
#brandSub {{
    font-family: {mono_stack};
    font-size: {max(10, size - 3)}px;
    color: {p["muted"]};
    background: {"rgba(255,255,255,0.04)" if not is_light else panel2};
    border: 1px solid {p["border2"] if is_light else "rgba(255,255,255,0.08)"};
    border-radius: 5px;
    padding: 2px 7px;
    font-weight: 600;
}}
#hudBreadcrumb, QLabel#hudBreadcrumb {{
    background: transparent;
    border: 0;
    color: {p["muted"]};
    font-size: {max(11, size - 2)}px;
    font-weight: 600;
    padding: 3px 8px;
}}
#topCmdPill, QPushButton#topCmdPill {{
    background: {input_bg if is_light else "rgba(12, 15, 24, 215)"};
    border: 1px solid {p["border2"] if is_light else "rgba(255, 255, 255, 0.09)"};
    border-radius: 8px;
    color: {p["muted"]};
    font-size: {max(11, size - 2)}px;
    font-weight: 500;
    padding: 3px 14px;
    min-height: 20px;
}}
#topCmdPill:hover, QPushButton#topCmdPill:hover {{
    background: {panel2};
    border: 1px solid {_rgba(accent, 140)};
    color: {p["text"]};
}}
#sidebar {{
    background: {grad_panel};
    border-right: 1px solid {p["border2"]};
}}
#sidebar QPushButton#sidebarNav, QPushButton#sidebarNav {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    color: {p["muted"] if not is_light else p["text"]};
    font-size: {max(12, size - 1)}px;
    font-weight: 500;
    text-align: left;
    padding: 6px 10px;
    min-height: 20px;
}}
#sidebar QPushButton#sidebarNav:hover, QPushButton#sidebarNav:hover {{
    background: {"rgba(255, 255, 255, 0.06)" if not is_light else panel2};
    border: 1px solid {"rgba(255, 255, 255, 0.08)" if not is_light else p["border2"]};
    color: {p["white"] if not is_light else p["text"]};
}}
#sidebar QPushButton#sidebarToggle, QPushButton#sidebarToggle {{
    background: transparent;
    border: 0;
    border-top: 1px solid {p["border2"] if is_light else "rgba(255, 255, 255, 0.06)"};
    border-radius: 6px;
    color: {p["muted"]};
    font-size: {max(10, size - 3)}px;
    font-weight: 600;
    text-align: left;
    padding: 6px 8px;
    min-height: 18px;
}}
#sidebar QPushButton#sidebarToggle:hover, QPushButton#sidebarToggle:hover {{
    background: {"rgba(255, 255, 255, 0.05)" if not is_light else panel2};
    color: {p["text"]};
}}
#sidebarSection {{
    font-family: {mono_stack};
    font-size: 10px;
    font-weight: 800;
    color: {p["muted"]};
    letter-spacing: 1.4px;
    padding: 8px 4px 2px 4px;
    background: transparent;
}}
#toolbar {{
    background: {toolbar};
    border-bottom: 1px solid {p["border2"]};
}}
#workspaceTabBar {{
    background: {_rgba(p["bg"], 98)};
    border-bottom: 1px solid {p["border2"]};
    min-height: 38px;
}}
QTabBar#workspaceTabs {{
    background: transparent;
    border: 0;
}}
QTabBar#workspaceTabs::tab {{
    background: transparent;
    color: {p["muted"]};
    border: 0;
    border-right: 1px solid {p["border2"]};
    border-top-left-radius: {ctl_radius}px;
    border-top-right-radius: {ctl_radius}px;
    padding: 9px 10px 8px 14px;
    min-width: 112px;
    max-width: 220px;
    min-height: 20px;
    margin: 0;
    font-size: {max(11, size - 1)}px;
    font-weight: 600;
}}
QTabBar#workspaceTabs::tab:hover {{
    background: {panel2};
    color: {p["text"]};
}}
QTabBar#workspaceTabs::tab:selected {{
    background: {panel};
    color: {p["text"]};
    border-bottom: 2px solid {accent};
}}
QPushButton#tabCloseButton, QPushButton#newTabButton {{
    background: transparent;
    border: 0;
    border-radius: 4px;
    padding: 0;
    min-height: 0;
}}
QPushButton#tabCloseButton:hover, QPushButton#newTabButton:hover {{
    background: {p["border"]};
    border: 0;
}}
/* Generic tab widgets (plugin panels and dialogs). The workspace tab bar
   above keeps its ID-scoped rules; these cover every QTabWidget that has
   no object name — without them the native pane renders WHITE on Windows. */
QTabWidget::pane {{
    background: {panel};
    border: 1px solid {p["border2"]};
    border-radius: {ctl_radius}px;
    top: -1px;
}}
QTabWidget > QWidget {{ background: transparent; }}
QTabBar {{
    background: transparent;
    border: 0;
}}
QTabBar::tab {{
    background: transparent;
    color: {p["muted"]};
    border: 0;
    border-bottom: 2px solid transparent;
    border-top-left-radius: {ctl_radius}px;
    border-top-right-radius: {ctl_radius}px;
    padding: 8px 14px 7px 14px;
    min-height: 18px;
    margin-right: 2px;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    background: {panel2};
    color: {p["text"]};
}}
QTabBar::tab:selected {{
    background: {panel};
    color: {p["text"]};
    border-bottom: 2px solid {accent};
}}
QTabBar::tab:disabled {{
    color: {p["muted"]};
}}
#agentbar, #consolebar {{
    background: {_rgba(p["bg"], 94)};
    border-bottom: 1px solid {p["border2"]};
}}
#agentbar QPushButton, #consolebar QPushButton {{
    padding: 4px 10px;
    min-height: 18px;
}}
#agentbar QPushButton:checked, #consolebar QPushButton:checked {{
    background: {accent_dim};
    border-color: {accent};
    color: {accent_text};
}}
QPushButton#archiveBar {{
    background: {panel};
    color: {p["muted"]};
    border: 1px solid {p["border2"]};
    border-radius: {max(4, radius)}px;
    padding: 5px 14px;
    margin-top: 4px;
    font-size: {size - 1}px;
}}
QPushButton#archiveBar:hover {{
    color: {accent};
    border-color: {accent};
}}
#pageTitle {{
    font-size: {size + 4}px;
    font-weight: 700;
}}
#dialogHeader {{
    background: {toolbar};
    border-bottom: 1px solid {p["border2"]};
}}
#settingsCard {{
    background: {grad_card if is_light else "qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(28,33,48,220),stop:1 rgba(17,21,31,230))"};
    border: 1px solid {p["border2"] if is_light else "rgba(255,255,255,0.08)"};
    border-top: 1px solid {p["border"] if is_light else "rgba(255,255,255,0.16)"};
    border-radius: {card_radius + 2}px;
}}
#settingsCard:hover {{
    border-color: {p["border"] if is_light else "rgba(255,255,255,0.14)"};
}}
/* Capability Hub: карточки возможностей, бейджи и чипы инструментов. */
#capCard {{
    background: {grad_card};
    border: 1px solid {p["border2"]};
    border-radius: {card_radius}px;
}}
#capCard:hover {{ border-color: {hover_border}; }}
#capBadge {{
    background: {accent_dim};
    color: {accent};
    border-radius: {max(10, card_radius - 4)}px;
    font-size: {size + 7}px;
    font-weight: 700;
}}
#capSectionTitle {{ font-size: {size + 2}px; font-weight: 700; }}
#capSummary {{
    color: {p["muted"]};
    font-family: {mono_stack};
    font-size: {max(10, size - 2)}px;
}}
#capChip {{
    border: 1px solid {p["border2"]};
    border-radius: {max(6, ctl_radius - 2)}px;
    padding: 2px 8px;
    color: {p["muted"]};
    font-family: {mono_stack};
    font-size: {max(10, size - 3)}px;
}}
#capChip:hover {{ color: {accent}; border-color: {hover_border}; }}
#capOk {{ color: {accent}; font-weight: 600; }}
#capWarn {{ color: {p["warn"]}; font-weight: 600; }}
#capMuted {{ color: {p["muted"]}; }}
#capHero {{
    background: {grad_card};
    border: 1px solid {_rgba(accent, 78)};
    color: {p["text"]};
    border-radius: {card_radius}px;
    padding: 14px 18px;
    font-size: {size + 1}px;
    font-weight: 600;
}}
QTextBrowser#pluginDetails, QTextBrowser#sandboxLog {{
    background: {grad_card};
    color: {p["text"]};
    border: 1px solid {p["border2"]};
    border-radius: {ctl_radius}px;
    padding: 10px;
    selection-background-color: {accent_dim};
}}
#videoEditorPanel {{
    background: {panel};
    border: 1px solid {p["border2"]};
    border-radius: {max(4, radius)}px;
}}
#videoPreview {{
    background: #050505;
    border: 1px solid {p["border"]};
    border-radius: {max(4, radius)}px;
}}
#videoPreviewStage {{
    background: #050505;
    border: 1px solid {p["border"]};
    border-radius: {max(4, radius)}px;
}}
#videoPreviewPlaceholder {{
    color: {p["muted"]};
    background: qradialgradient(cx:0.5,cy:0.46,radius:0.7,stop:0 {p["panel2"]},stop:1 #050505);
    font-size: {size + 1}px;
    font-weight: 600;
}}
#videoTimeLabel {{
    color: {p["muted"]};
    font-family: {mono_stack};
    font-size: {max(10, size - 2)}px;
    min-width: 86px;
}}
#videoMediaStatus {{
    padding: 3px 2px;
    font-size: {max(10, size - 2)}px;
}}
#videoProvider, #videoModel, #videoRoute, #videoEndpoint {{ min-height: 20px; padding: 5px 9px; }}
#videoCheckButton, #videoGatewayStart, #videoGatewayStop {{ min-height: 20px; padding: 5px 9px; }}
#videoCheckButton, #videoGatewayStart, #videoGatewayStop {{ min-height: 0; padding: 0; font-size: 14px; font-weight: 800; }}
#projectActiveStatus {{
    color: {accent_text};
    background: {accent_dim};
    border: 1px solid {accent};
    border-radius: 4px;
    padding: 4px 8px;
    font-family: {mono_stack};
    font-size: {max(10, size - 2)}px;
}}
#projectTerminalOutput {{
    background: #070b12;
    border: 1px solid {p["border"]};
    border-radius: {max(4, radius)}px;
    padding: 10px;
    color: {p["text"]};
}}
#videoRuntimeStatus {{
    color: #e5ad55;
    background: {panel2};
    border: 1px solid {p["border"]};
    border-radius: 4px;
    padding: 4px 8px;
    font-size: {max(10, size - 2)}px;
}}
#videoRuntimeStatus[ready="true"] {{ color: {accent_text}; border-color: {accent}; }}
#muted, QLabel[muted="true"] {{ color: {p["muted"]}; }}

/* === Голосовой режим: карточка оверлея и компактные чипы ======= */
#voiceCard {{
    background: {grad_card};
    border: 1px solid {accent_dim};
    border-radius: {max(10, card_radius)}px;
}}
#voiceState {{
    font-size: {size + 2}px;
    font-weight: 600;
    color: {p["text"]};
}}
#voiceParams {{ background: transparent; }}
QPushButton#voiceChip {{
    background: {panel2};
    border: 1px solid {p["border2"]};
    border-radius: {max(6, ctl_radius)}px;
    padding: 0;
}}
QPushButton#voiceChip:hover {{ border-color: {accent}; }}
QPushButton#voiceChip:checked {{
    background: {accent_dim};
    border-color: {accent};
}}
QProgressBar#voiceLevel {{
    background: {panel2};
    border: none;
    border-radius: 3px;
}}
QProgressBar#voiceLevel::chunk {{
    background: {accent};
    border-radius: 3px;
}}

/* === Composer / inputs ================================================ */
#composer {{
    background: {grad_card};
    border: 1px solid {p["border2"]};
    border-radius: {card_radius}px;
}}
#composer:focus-within {{ border: 1px solid {accent}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background: {input_bg};
    border: 1px solid {p["border2"]};
    border-radius: {ctl_radius}px;
    padding: {pad_input_v}px 10px;
    selection-background-color: {accent};
    color: {p["text"]};
}}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QDoubleSpinBox:hover, QSpinBox:hover {{
    border-color: {hover_border};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{
    border: 1px solid {accent};
    background: {panel2};
}}
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled {{
    background: {panel2};
    color: {p["muted"]};
    border-color: {p["border2"]};
}}
QTextEdit#promptInput {{
    background: transparent;
    border: 0;
    padding: 7px 10px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
    width: 26px;
    border: 0;
    background: transparent;
}}
QSpinBox, QDoubleSpinBox {{ padding-right: 26px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border: 0;
    border-left: 1px solid {p["border2"]};
    border-top-right-radius: {ctl_radius}px;
    background: rgba(255, 255, 255, 0.03);
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 22px;
    border: 0;
    border-left: 1px solid {p["border2"]};
    border-bottom-right-radius: {ctl_radius}px;
    background: rgba(255, 255, 255, 0.03);
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background: {_rgba(accent, 38)};
}}
{dark_icons_css}
QComboBox QAbstractItemView {{
    background: {combo_view_bg};
    border: 1px solid {"rgba(255, 255, 255, 0.11)" if not is_light else p["border"]};
    border-radius: 12px;
    selection-background-color: {combo_item_hover_bg};
    selection-color: {p["text"]};
    outline: 0;
    padding: 5px;
}}
QComboBox QAbstractItemView::item {{
    background: transparent;
    color: {p["text"]};
    border-radius: 7px;
    padding: 5px 12px;
    margin: 1px 2px;
    min-height: 22px;
}}
QComboBox QAbstractItemView::item:hover {{
    background: {combo_item_hover_bg};
    color: {combo_item_hover_text};
}}
QComboBox QAbstractItemView::item:selected {{
    background: {"rgba(255, 255, 255, 0.09)" if not is_light else accent_dim};
    color: {p["text"] if not is_light else accent_text};
    font-weight: 600;
}}

/* === Context menus =================================================== */
QMenu {{
    background: {menu_bg};
    border: 1px solid {menu_border};
    border-radius: 12px;
    padding: 5px;
}}
QMenu::item {{
    background: transparent;
    color: {menu_text};
    border-radius: 7px;
    padding: 5px 22px 5px 12px;
    margin: 1px 2px;
    min-height: 22px;
    font-size: 12px;
}}
QMenu::item:hover {{
    background: {menu_hover_bg};
    color: {menu_hover_text};
}}
QMenu::item:selected {{
    background: {"rgba(255, 255, 255, 0.09)" if not is_light else menu_sel_bg};
    color: {menu_sel_text};
    font-weight: 600;
}}
QMenu::item:disabled {{ color: {p["muted"]}; }}
QMenu::separator {{
    height: 1px;
    background: {p["border2"] if is_light else "rgba(255, 255, 255, 0.08)"};
    margin: 5px 8px;
}}
QMenu::right-arrow {{
    width: 12px;
    height: 12px;
}}
QMenu::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid {menu_indicator_border};
    border-radius: 3px;
    background: {menu_indicator_bg};
}}
QMenu::indicator:checked {{
    background: {accent};
    border-color: {accent};
}}

/* === Menu Bar ======================================================== */
QMenuBar {{
    background: {menubar_bg};
    border-bottom: 1px solid {menubar_border};
    color: {p["text"]};
    padding: 2px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 11px;
    border-radius: 4px;
    color: {p["text"]};
}}
QMenuBar::item:selected {{
    background: {menubar_sel_bg};
    border: 1px solid {menubar_sel_border};
    color: {menubar_sel_text};
}}

/* === Buttons ========================================================== */
QPushButton {{
    background: {grad_card};
    border: 1px solid {p["border"]};
    border-radius: {ctl_radius}px;
    padding: {pad_btn_v}px {pad_btn_h}px;
    min-height: 20px;
    color: {p["text"]};
    font-weight: 600;
}}
QPushButton:hover {{
    background: {panel2};
    border-color: {hover_border};
    color: {p["white"]};
}}
QPushButton:pressed {{
    background: {accent_dim};
    border-color: {accent};
}}
QPushButton:disabled {{ color: {p["muted"]}; border-color: {p["border2"]}; }}

QPushButton#primary {{
    background: {grad_primary};
    border: 1px solid {accent};
    border-radius: {ctl_radius}px;
    color: {accent_ink};
    font-weight: 700;
    letter-spacing: 0;
    min-height: 26px;
}}
QPushButton#primary:hover {{
    background: {accent_hover};
    border-color: {accent_hover};
    color: {accent_ink};
}}
QPushButton#primary:pressed {{ background: {accent_dim}; }}
QPushButton#danger {{ color: #ff9a9a; border-color: rgba(230,70,70,150); }}
QPushButton#danger:hover {{ color: white; background: #b93646; border-color: #ff7380; }}

QPushButton#sendButton {{
    background: {accent};
    border: 1px solid {accent};
    border-radius: {max(5, radius - 2)}px;
    color: {accent_ink};
    font-size: {size + 2}px;
    font-weight: 800;
    padding: 0;
}}
QPushButton#sendButton:disabled {{
    background: {p["panel2"]};
    color: {p["muted"]};
    border-color: {p["border2"]};
}}

QPushButton#windowButton, QPushButton#closeButton {{
    background: transparent;
    border: 0;
    border-radius: 4px;
    padding: 0;
}}
QPushButton#windowButton:hover {{ background: {panel2}; color: {accent}; }}
QPushButton#closeButton:hover {{ background: #d94b4b; color: white; }}

/* === Splitters ======================================================= */
QSplitter::handle {{
    background: transparent;
    border: none;
}}
QSplitter::handle:horizontal {{
    width: 4px;
}}
QSplitter::handle:vertical {{
    height: 4px;
}}
QSplitter::handle:hover {{
    background: {accent};
}}

/* === Cockpit Chips & Pill Buttons ============================= */
QPushButton#chip, .chip, QPushButton#modeButton {{
    background: {panel2 if is_light else "rgba(255, 255, 255, 0.045)"};
    border: 1px solid {p["border"] if is_light else "rgba(255, 255, 255, 0.10)"};
    border-radius: 12px;
    color: {p["text"] if is_light else "#cbd5e1"};
    padding: 5px 12px;
    min-height: 24px;
    font-size: {max(10.5, size - 1.5)}px;
    font-weight: 600;
}}
QPushButton#chip:hover, .chip:hover, QPushButton#modeButton:hover {{
    background: {panel2 if is_light else "rgba(255, 255, 255, 0.09)"};
    border-color: {accent if is_light else "rgba(255, 255, 255, 0.20)"};
    color: {p["white"] if not is_light else p["text"]};
}}
QPushButton#chip:pressed, .chip:pressed, QPushButton#modeButton:pressed {{
    background: {_rgba(accent, 34)};
    border-color: {accent};
}}

/* === Lists / tables =================================================== */
QListWidget {{ background: transparent; border: 0; outline: 0; }}
QListWidget::item {{
    padding: 6px 10px;
    border-radius: 6px;
    margin: 1px 4px;
    color: {p["muted"]};
    border: 1px solid transparent;
}}
QListWidget::item:hover {{
    background: {panel2};
    color: {p["text"]};
}}
QListWidget::item:selected {{
    background: {_rgba(accent, 18)};
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-left: 2.5px solid {accent};
    color: {p["text"]};
}}
#sidebar QListWidget {{
    background: transparent;
    border: 0;
    outline: 0;
}}
#sidebar QListWidget::item {{
    padding: 0px;
    margin: 1px 2px;
    border-radius: 7px;
    border: 1px solid transparent;
    background: transparent;
    color: {p["muted"]};
}}
#sidebar QListWidget::item:hover {{
    background: {_rgba(accent, 14)};
    border: 1px solid {_rgba(accent, 45)};
    color: {p["white"]};
}}
#sidebar QListWidget::item:selected {{
    background: {_rgba(accent, 20)};
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-left: 3px solid {accent};
    color: {p["text"]};
}}
#settingsSidebar {{
    background: {toolbar if is_light else "#0c0f17"};
    border-right: 1px solid {p["border2"]};
}}
QLineEdit#settingsSearch {{
    background: {_rgba(p["bg"], 180)};
    border: 1px solid {p["border2"]};
    border-radius: 7px;
    padding: 6px 10px;
    font-size: {max(11, size - 1)}px;
    color: {p["text"]};
}}
QLineEdit#settingsSearch:focus {{
    border-color: {accent};
    background: {p["bg"]};
}}
QListWidget#providerList {{
    background: transparent;
    border: 0;
    border-radius: 0;
    padding: 3px 2px;
    outline: none;
}}
QListWidget#providerList::item {{
    padding: 6px 10px;
    border-radius: 7px;
    margin: 1px 2px;
    border: 1px solid transparent;
    color: {p["muted"] if not is_light else p["text"]};
}}
QListWidget#providerList::item:hover {{
    background: {"rgba(255, 255, 255, 0.05)" if not is_light else panel2};
    border: 1px solid transparent;
    color: {p["text"]};
}}
QListWidget#providerList::item:selected {{
    background: {_rgba(accent, 22)};
    border: 1px solid {_rgba(accent, 45)};
    border-left: 2.5px solid {accent};
    color: {p["white"] if not is_light else accent_text};
    font-weight: 600;
}}
QScrollArea {{ border: 0; background: transparent; }}
/* Внутри области прокрутки лежит виджет-держатель: он тоже должен быть
   прозрачным, иначе в тёмной теме он рисуется светлым по умолчанию. */
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px 0px;
}}
QScrollBar::handle:vertical {{
    background: {_rgba(p["muted"], 95)};
    min-height: 28px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical:hover {{ background: {accent}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0;
    background: transparent;
    border: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    margin: 0px 2px;
}}
QScrollBar::handle:horizontal {{
    background: {_rgba(p["muted"], 95)};
    min-width: 28px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal:hover {{ background: {accent}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0;
    background: transparent;
    border: 0;
}}

/* === Bubbles ========================================================== */
#userBubble {{
    background: {p["user"] if opencode else ("rgba(25, 30, 42, 0.90)" if not is_light else p["user"])};
    border: 1px solid {p["border"] if (opencode or is_light) else "rgba(255, 255, 255, 0.055)"};
    border-radius: {max(14, bubble_radius)}px {max(14, bubble_radius)}px 6px {max(14, bubble_radius)}px;
}}
#userBubble QLabel {{ color: {p["text"] if (opencode or is_light) else "#dde5f0"}; font-weight: 400; }}
#userBubble #bubbleHeader {{ color: {p["muted"] if (opencode or is_light) else "#6f829c"}; font-size: 9.5px; font-weight: 600; letter-spacing: 0.4px; }}

#aiBubble {{
    background: {ai_bg if is_light else "rgba(13, 17, 26, 0.88)"};
    border: 1px solid {p["border"] if is_light else "rgba(255, 255, 255, 0.09)"};
    border-radius: {max(14, bubble_radius)}px;
}}
#aiBubble QLabel {{ color: {p["text"] if is_light else "#dde5f0"}; }}
#aiBubble #bubbleHeader {{ color: {p["muted"] if is_light else "#6c7f99"}; font-size: 9.5px; font-weight: 600; letter-spacing: 0.4px; }}

#errorBubble {{
    background: transparent;
    border: 0;
}}

/* === Far-left Obsidian Activity Rail ================================== */
#activityRail {{
    background: {panel2 if is_light else "#07090f"};
    border-right: 1px solid {p["border"] if is_light else "rgba(255, 255, 255, 0.06)"};
}}
#railBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-left: 2.5px solid transparent;
    border-radius: 9px;
    color: {p["muted"]};
    font-size: 13px;
    font-weight: 700;
}}
#railBtn:hover {{
    background: {p["panel2"] if is_light else "rgba(255, 255, 255, 0.065)"};
    border-color: rgba(255, 255, 255, 0.08);
    color: {p["text"]};
}}
#railBtn:checked {{
    background: {p["panel2"] if is_light else "rgba(125, 211, 252, 0.12)"};
    border: 1px solid {p["border"] if is_light else "rgba(125, 211, 252, 0.25)"};
    border-left: 2.5px solid {"#7dd3fc" if not is_light else accent};
    color: {p["text"]};
}}

QMessageBox {{ background: {panel}; }}
QToolTip {{
    background: {panel2 if is_light else "#101420"};
    color: {p["text"]};
    border: 1px solid {p["border"] if is_light else "rgba(255, 255, 255, 0.12)"};
    border-radius: 7px;
    padding: 6px 10px;
}}

/* === Thinking block (Obsidian Studio style) ============================ */
#processPanel {{
    background: transparent;
    border: 0;
    border-left: 2px solid {p["border"] if is_light else "rgba(255, 255, 255, 0.14)"};
    border-radius: 0;
    padding: 2px 0 2px 10px;
    margin: 2px 0 6px 0;
}}
#processPanel QToolButton {{
    color: {p["muted"]};
    background: transparent;
    border: 0;
    padding: 1px 4px;
    text-align: left;
    font-weight: 600;
    font-size: {max(10, size - 2)}px;
}}
#processPanel QToolButton:hover {{ color: {p["text"]}; }}
#processPanel QLabel {{
    color: {p["muted"]};
    font-size: {max(10, size - 2)}px;
}}
/* Живая мысль: то, о чём модель думает прямо сейчас. Читаемее остального
   блока и с акцентной полоской — это главное, что видно во время работы. */
#processThought {{
    color: {p["text"]};
    background: {_rgba(accent, 18)};
    border-left: 2px solid {_rgba(accent, 140)};
    border-radius: 3px;
    padding: 4px 7px;
    font-style: italic;
    font-size: {max(10, size - 2)}px;
}}
#bubbleHeader {{
    padding: 0;
    margin: 0;
    font-size: {max(10, size - 3)}px;
    font-weight: 700;
    letter-spacing: 0.3px;
}}

#metrics {{
    font-family: {mono_stack};
    color: {p["muted"] if opencode else accent_text};
    background: {"transparent" if opencode else accent_dim};
    border: {"0" if opencode else f'1px solid {neon_strong}'};
    border-radius: 4px;
    padding: 3px 8px;
    font-size: {max(10, size - 2)}px;
    font-weight: 700;
}}
#statusChip {{
    font-family: {mono_stack};
    color: {accent_text};
    background: {accent_chip};
    border: 1px solid {neon_strong};
    border-radius: 4px;
    padding: 2px 7px;
    font-size: {max(10, size - 3)}px;
    font-weight: 800;
    letter-spacing: 1px;
}}
#attachmentBar {{ background: transparent; }}
#imagePreview {{
    background: {panel2};
    border: 1px solid {neon_border};
    border-radius: {radius}px;
    padding: 4px;
}}
#pendingImagePreview {{
    background: {panel2};
    border: 1px solid {neon_border};
    border-radius: {max(5, radius - 3)}px;
    padding: 2px;
}}
#attachmentChip {{
    font-family: {mono_stack};
    background: {accent_dim};
    color: {accent_text};
    border: 1px solid {accent};
    border-radius: 4px;
    padding: 3px 7px;
    font-size: {max(10, size - 2)}px;
    font-weight: 700;
}}
#hudBadge {{
    font-family: {mono_stack};
    color: {accent_text};
    background: {accent_dim};
    border: 1px solid {neon_strong};
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 1.2px;
}}
#sectionTitle {{
    color: {accent_text};
    font-size: {size + 1}px;
    font-weight: 800;
    padding-top: 4px;
    text-transform: {title_transform};
}}

QTableWidget {{
    background: {panel};
    alternate-background-color: {panel2};
    border: 1px solid {p["border2"]};
    border-radius: {radius}px;
    gridline-color: {p["border2"]};
    selection-background-color: {accent_dim};
}}
QHeaderView::section {{
    background: {toolbar};
    color: {p["muted"]};
    border: 0;
    border-bottom: 1px solid {p["border"]};
    padding: 8px;
    font-weight: 800;
    font-family: {mono_stack};
    letter-spacing: 1px;
}}
QProgressBar {{
    background: {toolbar};
    border: 1px solid {p["border"]};
    border-radius: 5px;
    text-align: center;
    min-height: 18px;
    color: {p["text"]};
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {accent},stop:1 {accent_hover});
    border-radius: 4px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: rgba(255, 255, 255, 0.12);
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    height: 4px;
    background: {accent};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 14px;
    height: 14px;
    margin: -5px 0;
    background: #ffffff;
    border: 2px solid #ffffff;
    border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{
    background: #ffffff;
    border: 2px solid {accent};
}}
/* === Liquid Glass & Enigma card styles === */
.glassCard, #gameVisualCard, .enigmaCard, #enigmaCard {{
    background: rgba(20, 25, 36, 195);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-top: 1px solid rgba(255, 255, 255, 0.18);
    border-radius: {card_radius}px;
}}
.glassCard:hover, #gameVisualCard:hover, .enigmaCard:hover, #enigmaCard:hover {{
    border: 1px solid rgba(255, 255, 255, 0.15);
    border-top: 1px solid rgba(255, 255, 255, 0.28);
}}
QLabel#keyBadge, .keyBadge, QPushButton#keyBadge {{
    background: {accent};
    color: #ffffff;
    border: 0;
    border-radius: 5px;
    padding: 3px 8px;
    font-weight: 700;
    font-size: 11px;
    font-family: {mono_stack};
}}
QLabel#keyBadge:hover, QPushButton#keyBadge:hover {{
    background: {accent_hover};
    color: #ffffff;
}}
QLabel#valueBadge, .valueBadge {{
    background: rgba(255, 255, 255, 0.06);
    color: {p["text"]};
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 11px;
    font-family: {mono_stack};
}}
QPushButton#dangerAction, QPushButton#crimsonAction {{
    background: #ff3355;
    border: 1px solid #ff3355;
    color: #ffffff;
    border-radius: {ctl_radius}px;
    font-weight: 700;
    padding: 6px 14px;
}}
QPushButton#dangerAction:hover, QPushButton#crimsonAction:hover {{
    background: #ff5270;
    border-color: #ff5270;
    color: #ffffff;
}}
QCheckBox {{ spacing: 9px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 17px;
    height: 17px;
    border: 1px solid {p["border"]};
    border-radius: 5px;
    background: {input_bg};
}}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {accent};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {accent};
    border-color: {accent_hover};
}}
QCheckBox::indicator:checked {{
    {check_img_css}
}}
QCheckBox::indicator:checked:hover, QRadioButton::indicator:checked:hover {{
    background: {accent_hover};
}}
#visualPreview {{
    background: {_rgba(p["bg"], 45)};
    border: 1px solid {neon_border};
    border-radius: {radius + 4}px;
}}
#welcomeTitle {{
    font-size: 28px;
    font-weight: 800;
    color: {p["text"]};
}}
#welcomeSub {{
    color: {p["muted"]};
    font-size: {size + 1}px;
}}
#welcomeLogo {{
    font-size: 28px;
    color: {accent};
    background: {panel2};
    border: 1px solid {p["border"]};
    border-radius: 8px;
    padding: 4px 12px;
}}
#shortcutHint {{
    font-family: {mono_stack};
    color: {p["muted"] if opencode else accent_text};
    background: {"transparent" if opencode else accent_dim};
    border: {"0" if opencode else f'1px solid {neon_strong}'};
    border-radius: 4px;
    padding: 2px 7px;
    font-size: {max(10, size - 2)}px;
    font-weight: 700;
}}
#welcomeGrid {{ background: transparent; }}
#welcomeChip {{
    background: {grad_card if is_light else "rgba(15, 19, 30, 205)"};
    border: 1px solid {p["border2"] if is_light else "rgba(255, 255, 255, 0.08)"};
    border-top: 1px solid {p["border"] if is_light else "rgba(255, 255, 255, 0.14)"};
    border-radius: {max(9, card_radius - 2)}px;
    min-height: 74px;
    padding: 0px;
    text-align: left;
    color: {p["text"]};
    font-weight: 600;
}}
#welcomeChip:hover {{
    background: {panel2 if is_light else "rgba(22, 28, 43, 235)"};
    border-color: {hover_border};
}}
#bubbleCopy, #bubbleEdit {{
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 9px;
    padding: 2px 8px;
    color: {p["muted"]};
    font-size: {max(9, size - 4)}px;
    font-weight: 600;
}}
#bubbleCopy:hover, #bubbleEdit:hover {{
    color: {p["text"]};
    background: {panel2};
    border-color: {p["border"]};
}}
QLabel {{ background: transparent; border: none; }}
#userBubble QLabel, #aiBubble QLabel {{ background: transparent; }}
{_renikai_skin(accent, p, ctl_radius, card_radius, size, mono_stack, is_tactical=not standard_mode) if theme == "renikai" else ""}
{_enigma_liquid_glass_skin(accent, p, ctl_radius, card_radius, size, mono_stack) if theme in ("liquid_glass", "enigma") else ""}
/* Скошенные модули (ui/cyber_button.py) рисуют корпус сами. Фон из QSS
   заливал бы срезанные углы прямоугольником, поэтому гасим его. Правило
   стоит последним и перечисляет состояния: `#sidebar QPushButton:hover`
   иначе вернул бы фон при наведении. */
QPushButton#cyberModule,
QPushButton#cyberModule:hover,
QPushButton#cyberModule:pressed,
QPushButton#cyberModule:checked,
QPushButton#cyberModule:disabled,
#sidebar QPushButton#cyberModule,
#sidebar QPushButton#cyberModule:hover,
#sidebar QPushButton#cyberModule:pressed,
#sidebar QPushButton#cyberModule:checked,
#sidebar QPushButton#cyberModule:disabled,
QPushButton#sendButton,
QPushButton#sendButton:hover,
QPushButton#sendButton:pressed,
QPushButton#sendButton:disabled {{
    background: transparent;
    border: 0;
    padding: 0;
}}
{style_extra}
'''


def _renikai_skin(accent, p, ctl_radius, card_radius, size, mono_stack, is_tactical: bool = True) -> str:
    """Фирменный слой RenikAi (из skillrenikai.md).

    Добавляется ТОЛЬКО для темы renikai, поэтому остальные темы не меняются.
    Вкладки верхней панели (QTabBar#workspaceTabs) здесь намеренно НЕ
    переопределяются: их оставляем как есть, по просьбе пользователя.
    Правила: стекло rgba(5,8,15,.5), неоновая рамка rgba(0,240,255,.2),
    свечение при наведении, моноширинные метки, сдержанный красный только
    для ошибок.
    """
    glass = "rgba(7, 10, 18, 170)"
    subtle = "rgba(255, 255, 255, 0.08)"
    top_edge = "rgba(255, 255, 255, 0.14)"
    glass_edge = _rgba(accent, 34)
    glow_hover = _rgba(accent, 24)
    toolbar_radius = "8px" if not is_tactical else "6px"
    toolbar_padding = "5px 11px"
    return f'''
/* === RenikAi · Obsidian Glass Studio layer ============================= */
QDialog {{
    background: #0b0e16;
    border: 1px solid {subtle};
}}
QMenu {{
    background: rgba(12, 15, 23, 248);
    border: 1px solid rgba(255, 255, 255, 0.11);
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    border-radius: 6px;
    padding: 7px 26px 7px 12px;
    margin: 2px 3px;
}}
QMenu::item:selected {{
    background: {_rgba(accent, 26)};
    border-left: 2px solid {accent};
    color: {p["white"]};
}}
#appShell {{
    border: 1px solid rgba(255, 255, 255, 0.055);
}}
#sidebar {{
    background: rgba(8, 11, 19, 208);
    border-right: 1px solid rgba(255, 255, 255, 0.045);
}}
#sidebarSection {{
    font-family: {mono_stack};
    color: {p["muted"]};
    letter-spacing: 1.4px;
}}
#settingsCard {{
    background: rgba(13, 17, 27, 224);
    border: 1px solid {subtle};
    border-top: 1px solid {top_edge};
    border-radius: {max(12, card_radius)}px;
}}
#composer {{
    background: rgba(18, 22, 33, 246);
    border: 1px solid rgba(255, 255, 255, 0.065);
    border-top: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 18px;
}}
#composer:focus-within {{
    border: 1px solid rgba(125, 211, 252, 0.26);
}}
QPushButton {{
    background: rgba(17, 22, 34, 210);
    border: 1px solid {subtle};
    border-top: 1px solid rgba(255, 255, 255, 0.11);
    border-radius: {ctl_radius}px;
    color: {p["text"]};
}}
QPushButton:hover {{
    background: {glow_hover};
    border: 1px solid {_rgba(accent, 125)};
    color: {p["white"]};
}}
QPushButton:pressed {{
    background: {_rgba(accent, 28)};
    border: 1px solid {accent};
}}
QPushButton#primary {{
    background: {accent};
    border: 1px solid {accent};
    color: #04121a;
    font-weight: 700;
}}
QPushButton#primary:hover {{
    background: {p["white"]};
    border: 1px solid {p["white"]};
    color: #04121a;
}}
QPushButton#danger, QPushButton#danger:hover {{
    border: 1px solid #ff0055;
    color: #ff0055;
    background: {glass};
}}
QPushButton#danger:hover {{
    background: {_rgba("#ff0055", 18)};
}}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background: rgba(8, 11, 18, 215);
    border: 1px solid {subtle};
    border-radius: {ctl_radius}px;
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{
    border: 1px solid {_rgba(accent, 160)};
    background: rgba(10, 14, 23, 240);
}}
#toolbar QPushButton, #toolbar QComboBox, #toolbar QDoubleSpinBox {{
    background: rgba(12, 16, 26, 215);
    border: 1px solid {subtle};
    border-radius: {toolbar_radius};
    padding: {toolbar_padding};
}}
#toolbar QPushButton:hover, #toolbar QComboBox:hover,
#toolbar QDoubleSpinBox:hover {{
    border: 1px solid {_rgba(accent, 130)};
    background: rgba(20, 26, 40, 235);
    color: {p["white"]};
}}
#toolbar QPushButton:checked {{
    border: 1px solid {accent};
    background: {_rgba(accent, 28)};
    color: {accent};
}}
#toolbar QPushButton#primary {{
    background: {_rgba(accent, 24)};
    border: 1px solid {_rgba(accent, 130)};
    border-radius: {toolbar_radius};
    color: {accent};
}}
#toolbar QPushButton#primary:hover {{
    background: {_rgba(accent, 42)};
    color: {p["white"]};
}}
#sidebar QPushButton#primary {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(56, 189, 248, 18), stop:1 rgba(99, 102, 241, 14));
    border: 1px solid rgba(125, 211, 252, 55);
    border-radius: 10px;
    color: #dbeafe;
    font-weight: 600;
    text-align: left;
    padding: 8px 12px;
}}
#sidebar QPushButton#primary:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(56, 189, 248, 30), stop:1 rgba(99, 102, 241, 22));
    border: 1px solid rgba(125, 211, 252, 110);
    color: #f1f5f9;
}}
#tasksPage QPushButton#primary {{
    background: rgba(56, 189, 248, 18);
    border: 1px solid rgba(125, 211, 252, 55);
    color: #dbeafe;
    font-weight: 600;
}}
#tasksPage QPushButton#primary:hover {{
    background: rgba(56, 189, 248, 30);
    border: 1px solid rgba(125, 211, 252, 110);
    color: #f1f5f9;
}}
#sidebar QPushButton#sidebarNav {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    color: #9eb0cc;
    text-align: left;
    padding: 7px 10px;
    font-weight: 500;
}}
#sidebar QPushButton#sidebarNav:hover {{
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.09);
    color: {p["white"]};
}}
#sidebar QPushButton#sidebarToggle {{
    background: transparent;
    border: 0;
    border-top: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 6px;
    color: #7e8da8;
    text-align: left;
    padding: 6px 8px;
    font-size: 11px;
    font-weight: 600;
}}
#sidebar QPushButton#sidebarToggle:hover {{
    background: rgba(255, 255, 255, 0.04);
    color: {p["white"]};
}}
#sidebar QPushButton {{
    background: rgba(14, 18, 28, 175);
    border: 1px solid {subtle};
    border-left: 2px solid transparent;
    border-radius: 7px;
    text-align: left;
    padding: 7px 12px;
}}
#sidebar QPushButton:hover {{
    background: {glow_hover};
    border: 1px solid {_rgba(accent, 90)};
    border-left: 3px solid {accent};
    color: {p["white"]};
}}
#sidebar QPushButton:pressed {{
    background: {_rgba(accent, 34)};
}}
QPushButton#sendButton {{
    background: {accent};
    border: 1px solid {accent};
    border-radius: {max(8, ctl_radius)}px;
    color: #04121a;
}}
QPushButton#sendButton:hover {{
    background: {p["white"]};
    border: 1px solid {p["white"]};
}}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 0.14);
}}
QToolTip {{
    background: #101420;
    border: 1px solid rgba(255, 255, 255, 0.12);
    color: {p["text"]};
    border-radius: 7px;
    padding: 6px 10px;
}}
'''


def _enigma_liquid_glass_skin(accent, p, ctl_radius, card_radius, size, mono_stack) -> str:
    """Фирменный слой Enigma CS2 · Liquid Glass (серебристый шлифованный металл, титан и жидкое стекло).

    - Шлифованный серебристый металл / титан с зеркальными бликами (#a4b3cf / #c2d0eb)
    - Стеклянные карточки с верхним металлическим зеркальным фасетом (border-top: 1.5px solid #a4b3cf)
    - Спокойные акцентные капсулы для активных кнопок и переключателей
    - Сглаженные слайдеры с серебристым хромированным бегунком
    - Отсутствие тактических уголков и срезанных краёв
    """
    accent_glow = _rgba(accent, 90)
    accent_dim = _rgba(accent, 45)
    accent_light = _rgba(accent, 220)
    accent_border = _rgba(accent, 160)
    accent_faint = _rgba(accent, 25)
    return f'''
/* === Enigma CS2 · Brushed Silver Steel & Liquid Glass Skin === */
QMainWindow, QDialog, #appRoot {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #232837,
        stop:0.02 #4c5772,
        stop:0.05 #252a3a,
        stop:0.5 #161822,
        stop:0.98 #0e1016,
        stop:1 #2d3342
    );
    border: 1px solid #3c455c;
    border-top: 2px solid #b8c7e2;
    border-left: 1px solid #586582;
    border-right: 1px solid #202432;
    border-bottom: 2px solid #080a0e;
    color: #f4f6fa;
}}

#topbar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #2b3142,
        stop:0.04 #54607d,
        stop:0.08 #252a39,
        stop:1 #171923
    );
    border-bottom: 1.5px solid #333b4e;
    border-top: 1.5px solid #c2d0eb;
}}

#brand {{
    color: #ffffff;
    font-weight: 800;
}}

#brandSub, #hudBadge {{
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.09);
    color: #9aa9c7;
    border-radius: 5px;
    font-weight: 600;
}}

#hudBreadcrumb, QLabel#hudBreadcrumb {{
    background: transparent;
    border: 0;
    color: #94a3b8;
    font-size: 11.5px;
    font-weight: 600;
    padding: 3px 8px;
}}

#topCmdPill, QPushButton#topCmdPill {{
    background: #0d1018;
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 8px;
    color: #94a3b8;
    font-size: 11.5px;
    font-weight: 500;
    padding: 3px 14px;
}}

#topCmdPill:hover, QPushButton#topCmdPill:hover {{
    background: #141926;
    border: 1px solid {accent};
    color: #f1f5f9;
}}

QPushButton#windowButton, QPushButton#closeButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
}}

QPushButton#windowButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #323a4d, stop:1 #1e222d);
    border: 1px solid #5d6a87;
    border-top: 1.5px solid #c2d0eb;
}}

QPushButton#closeButton:hover {{
    background: #ff3355;
    border: 1px solid #ff6680;
    border-top: 1.5px solid #ffffff;
}}

#sidebar {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #1a1d27,
        stop:0.03 #30374b,
        stop:0.08 #1c1f2b,
        stop:0.96 #13151e,
        stop:1 #384259
    );
    border-right: 1.5px solid #48546f;
    border-top: 1.5px solid #8e9ebb;
}}

#sidebarSection {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: 11px;
    font-weight: 700;
    color: #8b95a8;
    letter-spacing: 1.4px;
    text-transform: uppercase;
    padding: 12px 6px 4px 6px;
    background: transparent;
}}

/* Кнопка «Новый чат» в стиле Enigma с серебряным металлическим фасетом */
#sidebar QPushButton#primary, QPushButton#primary {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {_rgba(accent, 35)},
        stop:0.06 rgba(255, 255, 255, 0.4),
        stop:0.14 {_rgba(accent, 55)},
        stop:0.85 {_rgba(accent, 40)},
        stop:1 {_rgba(accent, 25)}
    );
    border: 1px solid {_rgba(accent, 70)};
    border-top: 1.5px solid #ffffff;
    border-bottom: 2px solid {_rgba(accent, 90)};
    border-radius: 8px;
    color: #ffffff;
    font-weight: 700;
    font-size: 13px;
    letter-spacing: 0.5px;
    padding: 8px 16px;
    min-height: 24px;
}}

#sidebar QPushButton#primary:hover, QPushButton#primary:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {_rgba(accent, 55)},
        stop:0.06 rgba(255, 255, 255, 0.6),
        stop:0.14 {_rgba(accent, 75)},
        stop:0.85 {_rgba(accent, 60)},
        stop:1 {_rgba(accent, 45)}
    );
    border: 1px solid #ffffff;
    color: #ffffff;
}}

#sidebar QPushButton#primary:pressed, QPushButton#primary:pressed {{
    background: {_rgba(accent, 85)};
    border-color: {accent};
}}

#sidebar QPushButton#primary:disabled, QPushButton#primary:disabled {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #2c1a20,
        stop:1 #1c1115
    );
    border: 1px solid #3d2229;
    border-top: 1px solid #5a303a;
    border-bottom: 1px solid #140b0e;
    color: #8c767c;
}}

/* Элементы быстрой навигации сайдбара в стиле Zcode / Antigravity */
#sidebar QPushButton#sidebarNav, QPushButton#sidebarNav {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    color: #a4b3cf;
    font-size: 12.5px;
    font-weight: 500;
    text-align: left;
    padding: 6px 12px;
    min-height: 20px;
}}
#sidebar QPushButton#sidebarNav:hover, QPushButton#sidebarNav:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(58, 68, 92, 0.45), stop:1 rgba(30, 34, 46, 0.45));
    border: 1px solid #363e52;
    border-top: 1.2px solid #7d8ea9;
    color: #ffffff;
}}

/* Переключатель сворачиваемой панели инструментов */
#sidebar QPushButton#sidebarToggle, QPushButton#sidebarToggle {{
    background: transparent;
    border: 1px solid #282f3f;
    border-top: 1.2px solid #4a5670;
    border-radius: 6px;
    color: #8b95a8;
    font-size: 11px;
    font-weight: 600;
    text-align: left;
    padding: 4px 10px;
    min-height: 18px;
    margin-top: 2px;
}}
#sidebar QPushButton#sidebarToggle:hover, QPushButton#sidebarToggle:hover {{
    background: rgba(45, 52, 70, 0.5);
    border-color: #586584;
    color: #ffffff;
}}

/* Вторичные кнопки сайдбара — шлифованные металлические пластины */
#sidebar QPushButton {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #292f40,
        stop:0.04 #495470,
        stop:0.08 #252a39,
        stop:1 #171922
    );
    border: 1px solid #3c455b;
    border-top: 1.5px solid #8e9ebb;
    border-bottom: 1.5px solid #0d0f14;
    border-radius: 8px;
    color: #dbe2ef;
    font-size: 13px;
    font-weight: 600;
    text-align: left;
    padding: 8px 14px;
    min-height: 24px;
}}

#sidebar QPushButton#accountIconBtn {{
    text-align: center;
    padding: 0px;
    min-height: 0px;
}}

#sidebar QPushButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #343c52,
        stop:0.04 #5b688c,
        stop:0.08 #2d3447,
        stop:1 #1c202c
    );
    border: 1px solid #586584;
    border-top: 1.5px solid #c2d0eb;
    color: #ffffff;
}}

#sidebar QPushButton:checked, #sidebar QPushButton:pressed {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {_rgba(accent, 90)}, stop:1 {_rgba(accent, 40)});
    border: 1px solid {accent};
    border-top: 1px solid {accent_light};
    color: #ffffff;
}}

/* Поле поиска в сайдбаре */
#sidebar QLineEdit {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1a1c25, stop:1 #14161f);
    border: 1px solid #363c4e;
    border-top: 1.5px solid #5a637a;
    border-radius: 8px;
    color: #ffffff;
    padding: 7px 12px;
    font-size: 12px;
}}

#sidebar QLineEdit:focus {{
    border: 1px solid {accent};
    border-top: 1.5px solid #ffffff;
    background: #1e212d;
}}

/* Список чатов */
#sidebar QListWidget {{
    background: transparent;
    border: 0;
}}

#sidebar QListWidget::item {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    color: #9ea8bc;
    padding: 0px;
    margin: 1px 2px;
    font-size: 12px;
    font-weight: 500;
}}

#sidebar QListWidget::item:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(58, 68, 92, 0.35), stop:1 rgba(30, 34, 46, 0.35));
    border: 1px solid #4a5773;
    border-left: 2.5px solid {accent};
    color: #ffffff;
}}

#sidebar QListWidget::item:selected {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {_rgba(accent, 22)},
        stop:0.45 {_rgba(accent, 10)},
        stop:1 {_rgba(accent, 3)}
    );
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-left: 3px solid {accent};
    color: #e6edf7;
    font-weight: 600;
}}

/* Верхняя панель (Header / Toolbar) — титановый профиль */
#toolbar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #2a3041,
        stop:0.03 #4e5a77,
        stop:0.07 #252a3a,
        stop:1 #161822
    );
    border-bottom: 1.5px solid #353d52;
    border-top: 1.5px solid #8e9ebb;
}}

#toolbar QPushButton, #toolbar QComboBox {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #262c3c,
        stop:0.04 #434e6a,
        stop:0.08 #232836,
        stop:1 #171922
    );
    border: 1px solid #3c455c;
    border-top: 1.5px solid #8e9ebb;
    border-bottom: 1.5px solid #0d0f14;
    border-radius: 8px;
    color: #dbe2ef;
    padding: 6px 12px;
}}

#toolbar QPushButton:hover, #toolbar QComboBox:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #30374b,
        stop:0.04 #546284,
        stop:0.08 #2b3142,
        stop:1 #1c1f2b
    );
    border: 1px solid #556281;
    border-top: 1.5px solid #c2d0eb;
    color: #ffffff;
}}

/* Вкладки рабочей области */
#workspaceTabBar {{
    background: #111319;
    border-bottom: 1px solid #282c39;
}}

QTabBar#workspaceTabs::tab {{
    background: transparent;
    color: #828a9c;
    border: 0;
    border-bottom: 2px solid transparent;
    padding: 8px 14px;
    font-size: 12px;
    font-weight: 600;
}}

QTabBar#workspaceTabs::tab:hover {{
    color: #ffffff;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 0.08), stop:1 rgba(255, 255, 255, 0.02));
    border-top: 1.2px solid rgba(255, 255, 255, 0.16);
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}

QTabBar#workspaceTabs::tab:selected {{
    color: #f8fafc;
    background: rgba(20, 24, 34, 240);
    border-bottom: 2px solid {accent};
    border-top: 1px solid rgba(255, 255, 255, 0.10);
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}

QPushButton#tabCloseButton:hover {{
    background: rgba(239, 68, 68, 0.25);
    color: #ff6b6b;
    border-radius: 4px;
}}

QPushButton#newTabButton:hover {{
    background: rgba(255, 255, 255, 0.12);
    color: #ffffff;
    border-radius: 4px;
}}

/* Поле ввода (Composer) — Google Antigravity matte obsidian floating card */
#composer {{
    background: rgba(21, 24, 33, 246);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-top: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 16px;
}}

#composer:focus-within {{
    border: 1px solid rgba(255, 255, 255, 0.24);
}}

/* Кнопка отправки */
QPushButton#sendButton {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {accent_light},
        stop:0.06 #ffffff,
        stop:0.14 {accent},
        stop:0.85 {_rgba(accent, 200)},
        stop:1 {_rgba(accent, 150)}
    );
    border: 1px solid {accent};
    border-top: 1.5px solid #ffffff;
    border-bottom: 2px solid {_rgba(accent, 100)};
    border-radius: 8px;
    color: #ffffff;
}}

QPushButton#sendButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #ff6685,
        stop:0.06 #ffffff,
        stop:0.14 #ff4766,
        stop:0.85 #e5244b,
        stop:1 #a1102c
    );
    border-color: #ffffff;
}}

/* Чипы подсказок над полем ввода (спокойный Obsidian pill) */
.chip, QPushButton#chip, QPushButton#modeButton, QWidget#chipsRow QPushButton {{
    background: rgba(255, 255, 255, 0.045);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 12px;
    color: #cbd5e1;
    padding: 5px 12px;
}}

.chip:hover, QPushButton#chip:hover, QPushButton#modeButton:hover, QWidget#chipsRow QPushButton:hover {{
    background: rgba(255, 255, 255, 0.09);
    border-color: rgba(255, 255, 255, 0.20);
    color: #f8fafc;
}}

/* Статусная строка внизу окна */
#statusBar, QStatusBar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #181b25, stop:1 #0c0e13);
    border-top: 1px solid #2e3447;
    color: #8b95a8;
    font-size: 11px;
}}

/* Карточки параметров и панелей в стиле Enigma — серебристый металл */
.card, .panel, .glassCard, #gameVisualCard, .enigmaCard, #enigmaCard, #settingsCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #282e3e,
        stop:0.03 #4a5672,
        stop:0.07 #242938,
        stop:0.6 #1a1d27,
        stop:1 #12141c
    );
    border: 1px solid #3c455c;
    border-top: 1.5px solid #a4b3cf;
    border-left: 1px solid #586582;
    border-right: 1px solid #252937;
    border-bottom: 2px solid #090b10;
    border-radius: 12px;
}}

/* Приветственный экран в стиле Enigma CS2 */
#statusChip {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #2f3547,
        stop:0.04 #54607d,
        stop:0.08 #2b3040,
        stop:1 #191c26
    );
    border: 1px solid #48536d;
    border-top: 1.5px solid #c2d0eb;
    border-bottom: 1.5px solid #0d0f14;
    border-radius: 12px;
    color: #e4eaf6;
    padding: 4px 14px;
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 1.2px;
}}

#welcomeLogo {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #32394c,
        stop:0.03 #616f8f,
        stop:0.08 #2e3447,
        stop:0.5 #212534,
        stop:1 #141721
    );
    border: 1px solid #4a5570;
    border-top: 2px solid #dce8ff;
    border-bottom: 2px solid #080a0e;
    border-radius: 12px;
    color: #ffffff;
    font-size: 26px;
    font-weight: 800;
}}

#welcomeTitle {{
    color: #e7edf6;
    font-size: 22px;
    font-weight: 800;
    letter-spacing: 0.5px;
}}

#welcomeSub {{
    color: #9aa5b9;
    font-size: 12px;
    font-weight: 500;
}}

#welcomeChip, QPushButton#welcomeChip {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #2a3040,
        stop:0.03 #525f7e,
        stop:0.07 #272c3d,
        stop:0.6 #1c1f2b,
        stop:1 #141620
    );
    border: 1px solid #3c455c;
    border-top: 1.5px solid #a8b8d8;
    border-left: 1px solid #586582;
    border-right: 1px solid #202432;
    border-bottom: 2px solid #0a0c10;
    border-radius: 8px;
    color: #dbe2ef;
    font-weight: 600;
    font-size: 12px;
    padding: 0px;
    min-height: 74px;
}}

#welcomeChip:hover, QPushButton#welcomeChip:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #353d52,
        stop:0.03 #637398,
        stop:0.07 #32384c,
        stop:0.6 #232736,
        stop:1 #181b26
    );
    border: 1px solid #5a6887;
    border-top: 2px solid #ffffff;
    color: #ffffff;
}}

/* Инструментальные панели агента и консоли */
#agentbar, #consolebar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #232837,
        stop:0.03 #414b63,
        stop:0.07 #1f2331,
        stop:1 #141620
    );
    border-bottom: 1.5px solid #2c3344;
    border-top: 1px solid #566380;
}}

#agentbar QPushButton, #consolebar QPushButton {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #282e3e,
        stop:0.04 #4a5673,
        stop:0.08 #252a38,
        stop:1 #171922
    );
    border: 1px solid #3c455c;
    border-top: 1.5px solid #8e9ebb;
    border-bottom: 1.5px solid #0d0f14;
    border-radius: 6px;
    color: #dbe2ef;
    padding: 5px 11px;
    font-weight: 600;
    font-size: 12px;
}}

#agentbar QPushButton:hover, #consolebar QPushButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #323a4d,
        stop:0.04 #596788,
        stop:0.08 #2d3345,
        stop:1 #1c202c
    );
    border: 1px solid #586584;
    border-top: 1.5px solid #c2d0eb;
    color: #ffffff;
}}

#agentbar QPushButton:checked, #consolebar QPushButton:checked {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {accent},
        stop:0.06 #ffffff,
        stop:0.14 {_rgba(accent, 220)},
        stop:1 {_rgba(accent, 160)}
    );
    border: 1px solid {accent};
    border-top: 1.5px solid #ffffff;
    color: #ffffff;
}}

/* Ультратонкие парящие скроллбары в стиле современных IDE */
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 0;
    border-radius: 3px;
}}

QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 0.14);
    min-height: 28px;
    border-radius: 3px;
}}

QScrollBar::handle:vertical:hover {{
    background: rgba(255, 255, 255, 0.28);
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0;
    background: transparent;
    border: 0;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    margin: 0;
    border-radius: 3px;
}}

QScrollBar::handle:horizontal {{
    background: rgba(255, 255, 255, 0.14);
    min-width: 28px;
    border-radius: 3px;
}}

QScrollBar::handle:horizontal:hover {{
    background: rgba(255, 255, 255, 0.28);
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0;
    background: transparent;
    border: 0;
}}

/* Кнопки-пилюли горячих клавиш [ N ], [ Alt ] */
QLabel#keyBadge, .keyBadge, QPushButton#keyBadge {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {accent_light},
        stop:0.06 #ffffff,
        stop:0.14 {accent},
        stop:1 {_rgba(accent, 180)}
    );
    color: #ffffff;
    border: 1px solid {accent};
    border-top: 1.5px solid #ffffff;
    border-bottom: 2px solid {_rgba(accent, 120)};
    border-radius: 5px;
    padding: 3px 8px;
    font-weight: 700;
    font-size: 11px;
}}

/* Серебристые цифровые индикаторы */
QLabel#valueBadge, .valueBadge {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #2f3547,
        stop:0.05 #54607d,
        stop:0.1 #2b3040,
        stop:1 #191c26
    );
    color: #f0f4fc;
    border: 1px solid #48536d;
    border-top: 1.5px solid #a4b3cf;
    border-bottom: 1.5px solid #0d0f14;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 11px;
    font-family: {mono_stack};
    font-weight: 700;
}}

/* Тонкие горизонтальные слайдеры с хромированным бегунком */
QSlider::groove:horizontal {{
    height: 4px;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0a0c10, stop:1 #222634);
    border: 1px solid #383e52;
    border-bottom: 1px solid #4a546d;
    border-radius: 2px;
}}

QSlider::sub-page:horizontal {{
    height: 4px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent}, stop:1 {accent_light});
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -6px 0;
    background: qradialgradient(cx:0.35, cy:0.35, radius:0.65, fx:0.3, fy:0.3,
        stop:0 #ffffff,
        stop:0.3 #eef3fb,
        stop:0.75 #b8c4d8,
        stop:1 #7d8b9f
    );
    border: 1px solid #ffffff;
    border-bottom: 1px solid #6b778d;
    border-radius: 8px;
}}

QSlider::handle:horizontal:hover {{
    background: qradialgradient(cx:0.35, cy:0.35, radius:0.65, fx:0.3, fy:0.3,
        stop:0 #ffffff,
        stop:0.4 {accent_light},
        stop:0.8 {accent},
        stop:1 {accent}
    );
    border: 1.5px solid #ffffff;
}}

/* Сообщения в чате (Obsidian Studio Bubbles) */
#userBubble {{
    background: rgba(27, 29, 36, 0.94);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px 12px 5px 12px;
    padding: 10px 14px;
}}

#userBubble QLabel {{
    color: #e4ebf5;
    font-size: 13px;
}}

#userBubble #bubbleHeader {{
    color: #8296b0;
    font-weight: 600;
}}

#userBubble:hover {{
    border-color: rgba(255, 255, 255, 0.14);
}}

#aiBubble {{
    background: rgba(13, 17, 25, 0.90);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 12px 12px 12px 5px;
    padding: 12px 16px;
}}

#aiBubble:hover {{
    border-color: rgba(255, 255, 255, 0.10);
}}

#aiBubble QLabel {{
    color: #e4ebf5;
    font-size: 13px;
}}

#aiBubble #bubbleHeader {{
    color: #8293aa;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.4px;
}}

#errorBubble {{
    background: transparent;
    border: 0;
}}

/* Инструменты композера — минималистичный Google Antigravity стиль без тяжёлых рамок */
#composer QPushButton {{
    background: transparent;
    border: 0;
    border-radius: 10px;
    color: #94a3b8;
    padding: 4px 8px;
    font-size: 12px;
}}

#composer QPushButton:hover {{
    background: rgba(255, 255, 255, 0.08);
    border: 0;
    color: #f8fafc;
}}

#composer QPushButton#composerIconBtn {{
    text-align: center;
    padding: 0px;
    border-radius: 14px;
}}

#composer QPushButton#composerChip, QPushButton#composerChip, #composer QPushButton#chip {{
    background: transparent;
    border: 0;
    border-radius: 8px;
    color: #94a3b8;
    padding: 4px 8px;
    font-size: 11.5px;
    font-weight: 500;
}}

#composer QPushButton#composerChip:hover, QPushButton#composerChip:hover, #composer QPushButton#chip:hover {{
    background: rgba(255, 255, 255, 0.07);
    border: 0;
    color: #f8fafc;
}}

/* === Enigma CS2 Settings Suite & Antigravity Ergonomics === */
#dialogHeader {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #2b3142,
        stop:0.04 #54607d,
        stop:0.08 #252a39,
        stop:1 #171923
    );
    border-bottom: 1.5px solid #333b4e;
    border-top: 1.5px solid #c2d0eb;
}}

#dialogHeader QLabel#pageTitle {{
    color: #ffffff;
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0.4px;
}}

#dialogHeader QLabel[muted="true"] {{
    color: #8b95a8;
    font-size: 11.5px;
    margin-left: 8px;
}}

#dialogHeader QPushButton#closeButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #a4b3cf;
    font-size: 18px;
    font-weight: 400;
}}

#dialogHeader QPushButton#closeButton:hover {{
    background: #ff3355;
    border: 1px solid #ff6680;
    border-top: 1.5px solid #ffffff;
    color: #ffffff;
}}

#settingsSidebar {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #1a1d27,
        stop:0.03 #30374b,
        stop:0.08 #1c1f2b,
        stop:0.96 #13151e,
        stop:1 #353d52
    );
    border-right: 1.5px solid #3c455c;
    border-top: 1.5px solid #8e9ebb;
}}

QLineEdit#settingsSearch {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #181a24, stop:1 #12141c);
    border: 1px solid #363c4e;
    border-top: 1.5px solid #5a637a;
    border-radius: 7px;
    color: #ffffff;
    padding: 6px 11px;
    font-size: 12px;
    selection-background-color: {accent};
}}

QLineEdit#settingsSearch:focus {{
    border: 1px solid {accent};
    border-top: 1.5px solid #ffffff;
    background: #1b1e2b;
}}

QListWidget#providerList {{
    background: transparent;
    border: 0;
    outline: none;
    padding: 4px 2px;
}}

QListWidget#providerList::item {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #9aa5b9;
    padding: 6px 10px;
    margin: 1.5px 2px;
    font-size: 12.5px;
    font-weight: 600;
    min-height: 20px;
}}

QListWidget#providerList::item:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(255, 255, 255, 0.06), stop:1 rgba(255, 255, 255, 0.02));
    border: 1px solid rgba(164, 179, 207, 0.25);
    color: #ffffff;
}}

QListWidget#providerList::item:selected {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {_rgba(accent, 80)},
        stop:1 {_rgba(accent, 30)}
    );
    border: 1px solid {accent};
    border-top: 1.2px solid {accent_light};
    border-left: 3.5px solid {accent};
    border-radius: 6px;
    color: #ffffff;
    font-weight: 700;
}}

QLabel#sectionHeader, .sectionHeader, #sidebarSection {{
    color: #7f8c9f;
    font-size: 10.5px;
    font-weight: 800;
    letter-spacing: 1.4px;
    text-transform: uppercase;
    padding: 10px 8px 3px 8px;
    background: transparent;
}}

#settingsCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #141926,
        stop:1 #0d1019
    );
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-top: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 11px;
}}

#settingsCard QLineEdit, #settingsCard QSpinBox, #settingsCard QDoubleSpinBox, #settingsCard QComboBox {{
    background: #0a0d15;
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 7px;
    color: #e4eaf6;
    padding: 5px 10px;
    min-height: 22px;
    font-size: 12px;
}}

#settingsCard QLineEdit:focus, #settingsCard QSpinBox:focus, #settingsCard QComboBox:focus {{
    border: 1px solid {accent};
    background: #101522;
    color: #ffffff;
}}

#settingsCard QComboBox::drop-down {{
    border: 0;
    width: 22px;
}}

#settingsCard QComboBox QAbstractItemView {{
    background: #14151a;
    border: 1px solid rgba(255, 255, 255, 0.11);
    border-radius: 12px;
    color: #e4eaf6;
    selection-background-color: rgba(255, 255, 255, 0.10);
    selection-color: #ffffff;
    outline: 0;
    padding: 5px;
}}

QDialog QPushButton {{
    background: rgba(24, 27, 36, 235);
    border: 1px solid rgba(255, 255, 255, 0.11);
    border-radius: 9px;
    color: #dbe2ef;
    min-height: 20px;
    padding: 5px 13px;
    font-size: 12px;
    font-weight: 600;
}}

QDialog QPushButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #323a4d,
        stop:0.04 #596788,
        stop:0.08 #2d3345,
        stop:1 #1c202c
    );
    border: 1px solid #586584;
    border-top: 1.5px solid #c2d0eb;
    color: #ffffff;
}}

QDialog QPushButton#primary {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {_rgba(accent, 45)},
        stop:0.06 rgba(255, 255, 255, 0.4),
        stop:0.14 {_rgba(accent, 65)},
        stop:0.85 {_rgba(accent, 50)},
        stop:1 {_rgba(accent, 35)}
    );
    border: 1px solid {_rgba(accent, 80)};
    border-top: 1.5px solid #ffffff;
    border-bottom: 2px solid {_rgba(accent, 95)};
    border-radius: 7px;
    color: #ffffff;
    font-weight: 700;
    padding: 7px 22px;
}}

QDialog QPushButton#primary:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {_rgba(accent, 65)},
        stop:0.06 rgba(255, 255, 255, 0.6),
        stop:0.14 {_rgba(accent, 80)},
        stop:0.85 {_rgba(accent, 65)},
        stop:1 {_rgba(accent, 50)}
    );
    border-color: #ffffff;
}}

/* Розділювачі QSplitter */
QSplitter::handle {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1a1d27, stop:0.5 #2a3142, stop:1 #14161f);
    border: 1px solid #333d52;
    border-top: 1px solid #7d8ea9;
}}

QSplitter::handle:horizontal {{
    width: 3px;
}}

QSplitter::handle:vertical {{
    height: 3px;
}}

QSplitter::handle:hover {{
    background: {accent};
    border-color: {accent_light};
}}

/* Заголовки таблиць QHeaderView */
QHeaderView::section {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #252a38, stop:1 #171922);
    color: #c2d0eb;
    border: 0;
    border-bottom: 1.5px solid #3c455c;
    border-right: 1px solid #282f40;
    padding: 6px 10px;
    font-weight: 700;
    font-size: 11px;
    font-family: 'Cascadia Mono', Consolas, monospace;
    letter-spacing: 0.5px;
}}

/* Таблиці QTableWidget */
QTableWidget, QTableView {{
    background: #11131a;
    border: 1px solid #282f40;
    border-radius: 8px;
    gridline-color: #1e2230;
    color: #dbe2ef;
    selection-background-color: {_rgba(accent, 60)};
    selection-color: #ffffff;
}}

QTableWidget::item, QTableView::item {{
    padding: 6px 8px;
}}

QTableWidget::item:selected, QTableView::item:selected {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {_rgba(accent, 70)},
        stop:0.5 {_rgba(accent, 30)},
        stop:1 {_rgba(accent, 10)}
    );
    color: #ffffff;
}}

QMenu {{
    background: #14151a;
    border: 1px solid rgba(255, 255, 255, 0.11);
    border-radius: 12px;
    padding: 5px;
}}

QMenu::item {{
    background: transparent;
    color: #dbe2ef;
    padding: 5px 20px 5px 12px;
    border-radius: 7px;
    margin: 1px 2px;
    min-height: 22px;
    font-size: 12px;
}}

QMenu::item:selected {{
    background: rgba(255, 255, 255, 0.09);
    color: #ffffff;
    font-weight: 600;
}}

QMenu::item:disabled {{
    color: #5d677d;
    background: transparent;
}}

QMenu::separator {{
    height: 1px;
    background: rgba(255, 255, 255, 0.08);
    margin: 5px 8px;
}}

QToolTip {{
    background: #101420;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 7px;
    color: #f0f4fc;
    padding: 6px 10px;
    font-size: 11.5px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}}

/* Панель ходу думок та дій агента (ProcessPanel) */
#processPanel {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(35, 41, 57, 0.78),
        stop:0.04 rgba(61, 71, 95, 0.78),
        stop:0.08 rgba(31, 35, 49, 0.78),
        stop:1 rgba(18, 20, 28, 0.78)
    );
    border: 1px solid #363e52;
    border-top: 1.2px solid #7d8ea9;
    border-bottom: 1.5px solid #0d0f14;
    border-radius: 8px;
    padding: 6px 10px;
    margin: 4px 0 8px 0;
}}

#processPanel QToolButton {{
    background: transparent;
    border: none;
    color: #a4b3cf;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.6px;
    padding: 2px 4px;
}}

#processPanel QToolButton:hover {{
    color: #ffffff;
}}

#processLive {{
    color: #e2e8f0;
    font-size: 11.5px;
    font-family: 'Cascadia Mono', 'Segoe UI', Consolas, monospace;
    font-weight: 600;
    letter-spacing: 0.3px;
}}

#processThought {{
    color: #94a3b8;
    font-size: 11.5px;
    font-style: italic;
    padding: 4px 8px;
    background: rgba(14, 16, 23, 0.65);
    border-left: 2px solid {accent};
    border-radius: 4px;
    margin: 3px 0;
}}

/* Кнопка копіювання, редагування та відкату повідомлення (м'яка капсула) */
#bubbleCopy, #bubbleEdit {{
    background: rgba(24, 27, 35, 215);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 9px;
    color: #b4c0d4;
    font-size: 10.5px;
    font-weight: 600;
    padding: 2px 9px;
}}

#bubbleCopy:hover, #bubbleEdit:hover {{
    background: rgba(38, 44, 58, 235);
    border: 1px solid {accent};
    color: #f8fafc;
}}

#bubbleUndo {{
    background: rgba(24, 27, 35, 228);
    border: 1px solid rgba(255, 255, 255, 0.13);
    border-radius: 11px;
    color: #d7dfeb;
    font-size: 11px;
    font-weight: 500;
    padding: 2px 11px;
}}

#bubbleUndo:hover {{
    background: rgba(38, 44, 58, 242);
    border: 1px solid {accent};
    color: #ffffff;
}}

#attachmentChip {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #252a38,
        stop:0.08 #3b445a,
        stop:0.15 #212532,
        stop:1 #151821
    );
    border: 1px solid #363e52;
    border-top: 1.2px solid #7d8ea9;
    border-radius: 6px;
    color: #dbe2ef;
    padding: 3px 8px;
    font-size: 11px;
}}
'''


# Backward-compatible default (uses a stub config so the module is importable
# even before the real config manager is wired up).
class _DefaultConfig:
    def get(self, key, default=None):
        return default
    def __contains__(self, key):
        return False


DARK = build_theme(_DefaultConfig())
