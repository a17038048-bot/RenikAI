"""Animated media background for RenikAI.

Optimisations over the previous version:
* ``_tick`` no longer triggers ``update()`` when parallax and effects are off.
* ``paintEvent`` skips the costly blur downscale when the value is 0.
* The animation timer is paused while the host window is hidden.
* Per-paint colour/dim/tint values are cached and only rebuilt on change.
* The window-sized pixmap is cached, so scrolling no longer rescales the
  full-resolution wallpaper on every repaint.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from PySide6.QtCore import QEvent, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMovie, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
except ImportError:  # Qt Multimedia can be absent in a source-only environment.
    QAudioOutput = QMediaPlayer = QVideoSink = None


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".svg"}
GIF_EXTENSIONS = {".gif"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v"}

# Тот же интервал, что у эффектов, ядра и курсора: один источник правды.
from core.app_style import performance_interval                   # noqa: E402


def _clamp(value, lo, hi, default):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


class MediaBackground(QWidget):
    error = Signal(str)

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.source_image = QImage()
        self.frame_image = QImage()
        self.movie = None
        self.player = None
        self.video_sink = None
        self.audio = None
        self.phase = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        # Cached paint values.
        self._fallback = QColor(5, 7, 11)
        self._tint = QColor(18, 8, 10, 46)
        self._dim_alpha = 0
        self._opacity = 1.0
        self._blur = 0
        self._parallax = 0
        self._frame_cache = None  # type: QImage | None
        self._frame_cache_key = None
        self._draw_cache = None    # type: QPixmap | None
        self._draw_cache_key = None
        self.animation = QTimer(self)
        self.animation.setTimerType(Qt.PreciseTimer)
        self.animation.timeout.connect(self._tick)
        self.animation.setInterval(performance_interval(config))
        if parent is not None:
            parent.installEventFilter(self)
        self.reload()

    def _default_path(self):
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        return base / "assets" / "backgrounds" / "ember_hud.svg"

    # -- lifecycle -------------------------------------------------------

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Hide, QEvent.Show):
            self._sync_timer(event.type() == QEvent.Show)
        return super().eventFilter(obj, event)

    def hideEvent(self, event):
        self.animation.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        self._sync_timer(True)
        super().showEvent(event)

    def _sync_timer(self, visible):
        if visible and self._any_animation():
            if not self.animation.isActive():
                self.animation.start()
        else:
            self.animation.stop()

    def _any_animation(self):
        # If we only have a still image with no parallax, no animation is needed.
        # Выключенный фон не анимируется даже при ненулевом parallax: значение
        # parallax живёт в конфиге и переживает выключение, а таймер при этом
        # перерисовывал окно 30 раз в секунду впустую (замер: ~76% CPU).
        if self.config is not None:
            try:
                if not self.config.get("background_enabled", True):
                    return False
            except Exception:                                   # noqa: BLE001
                pass
        return self._parallax > 0 or self.movie is not None or self.player is not None

    def stop_media(self):
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
        self.movie = None
        if self.player:
            self.player.stop()
            self.player.deleteLater()
        if self.video_sink:
            self.video_sink.deleteLater()
        if self.audio:
            self.audio.deleteLater()
        self.player = self.video_sink = self.audio = None
        self.source_image = QImage()
        self.frame_image = QImage()
        self._frame_cache = None
        self._frame_cache_key = None

    def reload(self):
        self.stop_media()
        self.animation.setInterval(performance_interval(self.config))
        if not self.config.get("background_enabled", True):
            self._refresh_cached_values()
            self.update()
            self._sync_timer(True)
            return
        raw = str(self.config.get("background_path", "") or "").strip()
        path = Path(raw) if raw else self._default_path()
        if not path.is_file():
            path = self._default_path()
        suffix = path.suffix.lower()
        if suffix in GIF_EXTENSIONS:
            self.movie = QMovie(str(path))
            self.movie.setCacheMode(QMovie.CacheMode.CacheAll)
            self.movie.frameChanged.connect(self._movie_frame)
            self.movie.finished.connect(self._movie_finished)
            speed = _clamp(self.config.get("background_speed", 100), 20, 250, 100)
            self.movie.setSpeed(speed)
            self.movie.start()
            if not self.config.get("background_playing", True):
                self.movie.setPaused(True)
        elif suffix in VIDEO_EXTENSIONS:
            self._load_video(path)
        else:
            self.source_image = QImage(str(path))
            if self.source_image.isNull():
                self.error.emit(f"Не удалось открыть фон: {path}")
        self._refresh_cached_values()
        self._sync_timer(True)
        self.update()

    def _load_video(self, path):
        if QMediaPlayer is None:
            self.error.emit("Qt Multimedia недоступен. Переустановите зависимости RenikAI.")
            return
        self.player = QMediaPlayer(self)
        self.video_sink = QVideoSink(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.0)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video_sink)
        self.video_sink.videoFrameChanged.connect(self._video_frame)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.player.errorOccurred.connect(lambda _error, text: self.error.emit(text or "Ошибка воспроизведения видео"))
        try:
            self.player.setPlaybackRate(max(0.25, min(2.5, float(self.config.get("background_speed", 100)) / 100.0)))
        except (TypeError, ValueError):
            self.player.setPlaybackRate(1.0)
        self.player.setSource(QUrl.fromLocalFile(str(path.resolve())))
        if self.config.get("background_playing", True):
            self.player.play()

    def _movie_frame(self, _number):
        if self.movie:
            self.frame_image = self.movie.currentImage()
            self.update()

    def _movie_finished(self):
        if self.movie and self.config.get("background_loop", True):
            self.movie.jumpToFrame(0)
            self.movie.start()

    def _video_frame(self, frame):
        image = frame.toImage()
        if not image.isNull():
            self.frame_image = image
            self.update()

    def _media_status(self, status):
        if self.player and status == QMediaPlayer.MediaStatus.EndOfMedia and self.config.get("background_loop", True):
            self.player.setPosition(0)
            self.player.play()

    def set_playing(self, playing):
        self.config.set("background_playing", bool(playing))
        if self.movie:
            self.movie.setPaused(not playing)
        if self.player:
            if playing:
                self.player.play()
            else:
                self.player.pause()

    def _tick(self):
        mode = self.config.get("visual_performance", "balanced")
        if mode == "eco" and int(self.phase * 10) % 2:
            self.phase += 0.02
            return
        speed = max(0.0, min(4.0, float(self.config.get("effect_speed", 100)) / 100.0))
        self.phase += 0.018 * speed
        # Only schedule a repaint when parallax actually moves the image around;
        # otherwise the still frame is already on screen.
        if self._parallax > 0:
            self.update()

    def _refresh_cached_values(self):
        try:
            from ui.theme_engine import PALETTES
            theme = str(self.config.get("theme", "") or "").lower() if self.config else ""
            default_fallback = PALETTES.get(theme, {}).get("bg", "#121214")
            raw_fallback = self.config.get("background_fallback", "") if self.config else ""
            self._fallback = QColor(str(raw_fallback).strip() or default_fallback)
        except Exception:
            self._fallback = QColor("#121214")
        try:
            self._tint = QColor(str(self.config.get("background_tint", "#12080a")))
        except Exception:
            self._tint = QColor(18, 8, 10, 46)
        self._tint.setAlpha(round(_clamp(self.config.get("background_tint_strength", 18), 0, 90, 18) * 2.55))
        self._dim_alpha = round(_clamp(self.config.get("background_dim", 28), 0, 95, 28) * 2.55)
        self._opacity = _clamp(self.config.get("background_opacity", 100), 0, 100, 100) / 100.0
        self._blur = _clamp(self.config.get("background_blur", 0), 0, 30, 0)
        self._parallax = _clamp(self.config.get("background_parallax", 0), 0, 40, 0)
        self._frame_cache = None
        self._frame_cache_key = None
        self._draw_cache = None
        self._draw_cache_key = None

    def _current_image(self):
        image = self.frame_image if not self.frame_image.isNull() else self.source_image
        if image.isNull():
            return image
        if not self._blur:
            return image
        # Cache the blurred frame by id() so we don't rescale every paint.
        key = id(image)
        if self._frame_cache is not None and self._frame_cache_key == key and self._frame_cache.size() == image.size():
            return self._frame_cache
        factor = max(0.08, 1.0 - self._blur / 34.0)
        small = image.scaled(
            max(16, int(image.width() * factor)),
            max(16, int(image.height() * factor)),
            Qt.IgnoreAspectRatio,
            Qt.SmoothTransformation,
        )
        self._frame_cache = small.scaled(image.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._frame_cache_key = key
        return self._frame_cache

    def resizeEvent(self, event):
        # Кадр в кеше подогнан под размер окна — при ресайзе пересобрать.
        self._draw_cache = None
        self._draw_cache_key = None
        super().resizeEvent(event)

    def _scaled_pixmap(self, image, target_size, mode):
        """Готовый под размер окна кадр — из кеша.

        Раньше QImage → QPixmap и гладкое масштабирование выполнялись в
        КАЖДОМ paintEvent. Окно без рамки и полупрозрачное, поэтому
        прокрутка чата заставляет перерисовать фон целиком — на обоях 4K
        это давало десятки миллисекунд на кадр, те самые «лаги».
        Параллакс меняет только точку отрисовки, поэтому кеш переживает
        и его; видеофон даёт новый cacheKey на каждый кадр — там кеш
        честно промахивается, и это правильно.
        """
        key = (image.cacheKey(), target_size.width(), target_size.height(), str(mode))
        if self._draw_cache is not None and self._draw_cache_key == key:
            return self._draw_cache
        if mode == "stretch":
            aspect = Qt.IgnoreAspectRatio
        elif mode == "contain":
            aspect = Qt.KeepAspectRatio
        else:
            aspect = Qt.KeepAspectRatioByExpanding
        pixmap = QPixmap.fromImage(image).scaled(target_size, aspect, Qt.SmoothTransformation)
        self._draw_cache = pixmap
        self._draw_cache_key = key
        return pixmap

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), self._fallback)
        image = self._current_image()
        if not image.isNull():
            mode = self.config.get("background_fit", "cover")
            target = self.rect()
            drawn = self._scaled_pixmap(image, target.size(), mode)
            x = (target.width() - drawn.width()) // 2
            y = (target.height() - drawn.height()) // 2
            if self._parallax:
                x += int(math.sin(self.phase) * self._parallax)
                y += int(math.cos(self.phase * 0.73) * self._parallax * 0.55)
            if self._opacity < 1.0:
                painter.setOpacity(self._opacity)
                painter.drawPixmap(x, y, drawn)
                painter.setOpacity(1.0)
            else:
                painter.drawPixmap(x, y, drawn)
            # Затемнення й відтінок потрібні лише поверх зображення. На порожній
            # заливці вони робили колір теми майже чорним (вимкнений фон).
            if self._dim_alpha:
                painter.fillRect(self.rect(), QColor(0, 0, 0, self._dim_alpha))
            if self._tint.alpha():
                painter.fillRect(self.rect(), self._tint)
