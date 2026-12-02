import asyncio
import difflib
import json
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter
from PyQt6.QtCore import QPoint, QRect, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap

from core_config import (
    AI_PROVIDERS_MAP,
    DictionaryCache,
    detect_script_lang,
    is_already_target_lang,
    is_garbage_ocr_text,
    is_pure_symbols_or_numbers,
    lang_code_for_argos,
    lang_code_for_google,
    lang_title,
    logger,
    split_camel_case_text,
)

# =============================================================================
# СТРУКТУРЫ ДАННЫХ БЛОКОВ И СЛОВ
# =============================================================================

@dataclass
class TranslatedBlock:
    region_id: int
    global_rect: QRect
    original_text: str
    translated_text: str
    machine_text: str = ""
    is_custom: bool = False
    compact: bool = False
    chameleon_bg: Optional[str] = None
    chameleon_fg: Optional[str] = None


@dataclass
class WordItem:
    global_idx: int
    block_idx: int
    region_id: int
    text: str
    local_rect: QRect
    font_size: int


# =============================================================================
# ЗАХВАТ ЭКРАНА, DIFF КАДРОВ, РАЗМЫТИЕ PILLOW И «ХАМЕЛЕОН»
# =============================================================================

def get_virtual_geometry() -> QRect:
    rect = QRect()
    for scr in QGuiApplication.screens():
        rect = rect.united(scr.geometry())
    return rect


def capture_virtual_rect(rect: QRect) -> tuple[np.ndarray, float]:
    screens = QGuiApplication.screens()
    max_dpr = 1.0
    for scr in screens:
        if scr.geometry().intersects(rect):
            max_dpr = max(max_dpr, float(scr.devicePixelRatio()))

    phys_w = max(1, int(round(rect.width() * max_dpr)))
    phys_h = max(1, int(round(rect.height() * max_dpr)))

    canvas = QImage(phys_w, phys_h, QImage.Format.Format_RGB888)
    canvas.fill(QColor(0, 0, 0))
    canvas.setDevicePixelRatio(max_dpr)

    painter = QPainter(canvas)
    for scr in screens:
        inter = rect.intersected(scr.geometry())
        if inter.isEmpty():
            continue
        local_x = inter.x() - scr.geometry().x()
        local_y = inter.y() - scr.geometry().y()
        pm = scr.grabWindow(0, local_x, local_y, inter.width(), inter.height())
        tx = inter.x() - rect.x()
        ty = inter.y() - rect.y()
        painter.drawPixmap(QRect(tx, ty, inter.width(), inter.height()), pm)
    painter.end()

    w, h = canvas.width(), canvas.height()
    bpl = canvas.bytesPerLine()
    ptr = canvas.constBits()
    ptr.setsize(h * bpl)
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, bpl))
    rgb = arr[:, : w * 3].reshape((h, w, 3)).copy()
    return rgb, max_dpr


def capture_virtual_pixmap(rect: QRect) -> QPixmap:
    rgb, dpr = capture_virtual_rect(rect)
    h, w, _ = rgb.shape
    img = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
    img.setDevicePixelRatio(dpr)
    return QPixmap.fromImage(img)


def make_blurred_pixmap(pixmap: QPixmap, radius: int) -> QPixmap:
    """Создаёт управляемо размытый QPixmap (GaussianBlur через Pillow) без утечек памяти."""
    if pixmap.isNull() or radius <= 0:
        return pixmap
    try:
        dpr = float(pixmap.devicePixelRatio()) or 1.0
        qimg = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        w, h = qimg.width(), qimg.height()
        if w <= 1 or h <= 1:
            return pixmap
        bpl = qimg.bytesPerLine()
        ptr = qimg.constBits()
        ptr.setsize(h * bpl)
        arr = (
            np.frombuffer(ptr, dtype=np.uint8)
            .reshape((h, bpl))[:, : w * 4]
            .reshape((h, w, 4))
            .copy()
        )
        pil_img = Image.fromarray(arr, mode="RGBA")
        blurred = pil_img.filter(ImageFilter.GaussianBlur(radius=float(radius) * dpr))
        out_bytes = blurred.tobytes("raw", "RGBA")
        out_qimg = QImage(out_bytes, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        out_qimg.setDevicePixelRatio(dpr)
        return QPixmap.fromImage(out_qimg)
    except Exception as exc:
        logger.debug("Ошибка GaussianBlur: %s", exc)
        return pixmap


def images_differ(
    img1: Optional[np.ndarray], img2: np.ndarray, threshold: float = 1.3
) -> bool:
    if img1 is None or img1.shape != img2.shape:
        return True
    step = 2 if img2.shape[0] > 300 and img2.shape[1] > 300 else 1
    diff = np.abs(
        img1[::step, ::step].astype(np.int16) - img2[::step, ::step].astype(np.int16)
    )
    return float(np.mean(diff)) >= threshold


def sample_block_chameleon_colors(
    rgb_img: np.ndarray, block_global_rect: QRect, origin: QPoint, dpr: float
) -> tuple[str, str]:
    """Замеряет медианный цвет пикселей по периметру блока (<0.5 мс) и подбирает контрастный текст."""
    h_img, w_img, _ = rgb_img.shape
    x1 = int(round((block_global_rect.left() - origin.x()) * dpr))
    y1 = int(round((block_global_rect.top() - origin.y()) * dpr))
    x2 = int(round((block_global_rect.right() + 1 - origin.x()) * dpr))
    y2 = int(round((block_global_rect.bottom() + 1 - origin.y()) * dpr))

    pad = max(2, int(round(3 * dpr)))
    ox1 = max(0, x1 - pad)
    oy1 = max(0, y1 - pad)
    ox2 = min(w_img, x2 + pad)
    oy2 = min(h_img, y2 + pad)

    if ox2 <= ox1 or oy2 <= oy1:
        return "#1E222A", "#FFFFFF"

    samples: list[np.ndarray] = []
    top_end = min(oy2, oy1 + pad)
    bot_start = max(oy1, oy2 - pad)
    if top_end > oy1:
        samples.append(rgb_img[oy1:top_end, ox1:ox2].reshape(-1, 3))
    if oy2 > bot_start:
        samples.append(rgb_img[bot_start:oy2, ox1:ox2].reshape(-1, 3))

    left_end = min(ox2, ox1 + pad)
    right_start = max(ox1, ox2 - pad)
    if left_end > ox1:
        samples.append(rgb_img[oy1:oy2, ox1:left_end].reshape(-1, 3))
    if ox2 > right_start:
        samples.append(rgb_img[oy1:oy2, right_start:ox2].reshape(-1, 3))

    if not samples:
        patch = rgb_img[oy1:oy2, ox1:ox2].reshape(-1, 3)
    else:
        patch = np.concatenate(samples, axis=0)

    if patch.size == 0:
        return "#1E222A", "#FFFFFF"

    med = np.median(patch, axis=0)
    r, g, b = int(med[0]), int(med[1]), int(med[2])
    bg_hex = f"#{r:02X}{g:02X}{b:02X}"
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    fg_hex = "#111418" if luminance > 138.0 else "#FFFFFF"
    return bg_hex, fg_hex


def recompute_blocks_chameleon(
    blocks: list[TranslatedBlock],
    rgb_img: Optional[np.ndarray],
    origin: QPoint,
    dpr: float,
) -> bool:
    """Мгновенно пересчитывает цвета «Хамелеона» из последнего кадра без повторного OCR."""
    if rgb_img is None or not blocks:
        return False
    for blk in blocks:
        bg_hex, fg_hex = sample_block_chameleon_colors(rgb_img, blk.global_rect, origin, dpr)
        blk.chameleon_bg = bg_hex
        blk.chameleon_fg = fg_hex
    return True


def compute_ocr_signature(ocr_items: list[tuple[QRect, str]]) -> str:
    if not ocr_items:
        return ""
    parts = [re.sub(r"\s+", " ", txt.strip().lower()) for _, txt in ocr_items if txt.strip()]
    return "|".join(parts)


def ocr_signatures_similar(prev_sig: str, cur_sig: str, threshold: float = 0.90) -> bool:
    if not prev_sig or not cur_sig:
        return False
    if prev_sig == cur_sig:
        return True
    ratio = difflib.SequenceMatcher(None, prev_sig, cur_sig).ratio()
    return ratio >= threshold


# =============================================================================
# КАСКАДНЫЙ ИИ-ПЕРЕВОДЧИК (OPENAI-COMPATIBLE + ANTHROPIC CLAUDE)
# =============================================================================

class AIKeyCascade:
    """Управляет каскадом ИИ-ключей с cooldown при 429/402/401 и статусной индикацией."""

    def __init__(self):
        self._lock = threading.RLock()
        self._cooldown_until: dict[str, float] = {}
        self._last_error: dict[str, str] = {}
        self._last_used_key_id: str = ""
        self._last_used_index: int = -1
        self._last_fallback_to_classic: bool = False

    def reset_cooldowns(self) -> None:
        with self._lock:
            self._cooldown_until.clear()
            self._last_error.clear()
            self._last_fallback_to_classic = False

    def _set_cooldown(self, key_id: str, seconds: float, reason: str) -> None:
        with self._lock:
            self._cooldown_until[key_id] = time.monotonic() + seconds
            self._last_error[key_id] = reason

    def get_key_status(self, key_item: dict[str, Any]) -> str:
        if not key_item.get("enabled", True):
            return "Отключён"
        kid = str(key_item.get("id", ""))
        now = time.monotonic()
        with self._lock:
            until = self._cooldown_until.get(kid, 0.0)
            err = self._last_error.get(kid, "")
            if until > now:
                rem = int(round(until - now))
                return f"Пауза {rem}с ({err})" if err else f"Пауза {rem}с"
            if err:
                return f"Ошибка: {err}"
        return "Активен"

    def get_indicator_status(self, cfg: dict[str, Any]) -> tuple[str, str]:
        if not cfg.get("ai_enabled", False):
            return "off", "ИИ-перевод выключен (нажми ЛКМ для включения)"

        enabled_keys = [k for k in cfg.get("ai_keys", []) if k.get("enabled", True)]
        if not enabled_keys:
            return (
                "red",
                "ИИ-перевод включён, но нет активных ключей.\n"
                "Работает резервный обычный перевод.",
            )

        now = time.monotonic()
        with self._lock:
            avail_indices: list[int] = []
            lines: list[str] = []
            for idx, k in enumerate(enabled_keys):
                kid = str(k.get("id", ""))
                name = str(k.get("name") or k.get("provider", "AI"))
                model = str(k.get("model", ""))
                until = self._cooldown_until.get(kid, 0.0)
                if until > now:
                    rem = int(round(until - now))
                    reason = self._last_error.get(kid, "пауза")
                    lines.append(f"• #{idx + 1} {name} ({model}): пауза {rem}с [{reason}]")
                else:
                    avail_indices.append(idx)
                    lines.append(f"• #{idx + 1} {name} ({model}): готов")

            details = "\n".join(lines)
            if not avail_indices:
                return (
                    "red",
                    f"Все ИИ-ключи на паузе — работает резервный обычный перевод:\n{details}",
                )
            if avail_indices[0] == 0:
                return (
                    "green",
                    f"ИИ-перевод активен (основной ключ #1):\n{details}",
                )
            return (
                "yellow",
                f"Работает резервный ИИ-ключ #{avail_indices[0] + 1} (основной на паузе):\n{details}",
            )

    @staticmethod
    def _build_prompts(texts: list[str], src: str, tgt: str, context: str) -> tuple[str, str]:
        tgt_name = lang_title(tgt)
        src_hint = "detected automatically" if src == "auto" else lang_title(src)
        ctx_line = f"Context / domain: {context.strip()}." if context.strip() else ""
        system_prompt = (
            f"You are a precise UI and screen text translator. "
            f"Translate each numbered line from {src_hint} into {tgt_name}. "
            f"{ctx_line} "
            f"Rules: preserve the exact marker [#index#] at the start of every line; "
            f"keep translations concise and natural; do not add explanations, notes, or markdown."
        )
        user_prompt = "\n".join(f"[#{i}#] {s}" for i, s in enumerate(texts))
        return system_prompt, user_prompt

    @staticmethod
    def _parse_marked_response(raw_text: str, originals: list[str]) -> Optional[list[str]]:
        if not raw_text:
            return None
        cleaned = raw_text.strip()
        if len(originals) == 1:
            one = re.sub(r"^\[#\s*0\s*#\]\s*", "", cleaned).strip()
            return [one] if one else None

        parsed: dict[int, str] = {}
        for m in re.finditer(r"\[#\s*(\d+)\s*#\]\s*([^\n]*)", cleaned):
            idx = int(m.group(1))
            if 0 <= idx < len(originals):
                parsed[idx] = m.group(2).strip()
        if len(parsed) == len(originals):
            return [parsed[i] or originals[i] for i in range(len(originals))]

        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        if len(lines) == len(originals):
            return [
                re.sub(r"^\[#\s*\d+\s*#\]\s*", "", ln).strip() or originals[i]
                for i, ln in enumerate(lines)
            ]
        return None

    @staticmethod
    def _http_post_json(
        url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float = 15.0
    ) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)

    @classmethod
    def call_single_key(
        cls,
        key_item: dict[str, Any],
        texts: list[str],
        src: str,
        tgt: str,
        context: str,
        timeout: float = 16.0,
    ) -> list[str]:
        pid = str(key_item.get("provider", "custom"))
        preset = AI_PROVIDERS_MAP.get(pid, AI_PROVIDERS_MAP["custom"])
        url = str(key_item.get("base_url") or preset["base_url"]).strip()
        model = str(key_item.get("model") or preset["default_model"]).strip()
        api_key = str(key_item.get("api_key", "")).strip()
        api_type = str(key_item.get("api_type") or preset["api_type"]).strip().lower()

        if pid not in ("ollama", "custom") and not api_key:
            raise RuntimeError("Не указан API-ключ")

        sys_prompt, user_prompt = cls._build_prompts(texts, src, tgt, context)

        if api_type == "anthropic":
            headers = {
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            }
            payload = {
                "model": model,
                "max_tokens": 2048,
                "temperature": 0.1,
                "system": sys_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            data = cls._http_post_json(url, headers, payload, timeout=timeout)
            content_blocks = data.get("content", [])
            raw_out = "".join(
                str(b.get("text", ""))
                for b in content_blocks
                if isinstance(b, dict) and b.get("type") == "text"
            )
        else:
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            if pid == "openrouter":
                headers["HTTP-Referer"] = "https://github.com/ScreenTranslator-Pro"
                headers["X-Title"] = "ScreenTranslator Pro"
            payload = {
                "model": model,
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            data = cls._http_post_json(url, headers, payload, timeout=timeout)
            choices = data.get("choices", [])
            if not choices:
                raise RuntimeError("Пустой ответ от ИИ-сервера")
            raw_out = str(choices[0].get("message", {}).get("content", ""))

        parsed = cls._parse_marked_response(raw_out, texts)
        if parsed is None:
            raise RuntimeError("Не удалось разобрать формат ответа ИИ")
        return parsed

    def translate_cascade(
        self, texts: list[str], src: str, tgt: str, cfg: dict[str, Any]
    ) -> tuple[list[str], str]:
        enabled_keys = [k for k in cfg.get("ai_keys", []) if k.get("enabled", True)]
        if not enabled_keys:
            raise RuntimeError("Нет активных ИИ-ключей")

        context = str(cfg.get("ai_context", ""))
        now = time.monotonic()
        errors: list[str] = []

        for idx, key_item in enumerate(enabled_keys):
            kid = str(key_item.get("id") or f"key_{idx + 1}")
            kname = str(key_item.get("name") or key_item.get("provider", "AI"))
            with self._lock:
                until = self._cooldown_until.get(kid, 0.0)
            if until > now:
                continue

            try:
                out = self.call_single_key(key_item, texts, src, tgt, context, timeout=16.0)
                with self._lock:
                    self._last_error.pop(kid, None)
                    self._last_used_key_id = kid
                    self._last_used_index = idx
                    self._last_fallback_to_classic = False
                label = f"ИИ: {kname}" if idx == 0 else f"ИИ (резерв #{idx + 1}): {kname}"
                return out, label
            except urllib.error.HTTPError as http_err:
                code = int(http_err.code)
                if code == 429:
                    self._set_cooldown(kid, 60.0, "429 лимит")
                elif code == 402:
                    self._set_cooldown(kid, 300.0, "402 баланс")
                elif code in (401, 403):
                    self._set_cooldown(kid, 300.0, f"{code} ключ")
                else:
                    self._set_cooldown(kid, 35.0, f"HTTP {code}")
                errors.append(f"{kname}: HTTP {code}")
                logger.warning("ИИ-ключ %s временно на паузе: HTTP %s", kname, code)
            except Exception as exc:
                msg = str(exc)[:60]
                self._set_cooldown(kid, 25.0, msg)
                errors.append(f"{kname}: {msg}")
                logger.warning("Ошибка ИИ-ключа %s: %s", kname, exc)

        with self._lock:
            self._last_fallback_to_classic = True
        raise RuntimeError("ИИ недоступен (" + "; ".join(errors[:2]) + ")")


# =============================================================================
# ГИБРИДНЫЙ OCR (УСИЛЕННЫЙ WINDOWS OCR + RAPIDOCR) И КАСКАД ПЕРЕВОДЧИКОВ
# =============================================================================

class TranslationEngine:
    def __init__(self, cache: DictionaryCache):
        self.cache = cache
        self.ai_cascade = AIKeyCascade()
        self._rapid_ocr = None
        self._ocr_lock = threading.Lock()
        self._winocr_checked = False
        self._winocr_available = False
        self._winocr_langs: list[str] = []
        self._winocr_error: str = ""
        self._google_cooldown_until: float = 0.0
        self._last_google_req_ts: float = 0.0
        self._check_winocr()

    def _check_winocr(self) -> None:
        if self._winocr_checked:
            return
        self._winocr_checked = True
        try:
            from winrt.windows.media.ocr import OcrEngine

            langs = list(OcrEngine.available_recognizer_languages)
            self._winocr_langs = [l.language_tag.lower() for l in langs]
            self._winocr_available = len(self._winocr_langs) > 0
            if not self._winocr_available:
                self._winocr_error = "В Windows не установлены языковые пакеты OCR"
            logger.info(
                "Windows OCR статус: available=%s, langs=%s",
                self._winocr_available,
                self._winocr_langs,
            )
        except Exception as exc:
            self._winocr_available = False
            self._winocr_langs = []
            self._winocr_error = str(exc)
            logger.warning("Windows OCR недоступен (%s), используется RapidOCR", exc)

    def winocr_available(self) -> bool:
        return self._winocr_available

    def ocr_status_label(self) -> str:
        if self._winocr_available:
            tags = ", ".join(self._winocr_langs[:8])
            return f"Windows OCR доступен ({tags}) + RapidOCR"
        reason = f" ({self._winocr_error[:60]})" if self._winocr_error else ""
        return f"Windows OCR недоступен{reason} → работает RapidOCR"

    def _ensure_rapid_ocr(self):
        if self._rapid_ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._rapid_ocr = RapidOCR()
        return self._rapid_ocr

    def _pick_winocr_tag(
        self, src_lang: str, tgt_lang: str, skip_target: bool
    ) -> Optional[str]:
        """Выбирает профиль WinOCR: при переводе на RU/UK предпочитает ru-профиль (читает и RU, и EN без кракозябр)."""
        if not self._winocr_available:
            return None
        preferred: list[str] = []
        # Критический фикс v3.3: даже если выбран src='en', при tgt='ru' + skip_target берём ru-профиль!
        if tgt_lang in ("ru", "uk") and skip_target and src_lang in ("auto", "en"):
            preferred.extend(["ru", "en"])
        elif src_lang != "auto":
            preferred.append(src_lang.lower())
            if tgt_lang in ("ru", "uk"):
                preferred.append("ru")
        elif tgt_lang in ("ru", "uk"):
            preferred.extend(["ru", "en"])
        else:
            preferred.extend(["en", "ru"])

        for pref in preferred:
            for tag in self._winocr_langs:
                if tag == pref or tag.startswith(pref + "-"):
                    return tag
        return self._winocr_langs[0] if self._winocr_langs else None

    @staticmethod
    def _preprocess_for_winocr(
        rgb_img: np.ndarray, enhance: bool
    ) -> tuple[np.ndarray, float]:
        """Адаптивный апскейл 2x + мягкий автоконтраст для мелких тёмных шрифтов (3ds Max)."""
        if not enhance:
            return rgb_img, 1.0
        h, w, _ = rgb_img.shape
        pixels = h * w
        if pixels > 2_400_000:
            scale = 1.0
        elif pixels > 900_000:
            scale = 1.5
        else:
            scale = 2.0

        pil_img = Image.fromarray(rgb_img, mode="RGB")
        # Для тёмных интерфейсов (3ds Max, IDE, Dark Mode) чуть поднимаем контраст и резкость
        mean_luma = float(np.mean(rgb_img[::4, ::4]))
        if mean_luma < 115.0:
            pil_img = ImageEnhance.Contrast(pil_img).enhance(1.38)
            pil_img = ImageEnhance.Sharpness(pil_img).enhance(1.35)
        elif scale > 1.0:
            pil_img = ImageEnhance.Sharpness(pil_img).enhance(1.15)

        if scale > 1.0:
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            pil_img = pil_img.resize((new_w, new_h), Image.Resampling.BICUBIC)

        return np.asarray(pil_img, dtype=np.uint8), scale

    def _recognize_winocr(
        self,
        rgb_img: np.ndarray,
        origin: QPoint,
        dpr: float,
        src_lang: str,
        tgt_lang: str,
        skip_target: bool,
        enhance: bool,
    ) -> list[tuple[QRect, str]]:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter

        tag = self._pick_winocr_tag(src_lang, tgt_lang, skip_target)
        proc_rgb, scale = self._preprocess_for_winocr(rgb_img, enhance=enhance)
        eff_dpr = dpr * scale

        async def _run() -> list[tuple[QRect, str]]:
            engine = (
                OcrEngine.try_create_from_language(Language(tag))
                if tag
                else OcrEngine.try_create_from_user_profile_languages()
            )
            if engine is None:
                engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                return []

            h, w, _ = proc_rgb.shape
            bgra = np.empty((h, w, 4), dtype=np.uint8)
            bgra[:, :, 0] = proc_rgb[:, :, 2]
            bgra[:, :, 1] = proc_rgb[:, :, 1]
            bgra[:, :, 2] = proc_rgb[:, :, 0]
            bgra[:, :, 3] = 255

            writer = DataWriter()
            writer.write_bytes(bgra.tobytes())
            buf = writer.detach_buffer()
            bmp = SoftwareBitmap.create_copy_from_buffer(
                buf, BitmapPixelFormat.BGRA8, w, h
            )
            res = await engine.recognize_async(bmp)

            out: list[tuple[QRect, str]] = []
            for line in res.lines:
                words = list(line.words)
                if not words:
                    continue

                cur_words: list[str] = []
                cur_rect: Optional[QRect] = None

                def flush() -> None:
                    nonlocal cur_words, cur_rect
                    if cur_words and cur_rect is not None:
                        seg_text = " ".join(cur_words).strip()
                        if (
                            seg_text
                            and not is_garbage_ocr_text(seg_text)
                            and (not skip_target or not is_already_target_lang(seg_text, tgt_lang))
                        ):
                            out.append((cur_rect, seg_text))
                    cur_words = []
                    cur_rect = None

                for wd in words:
                    wtxt = str(wd.text).strip()
                    if not wtxt:
                        continue
                    br = wd.bounding_rect
                    wr = QRect(
                        int(round(br.x / eff_dpr)) + origin.x(),
                        int(round(br.y / eff_dpr)) + origin.y(),
                        max(8, int(round(br.width / eff_dpr))),
                        max(12, int(round(br.height / eff_dpr))),
                    )
                    if (
                        skip_target
                        and is_already_target_lang(wtxt, tgt_lang)
                        and not is_pure_symbols_or_numbers(wtxt)
                    ):
                        flush()
                        continue

                    if cur_rect is not None and (wr.left() - cur_rect.right()) > max(
                        18, int(wr.height() * 1.45)
                    ):
                        flush()
                    cur_words.append(wtxt)
                    cur_rect = wr if cur_rect is None else cur_rect.united(wr)
                flush()
            return out

        return asyncio.run(_run())

    def _recognize_rapid(
        self,
        rgb_img: np.ndarray,
        origin: QPoint,
        dpr: float,
        tgt_lang: str,
        skip_target: bool,
    ) -> list[tuple[QRect, str]]:
        ocr = self._ensure_rapid_ocr()
        bgr_img = rgb_img[:, :, ::-1].copy()
        result, _ = ocr(bgr_img)
        if not result:
            return []
        items: list[tuple[QRect, str]] = []
        for entry in result:
            try:
                box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
            except Exception:
                continue
            if not text or score < 0.45:
                continue
            if is_garbage_ocr_text(text):
                continue
            if skip_target and is_already_target_lang(text, tgt_lang):
                continue
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            x = int(round(min(xs) / dpr)) + origin.x()
            y = int(round(min(ys) / dpr)) + origin.y()
            w = max(12, int(round((max(xs) - min(xs)) / dpr)))
            h = max(14, int(round((max(ys) - min(ys)) / dpr)))
            items.append((QRect(x, y, w, h), text))
        return items

    def recognize(
        self, rgb_img: np.ndarray, origin: QPoint, dpr: float, cfg: dict[str, Any]
    ) -> tuple[list[tuple[QRect, str]], str]:
        src = str(cfg.get("source_lang", "auto"))
        tgt = str(cfg.get("target_lang", "ru"))
        ocr_mode = str(cfg.get("ocr_mode", "auto"))
        skip_target = bool(cfg.get("skip_target_lang", True))
        enhance = bool(cfg.get("winocr_enhance", True))
        is_cjk = src in ("zh", "ja", "ko")

        with self._ocr_lock:
            if ocr_mode == "rapidocr" or (ocr_mode == "auto" and is_cjk):
                return self._recognize_rapid(rgb_img, origin, dpr, tgt, skip_target), "RapidOCR"

            if self._winocr_available and ocr_mode in ("auto", "winocr"):
                try:
                    items = self._recognize_winocr(
                        rgb_img, origin, dpr, src, tgt, skip_target, enhance
                    )
                    if items or ocr_mode == "winocr":
                        return items, "WinOCR"
                    return (
                        self._recognize_rapid(rgb_img, origin, dpr, tgt, skip_target),
                        "RapidOCR",
                    )
                except Exception as exc:
                    logger.warning("Ошибка WinOCR: %s", exc)
                    if ocr_mode == "winocr":
                        raise
            return self._recognize_rapid(rgb_img, origin, dpr, tgt, skip_target), "RapidOCR"

    # ---------------- Онлайн-переводчики: Google (безопасные пакеты) + MyMemory ----------------

    def _throttle_google(self) -> None:
        now = time.monotonic()
        wait = 0.36 - (now - self._last_google_req_ts)
        if wait > 0:
            time.sleep(wait)
        self._last_google_req_ts = time.monotonic()

    def _translate_google_chunked(
        self, texts: list[str], src: str, tgt: str, timeout: float = 7.0
    ) -> list[str]:
        now = time.monotonic()
        if now < self._google_cooldown_until:
            rem = int(self._google_cooldown_until - now)
            raise RuntimeError(f"Google на паузе ({rem}с после лимита)")

        from deep_translator import GoogleTranslator

        g_src = lang_code_for_google(src)
        g_tgt = lang_code_for_google(tgt)

        chunks: list[list[str]] = []
        cur_chunk: list[str] = []
        cur_len = 0
        for t in texts:
            clean = re.sub(r"\s+", " ", t.replace("\n", " ")).strip()
            if cur_chunk and (cur_len + len(clean) + 12 > 2600 or len(cur_chunk) >= 35):
                chunks.append(cur_chunk)
                cur_chunk = []
                cur_len = 0
            cur_chunk.append(clean)
            cur_len += len(clean) + 12
        if cur_chunk:
            chunks.append(cur_chunk)

        results: list[str] = []

        def translate_chunk(ch: list[str]) -> list[str]:
            self._throttle_google()
            if len(ch) == 1:
                r = GoogleTranslator(source=g_src, target=g_tgt).translate(ch[0])
                return [r if r else ch[0]]

            # Попытка 1: чистые переносы строк (1 запрос на весь блок, без ломки редких символов)
            joined = "\n".join(ch)
            tr = GoogleTranslator(source=g_src, target=g_tgt).translate(joined)
            if tr:
                lines = [ln.strip() for ln in tr.splitlines() if ln.strip()]
                if len(lines) == len(ch):
                    return lines

            # Попытка 2: ASCII-маркеры [#i#]
            self._throttle_google()
            marked = "\n".join(f"[#{i}#] {s}" for i, s in enumerate(ch))
            tr2 = GoogleTranslator(source=g_src, target=g_tgt).translate(marked)
            if tr2:
                parsed: dict[int, str] = {}
                for m in re.finditer(r"\[#\s*(\d+)\s*#\]\s*([^\n]*)", tr2):
                    idx = int(m.group(1))
                    if 0 <= idx < len(ch):
                        parsed[idx] = m.group(2).strip()
                if len(parsed) == len(ch):
                    return [parsed[i] or ch[i] for i in range(len(ch))]

            # Попытка 3: мини-группы по 6 строк со строгим троттлингом (без превышения 5 req/sec)
            fallback_out: list[str] = []
            for start in range(0, len(ch), 6):
                sub = ch[start : start + 6]
                self._throttle_google()
                sub_tr = GoogleTranslator(source=g_src, target=g_tgt).translate("\n".join(sub))
                sub_lines = [ln.strip() for ln in (sub_tr or "").splitlines() if ln.strip()]
                if len(sub_lines) == len(sub):
                    fallback_out.extend(sub_lines)
                else:
                    fallback_out.extend(
                        sub_lines[i] if i < len(sub_lines) else sub[i]
                        for i in range(len(sub))
                    )
            return fallback_out

        try:
            with ThreadPoolExecutor(max_workers=1) as ex:
                for ch in chunks:
                    fut = ex.submit(translate_chunk, ch)
                    results.extend(fut.result(timeout=timeout))
            return results
        except Exception as exc:
            low = str(exc).lower()
            if "too many requests" in low or "429" in low:
                self._google_cooldown_until = time.monotonic() + 45.0
                logger.warning("Google Translate вернул лимит запросов — пауза 45с, переход на резерв.")
            raise

    def _translate_mymemory_chunked(
        self, texts: list[str], src: str, tgt: str, timeout: float = 6.0
    ) -> list[str]:
        """Бесплатный резервный онлайн-переводчик MyMemory (срабатывает при паузе Google)."""
        m_tgt = lang_code_for_google(tgt)
        ctx = ssl.create_default_context()

        # Группируем по языку и по лимиту 420 символов на запрос MyMemory
        out: list[str] = list(texts)
        batches: list[tuple[str, list[int], list[str]]] = []
        cur_src = ""
        cur_idx: list[int] = []
        cur_txts: list[str] = []
        cur_len = 0

        for idx, raw_t in enumerate(texts):
            clean = re.sub(r"\s+", " ", raw_t.replace("\n", " ")).strip()
            d_src = detect_script_lang(clean) if src == "auto" else src
            m_src = lang_code_for_google(d_src)
            if m_src == m_tgt:
                continue
            if (
                cur_txts
                and (m_src != cur_src or cur_len + len(clean) + 4 > 420 or len(cur_txts) >= 8)
            ):
                batches.append((cur_src, cur_idx, cur_txts))
                cur_idx, cur_txts, cur_len = [], [], 0
            cur_src = m_src
            cur_idx.append(idx)
            cur_txts.append(clean)
            cur_len += len(clean) + 4
        if cur_txts:
            batches.append((cur_src, cur_idx, cur_txts))

        for m_src, idxs, sub_txts in batches:
            query = "\n".join(sub_txts)
            params = urllib.parse.urlencode({"q": query, "langpair": f"{m_src}|{m_tgt}"})
            url = f"https://api.mymemory.translated.net/get?{params}"
            req = urllib.request.Request(
                url, headers={"User-Agent": "ScreenTranslatorPro/3.3"}
            )
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            status = int(data.get("responseStatus", 0))
            tr_text = str(data.get("responseData", {}).get("translatedText", "")).strip()
            if status != 200 or not tr_text or "MYMEMORY WARNING" in tr_text.upper():
                raise RuntimeError(f"MyMemory HTTP/status={status}")

            lines = [ln.strip() for ln in tr_text.splitlines() if ln.strip()]
            if len(lines) == len(sub_txts):
                for idx_i, tr_ln in zip(idxs, lines):
                    out[idx_i] = tr_ln
            elif len(sub_txts) == 1:
                out[idxs[0]] = tr_text
            else:
                for pos, idx_i in enumerate(idxs):
                    out[idx_i] = lines[pos] if pos < len(lines) else sub_txts[pos]
            time.sleep(0.12)

        return out

    def _translate_offline_single(self, text: str, src: str, tgt: str) -> str:
        import argostranslate.translate as at

        a_tgt = lang_code_for_argos(tgt)
        a_src = detect_script_lang(text) if src == "auto" else lang_code_for_argos(src)
        if a_src == a_tgt:
            return text

        installed = at.get_installed_languages()
        lang_map = {lang.code: lang for lang in installed}
        if a_src not in lang_map or a_tgt not in lang_map:
            raise RuntimeError(f"Нет офлайн-пакета для {a_src.upper()} → {a_tgt.upper()}")

        direct = lang_map[a_src].get_translation(lang_map[a_tgt])
        if direct is not None:
            return direct.translate(text)

        if a_src != "en" and a_tgt != "en" and "en" in lang_map:
            t1 = lang_map[a_src].get_translation(lang_map["en"])
            t2 = lang_map["en"].get_translation(lang_map[a_tgt])
            if t1 is not None and t2 is not None:
                return t2.translate(t1.translate(text))

        raise RuntimeError(f"Не установлены пакеты для связки {a_src.upper()} → {a_tgt.upper()}")

    def _translate_classic(
        self, texts: list[str], src: str, tgt: str, mode: str
    ) -> tuple[list[str], str]:
        if mode == "offline":
            return [self._translate_offline_single(t, src, tgt) for t in texts], "Офлайн"

        # Онлайн-каскад: Google → MyMemory (резерв)
        try:
            return self._translate_google_chunked(texts, src, tgt, timeout=7.5), "Онлайн (Google)"
        except Exception as g_err:
            logger.info("Google недоступен (%s), пробуем резерв MyMemory...", g_err)
            try:
                return (
                    self._translate_mymemory_chunked(texts, src, tgt, timeout=6.5),
                    "Онлайн (MyMemory)",
                )
            except Exception as mm_err:
                if mode == "online":
                    raise RuntimeError(f"Онлайн недоступен: Google ({g_err}); MyMemory ({mm_err})")
                logger.info("MyMemory недоступен (%s), переход на офлайн Argos...", mm_err)
                try:
                    return (
                        [self._translate_offline_single(t, src, tgt) for t in texts],
                        "Офлайн (Авто-резерв)",
                    )
                except Exception as off_err:
                    raise RuntimeError(
                        f"Онлайн недоступен ({g_err}), офлайн-пакеты не готовы ({off_err})"
                    )

    def translate_texts(
        self, texts: list[str], cfg: dict[str, Any]
    ) -> tuple[list[tuple[str, bool, str]], str, int]:
        if not texts:
            return [], "Нет текста", 0

        src = str(cfg.get("source_lang", "auto"))
        tgt = str(cfg.get("target_lang", "ru"))
        mode = str(cfg.get("engine_mode", "auto"))
        use_camel = bool(cfg.get("split_camel_case", True))
        use_ai = bool(cfg.get("ai_enabled", False))

        final_out: list[Optional[tuple[str, bool, str]]] = [None] * len(texts)
        missing_indices: list[int] = []
        missing_originals: list[str] = []
        missing_for_translator: list[str] = []
        cache_hits = 0

        for idx, orig in enumerate(texts):
            cached = self.cache.get(orig, src, tgt)
            if cached is not None:
                final_out[idx] = cached
                cache_hits += 1
            else:
                missing_indices.append(idx)
                missing_originals.append(orig)
                prepared = split_camel_case_text(orig) if use_camel else orig
                missing_for_translator.append(prepared)

        if not missing_originals:
            return [x or ("", False, "") for x in final_out], "Словарь-кэш (мгновенно)", cache_hits

        used_mode = ""
        translated_missing: list[str]
        if use_ai:
            try:
                translated_missing, used_mode = self.ai_cascade.translate_cascade(
                    missing_for_translator, src, tgt, cfg
                )
            except Exception as ai_err:
                logger.info("Каскад ИИ откатился на резервный переводчик: %s", ai_err)
                translated_missing, classic_label = self._translate_classic(
                    missing_for_translator, src, tgt, mode
                )
                used_mode = f"{classic_label} [резерв после ИИ]"
        else:
            translated_missing, used_mode = self._translate_classic(
                missing_for_translator, src, tgt, mode
            )

        new_pairs: list[tuple[str, str]] = []
        for idx, orig, tr in zip(missing_indices, missing_originals, translated_missing):
            tr_clean = (tr or orig).strip()
            final_out[idx] = (tr_clean, False, tr_clean)
            new_pairs.append((orig, tr_clean))
        self.cache.put_many(new_pairs, src, tgt)

        return [x or ("", False, "") for x in final_out], used_mode, cache_hits


# =============================================================================
# ФОНОВЫЕ ПОТОКИ QThread (OCR+ПЕРЕВОД, ТЕСТ ИИ-КЛЮЧА, УСТАНОВКА ARGOS)
# =============================================================================

class TranslateWorker(QThread):
    finished_ok = pyqtSignal(int, int, list, str, str, bool)
    finished_err = pyqtSignal(int, int, str)

    def __init__(
        self,
        region_id: int,
        scan_version: int,
        engine: TranslationEngine,
        rgb_img: np.ndarray,
        origin: QPoint,
        dpr: float,
        cfg: dict[str, Any],
        compact: bool,
        prev_ocr_signature: str = "",
    ):
        super().__init__()
        self.region_id = region_id
        self.scan_version = scan_version
        self.engine = engine
        self.rgb_img = rgb_img
        self.origin = origin
        self.dpr = dpr
        self.cfg = dict(cfg)
        self.compact = compact
        self.prev_ocr_signature = prev_ocr_signature

    def run(self) -> None:
        try:
            ocr_items, ocr_name = self.engine.recognize(
                self.rgb_img, self.origin, self.dpr, self.cfg
            )
            cur_sig = compute_ocr_signature(ocr_items)

            threshold = float(self.cfg.get("anti_flicker_threshold", 0.90))
            if self.prev_ocr_signature and ocr_signatures_similar(
                self.prev_ocr_signature, cur_sig, threshold
            ):
                self.finished_ok.emit(
                    self.region_id,
                    self.scan_version,
                    [],
                    f"Без изменений ({ocr_name})",
                    cur_sig,
                    True,
                )
                return

            if not ocr_items:
                self.finished_ok.emit(
                    self.region_id,
                    self.scan_version,
                    [],
                    f"Текст не найден ({ocr_name})",
                    "",
                    False,
                )
                return

            texts = [t for _, t in ocr_items]
            translated_tuples, used_mode, hits = self.engine.translate_texts(texts, self.cfg)

            # Всегда замеряем цвета «Хамелеона» (<0.5 мс на кадр), чтобы галочка срабатывала мгновенно!
            blocks: list[TranslatedBlock] = []
            for (rect, orig), (tr_text, is_cust, mach_text) in zip(ocr_items, translated_tuples):
                ch_bg, ch_fg = sample_block_chameleon_colors(
                    self.rgb_img, rect, self.origin, self.dpr
                )
                blocks.append(
                    TranslatedBlock(
                        region_id=self.region_id,
                        global_rect=rect,
                        original_text=orig,
                        translated_text=tr_text,
                        machine_text=mach_text or tr_text,
                        is_custom=is_cust,
                        compact=self.compact,
                        chameleon_bg=ch_bg,
                        chameleon_fg=ch_fg,
                    )
                )

            cache_note = f", из кэша: {hits}" if hits > 0 else ""
            self.finished_ok.emit(
                self.region_id,
                self.scan_version,
                blocks,
                f"{used_mode} • {ocr_name}{cache_note}",
                cur_sig,
                False,
            )
        except Exception as exc:
            logger.error("Ошибка TranslateWorker (region=%s): %s", self.region_id, exc)
            self.finished_err.emit(self.region_id, self.scan_version, str(exc))


class AITestKeyWorker(QThread):
    test_done = pyqtSignal(str, bool, str)

    def __init__(self, key_item: dict[str, Any], target_lang: str = "ru"):
        super().__init__()
        self.key_item = dict(key_item)
        self.target_lang = target_lang

    def run(self) -> None:
        kid = str(self.key_item.get("id", ""))
        try:
            t0 = time.monotonic()
            res = AIKeyCascade.call_single_key(
                self.key_item,
                ["Hello world"],
                "en",
                self.target_lang,
                "Test connection",
                timeout=12.0,
            )
            dt_ms = int((time.monotonic() - t0) * 1000)
            self.test_done.emit(kid, True, f"Успешно ({dt_ms} мс): «{res[0]}»")
        except urllib.error.HTTPError as he:
            self.test_done.emit(kid, False, f"Ошибка HTTP {he.code}: {he.reason}")
        except Exception as exc:
            self.test_done.emit(kid, False, f"Ошибка: {exc}")


class OfflineInstallerWorker(QThread):
    progress = pyqtSignal(int, str)
    finished_all = pyqtSignal(bool, str)

    def __init__(self, pairs: list[tuple[str, str]]):
        super().__init__()
        self.pairs = list(pairs)

    def run(self) -> None:
        try:
            self.progress.emit(5, "Проверка офлайн-движка Argos Translate...")
            try:
                import argostranslate.package as ap
            except ImportError:
                if getattr(sys, "frozen", False):
                    self.finished_all.emit(
                        False,
                        "Офлайн-движок не включён в сборку EXE. Установите argostranslate перед сборкой.",
                    )
                    return
                self.progress.emit(12, "Установка argostranslate (1–2 минуты)...")
                proc = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "argostranslate"],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode != 0:
                    self.finished_all.emit(
                        False, f"Ошибка установки argostranslate:\n{proc.stderr[-300:]}"
                    )
                    return
                import argostranslate.package as ap

            self.progress.emit(25, "Загрузка каталога языковых пакетов...")
            ap.update_package_index()
            available = ap.get_available_packages()
            installed = {(p.from_code, p.to_code) for p in ap.get_installed_packages()}

            def find_pkg(f_code: str, t_code: str):
                for p in available:
                    if p.from_code == f_code and p.to_code == t_code:
                        return p
                return None

            to_install = []
            seen: set[tuple[str, str]] = set()
            for src, tgt in self.pairs:
                direct = find_pkg(src, tgt)
                if direct is not None:
                    needed = [(src, tgt, direct)]
                else:
                    needed = []
                    p1 = find_pkg(src, "en")
                    p2 = find_pkg("en", tgt)
                    if p1:
                        needed.append((src, "en", p1))
                    if p2:
                        needed.append(("en", tgt, p2))
                for fc, tc, pkg in needed:
                    if (fc, tc) not in installed and (fc, tc) not in seen:
                        seen.add((fc, tc))
                        to_install.append(pkg)

            if not to_install:
                self.progress.emit(100, "Все выбранные пакеты уже установлены!")
                self.finished_all.emit(
                    True, "Выбранные офлайн-пакеты уже установлены и готовы к работе."
                )
                return

            total = len(to_install)
            for idx, pkg in enumerate(to_install, start=1):
                pct_base = 30 + int((idx - 1) / total * 65)
                self.progress.emit(
                    pct_base,
                    f"Скачивание {pkg.from_code.upper()} → {pkg.to_code.upper()} ({idx}/{total})...",
                )
                path = pkg.download()
                self.progress.emit(
                    pct_base + int(30 / total),
                    f"Установка {pkg.from_code.upper()} → {pkg.to_code.upper()}...",
                )
                ap.install_from_path(path)

            self.progress.emit(100, "Готово! Офлайн-перевод активирован.")
            self.finished_all.emit(True, f"Успешно установлено пакетов: {total}.")
        except Exception as exc:
            logger.error("Ошибка OfflineInstallerWorker: %s", exc)
            self.finished_all.emit(False, f"Ошибка загрузки пакетов: {exc}")