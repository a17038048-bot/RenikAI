# RenikAI — Studio Design & Stability Patch (v0.10.0)

Патч редизайну інтерфейсу, безпеки та продуктивності для настільного клієнта RenikAI (`RenikAI_v0.8.0` / гілка `0.10.0`):

1. `ui/theme_engine.py` — оновлено палітри `aurora_studio`, `default_dark` та `liquid_glass`; прибрано шумні металеві градієнти й білі 2px-рамки в `_enigma_liquid_glass_skin`; підвищено щільність `#aiBubble` (`0.66 -> 0.88`, Enigma `0.72 -> 0.90`); додано стилізацію `#headerGitPill` і `#welcomeActionBtn` під активну тему.
2. `ui/floating_composer.py` — поле вводу повністю адаптується під активну тему (`PALETTES`, `accent_quad`, `ink_on`), прибрано жорстко вшиті темні кольори `#0a0a0f` / `#5ff7ff`, рамки `HudCorners` вмикаються лише в режимі `tactical`, додано `refresh_theme()`.
3. `ui/chat_view.py` — екран привітання `show_welcome()` бере кольори з активної теми (світлої й темної), прибрано зайву телеметрію `RAM %` та жорстко вшитий синій `#4da3ff`.
4. `ui/chat_header_bar.py` — видалено жорстко вшитий шлях `c:\RenikAI_v0.8.0`, додано переклад `cloud_btn`, а `git_pill` переведено на `headerGitPill`.
5. `ui/main_window.py` — при згортанні вікна в `changeEvent` зупиняються `media_background`, `frame_timer` і таймер 3D-аватара.
6. `ui/media_background.py` — у `__init__` задається інтервал таймера без передчасного старту 30fps до `reload()`.
7. `core/capability_pack.py` — ліміт `MAX_BRIDGE_BYTES = 16 MiB`, токен `RENIK_BRIDGE_TOKEN` і валідація `_shell_command`.
8. `core/elevation.py` — права `0o700`/`0o600`, перевірка symlink і гарантоване очищення у `finally`.

## Перевірка

```bash
python3 -W error tests/test_audit_fixes.py
```
