# RenikAI — Audit Fixes & UI Contrast Patch (v0.10.0)

Патч исправлений безопасности, производительности и визуальной читаемости для клиентского кода RenikAI (`RenikAI_v0.8.0` / ветка `0.10.0`):

1. `ui/chat_header_bar.py` — удалён жёстко вшитый путь `c:\RenikAI_v0.8.0` в кнопке рабочей папки; добавлен перевод подсказки `cloud_btn` в `retranslate_ui()`.
2. `ui/theme_engine.py` — повышена плотность фона `#aiBubble` в тёмных темах (`0.66 -> 0.88`, Enigma `0.72 -> 0.90`) и усилена 1px рамка для чёткой читаемости текста поверх 3D-фона.
3. `ui/main_window.py` — при сворачивании окна в `changeEvent` останавливаются `media_background`, `frame_timer` и таймер 3D-аватара (`voice_card` / `voice_avatar`).
4. `ui/media_background.py` — в `__init__` задаётся интервал таймера без принудительного старта 30fps до проверки `_any_animation()` в `reload()`.
5. `core/capability_pack.py` — добавлен лимит размера пакета моста (`MAX_BRIDGE_BYTES = 16 MiB`), опциональный токен `RENIK_BRIDGE_TOKEN` и валидация `_shell_command` (запрет пустых строк, NUL, CR/LF).
6. `core/elevation.py` — временная папка/скрипт UAC получают права `0o700`/`0o600`, проверяется отсутствие symlink у `answer`, а `finally` гарантирует удаление через `shutil.rmtree`.

## Проверка

```bash
python3 -W error tests/test_audit_fixes.py
```
