import copy
import json
import logging
import os
import re
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from typing import Any, Optional

# =============================================================================
# БАЗОВЫЕ КОНСТАНТЫ, ПУТИ И ЛОГИРОВАНИЕ
# =============================================================================

APP_VERSION = "v3.3"
APP_NAME = f"ScreenTranslator Pro {APP_VERSION}"
APP_AUTHOR = "Chepizhko Kirill"

BASE_DIR = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DICT_CACHE_PATH = os.path.join(BASE_DIR, "dictionary_cache.json")
PROFILES_PATH = os.path.join(BASE_DIR, "profiles.json")
SCREENSHOTS_DIR = os.path.join(BASE_DIR, "Screenshots")
LOG_PATH = os.path.join(BASE_DIR, "screentranslator.log")

logger = logging.getLogger("ScreenTranslator")


class _NullStream:
    """Безопасная заглушка потоков stdout/stderr в режиме --windowed / pythonw."""

    def write(self, _data: str) -> int:
        return 0

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def setup_logging() -> logging.Logger:
    """Настраивает файловое логирование, защиту от None stdout/stderr и excepthook."""
    if sys.stdout is None:
        sys.stdout = _NullStream()  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = _NullStream()  # type: ignore[assignment]

    if not logger.handlers:
        logger.setLevel(logging.INFO)
        try:
            handler = RotatingFileHandler(
                LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
            )
            formatter = logging.Formatter(
                "%(asctime)s [%(levelname)s] %(threadName)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)
        except Exception:
            logger.addHandler(logging.NullHandler())

    def _sys_excepthook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        tb_str = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        logger.critical("Необработанное исключение:\n%s", tb_str)

    def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
        tb_str = "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        )
        logger.critical("Исключение в потоке %s:\n%s", args.thread, tb_str)

    sys.excepthook = _sys_excepthook
    threading.excepthook = _thread_excepthook
    return logger


# =============================================================================
# КОНТАКТЫ И РЕКВИЗИТЫ АВТОРА (ЕДИНЫЙ СЛОВАРЬ-КОНСТАНТА)
# =============================================================================

AUTHOR_SUPPORT_DATA: dict[str, Any] = {
    "author": APP_AUTHOR,
    "version": APP_VERSION,
    "contacts": [
        ("Email", "chepizhko.kirill@example.com"),
        ("Telegram / GitHub", "@chepizhko_kirill"),
    ],
    "fiat": [
        ("Банковская карта", "0000 0000 0000 0000"),
        ("СБП", "+7 (000) 000-00-00"),
        ("ЮMoney", "4100 1000 0000 000"),
        ("Boosty", "https://boosty.to/chepizhko_kirill"),
    ],
    "crypto": [
        ("USDT TRC-20", "T111111111111111111111111111111111"),
        ("TON", "UQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"),
        ("BTC", "bc1q00000000000000000000000000000000000000"),
    ],
}


# =============================================================================
# ЯЗЫКИ, ИНТЕРВАЛЫ, КОНСТРУКТОР ПАНЕЛИ И ИИ-ПРЕСЕТЫ
# =============================================================================

LANGUAGES: list[tuple[str, str, str, str]] = [
    ("auto", "Автоопределение", "auto", "auto"),
    ("en", "Английский (EN)", "en", "en"),
    ("zh", "Китайский (ZH)", "zh-CN", "zh"),
    ("de", "Немецкий (DE)", "de", "de"),
    ("ru", "Русский (RU)", "ru", "ru"),
    ("ja", "Японский (JA)", "ja", "ja"),
    ("ko", "Корейский (KO)", "ko", "ko"),
    ("fr", "Французский (FR)", "fr", "fr"),
    ("es", "Испанский (ES)", "es", "es"),
    ("pl", "Польский (PL)", "pl", "pl"),
    ("uk", "Украинский (UK)", "uk", "uk"),
]

OFFLINE_PACK_OPTIONS: list[tuple[str, str, str]] = [
    ("en", "ru", "Английский → Русский (EN → RU)"),
    ("zh", "ru", "Китайский → Русский (ZH → RU)"),
    ("de", "ru", "Немецкий → Русский (DE → RU)"),
    ("ja", "ru", "Японский → Русский (JA → RU)"),
    ("fr", "ru", "Французский → Русский (FR → RU)"),
    ("es", "ru", "Испанский → Русский (ES → RU)"),
    ("ru", "en", "Русский → Английский (RU → EN)"),
]

MODIFIER_OPTIONS: list[tuple[str, str]] = [
    ("ctrl", "Ctrl"),
    ("shift", "Shift"),
    ("alt", "Alt"),
    ("ctrl+shift", "Ctrl + Shift"),
    ("ctrl+alt", "Ctrl + Alt"),
    ("shift+alt", "Shift + Alt"),
]

INTERVAL_STEPS: list[float] = [0.15, 0.2, 0.3, 0.5, 0.7] + [float(i) for i in range(1, 61)]


def clamp_interval(val: float) -> float:
    try:
        fval = float(val)
    except (TypeError, ValueError):
        fval = 3.0
    if fval <= INTERVAL_STEPS[0]:
        return INTERVAL_STEPS[0]
    if fval >= INTERVAL_STEPS[-1]:
        return INTERVAL_STEPS[-1]
    return min(INTERVAL_STEPS, key=lambda x: abs(x - fval))


def step_interval(current: float, delta: int) -> float:
    cur = clamp_interval(current)
    idx = INTERVAL_STEPS.index(cur)
    new_idx = max(0, min(len(INTERVAL_STEPS) - 1, idx + delta))
    return INTERVAL_STEPS[new_idx]


def format_interval(val: float) -> str:
    v = clamp_interval(val)
    if v < 1.0:
        return f"{v:.2f}с".rstrip("0").rstrip(".") if v != 0.15 else "0.15с"
    return f"{int(round(v))}с"


TOOLBAR_ROW_BREAK = "__ROW_BREAK__"

TOOLBAR_BUTTONS_META: dict[str, dict[str, str]] = {
    "auto": {
        "title": "Автообновление и интервал (− / +)",
        "icon": "timer",
        "hotkey_key": "hotkey_autorefresh",
    },
    "compact": {
        "title": "Компактный шрифт (Aa)",
        "icon": "compact",
        "hotkey_key": "hotkey_compact",
    },
    "font_step": {
        "title": "Размер шрифта (A− / A+)",
        "icon": "font_plus",
        "hotkey_key": "",
    },
    "eye": {
        "title": "До / После (скрыть перевод)",
        "icon": "eye",
        "hotkey_key": "hotkey_toggle_hide",
    },
    "freeze": {
        "title": "Заморозка / Стикер-заметка",
        "icon": "freeze",
        "hotkey_key": "hotkey_freeze",
    },
    "pin_win": {
        "title": "Привязка области к окну",
        "icon": "pin_win",
        "hotkey_key": "hotkey_pin_window",
    },
    "shot": {
        "title": "Скриншот области с переводом",
        "icon": "shot",
        "hotkey_key": "hotkey_screenshot",
    },
    "copy_all": {
        "title": "Копировать весь текст области",
        "icon": "copy_all",
        "hotkey_key": "hotkey_copy_all",
    },
    "ai": {
        "title": "Переключатель ИИ-перевода + статус",
        "icon": "ai",
        "hotkey_key": "hotkey_ai_toggle",
    },
    "refresh": {
        "title": "Обновить перевод сейчас",
        "icon": "refresh",
        "hotkey_key": "hotkey_refresh",
    },
    "add": {
        "title": "Добавить ещё одну область",
        "icon": "add",
        "hotkey_key": "hotkey_add_region",
    },
    "close": {
        "title": "Закрыть эту область",
        "icon": "close",
        "hotkey_key": "",
    },
}

DEFAULT_TOOLBAR_LAYOUT: list[str] = [
    "auto",
    "compact",
    "font_step",
    "eye",
    "freeze",
    "pin_win",
    TOOLBAR_ROW_BREAK,
    "shot",
    "copy_all",
    "ai",
    "refresh",
    "add",
    "close",
]

AI_PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "gemini",
        "name": "Google Gemini",
        "tier": "Бесплатный тариф",
        "is_free": True,
        "api_type": "openai",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "default_model": "gemini-2.0-flash",
        "key_url": "https://aistudio.google.com/apikey",
        "guide": (
            "1. Открой Google AI Studio (aistudio.google.com) и войди в Google-аккаунт.\n"
            "2. Нажми кнопку «Get API key» → «Create API key».\n"
            "3. Скопируй ключ (начинается на AIza...) и вставь в поле ниже (карта не требуется)."
        ),
    },
    {
        "id": "groq",
        "name": "Groq",
        "tier": "Бесплатный тариф, без карты",
        "is_free": True,
        "api_type": "openai",
        "base_url": "https://api.groq.com/openai/v1/chat/completions",
        "default_model": "llama-3.3-70b-versatile",
        "key_url": "https://console.groq.com/keys",
        "guide": (
            "1. Зарегистрируйся на console.groq.com (через Google или Email, карта не нужна).\n"
            "2. Перейди в раздел «API Keys» и нажми «Create API Key».\n"
            "3. Скопируй ключ (начинается на gsk_...) и добавь его в каскад."
        ),
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "tier": "Есть бесплатные модели",
        "is_free": True,
        "api_type": "openai",
        "base_url": "https://openrouter.ai/api/v1/chat/completions",
        "default_model": "google/gemini-2.0-flash-exp:free",
        "key_url": "https://openrouter.ai/keys",
        "guide": (
            "1. Войди на openrouter.ai через Google или GitHub.\n"
            "2. В меню профиля открой «Keys» → «Create Key».\n"
            "3. Выбирай модели с окончанием :free — они работают без пополнения баланса."
        ),
    },
    {
        "id": "openai",
        "name": "OpenAI (GPT)",
        "tier": "Платный",
        "is_free": False,
        "api_type": "openai",
        "base_url": "https://api.openai.com/v1/chat/completions",
        "default_model": "gpt-4o-mini",
        "key_url": "https://platform.openai.com/api-keys",
        "guide": (
            "1. Авторизуйся на platform.openai.com и пополни баланс API.\n"
            "2. В разделе «API keys» создай новый секретный ключ.\n"
            "3. Вставь ключ сюда. Для быстрого и дешёвого перевода подойдёт gpt-4o-mini."
        ),
    },
    {
        "id": "anthropic",
        "name": "Anthropic (Claude)",
        "tier": "Платный",
        "is_free": False,
        "api_type": "anthropic",
        "base_url": "https://api.anthropic.com/v1/messages",
        "default_model": "claude-3-5-haiku-latest",
        "key_url": "https://console.anthropic.com/settings/keys",
        "guide": (
            "1. Открой console.anthropic.com и пополни API-кредиты.\n"
            "2. В разделе «API Keys» создай ключ.\n"
            "3. Вставь ключ сюда — клиент автоматически использует родной формат Anthropic API."
        ),
    },
    {
        "id": "xai",
        "name": "xAI (Grok)",
        "tier": "Платный",
        "is_free": False,
        "api_type": "openai",
        "base_url": "https://api.x.ai/v1/chat/completions",
        "default_model": "grok-2-latest",
        "key_url": "https://console.x.ai/",
        "guide": (
            "1. Авторизуйся в console.x.ai.\n"
            "2. Создай API-ключ в разделе «API Keys».\n"
            "3. Вставь ключ в поле ниже."
        ),
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "tier": "Платный",
        "is_free": False,
        "api_type": "openai",
        "base_url": "https://api.deepseek.com/chat/completions",
        "default_model": "deepseek-chat",
        "key_url": "https://platform.deepseek.com/api_keys",
        "guide": (
            "1. Открой platform.deepseek.com и пополни баланс.\n"
            "2. В разделе «API keys» создай новый ключ.\n"
            "3. Вставь ключ в поле ниже (модель deepseek-chat)."
        ),
    },
    {
        "id": "ollama",
        "name": "Ollama / LM Studio",
        "tier": "Локально на ПК, бесплатно",
        "is_free": True,
        "api_type": "openai",
        "base_url": "http://localhost:11434/v1/chat/completions",
        "default_model": "qwen2.5:7b",
        "key_url": "https://ollama.com/",
        "guide": (
            "1. Установи Ollama (ollama.com) или LM Studio и скачай модель (например, qwen2.5:7b).\n"
            "2. Запусти локальный сервер (порт 11434 для Ollama, 1234 для LM Studio).\n"
            "3. Поле API-ключ можно оставить пустым или написать ollama."
        ),
    },
    {
        "id": "custom",
        "name": "Свой сервер (Custom OpenAI API)",
        "tier": "Произвольный OpenAI-совместимый URL",
        "is_free": True,
        "api_type": "openai",
        "base_url": "http://localhost:8000/v1/chat/completions",
        "default_model": "default",
        "key_url": "",
        "guide": (
            "1. Укажи полный URL эндпоинта /v1/chat/completions твоего сервера.\n"
            "2. Введи имя модели и (если требуется) API-ключ.\n"
            "3. Нажми «Проверить ключ» для проверки соединения."
        ),
    },
]

AI_PROVIDERS_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in AI_PROVIDERS}


# =============================================================================
# КОНФИГУРАЦИЯ ПО УМОЛЧАНИЮ v3.3
# =============================================================================

HOTKEY_FIELDS: list[tuple[str, str]] = [
    ("hotkey_region", "Выделить новую область"),
    ("hotkey_add_region", "Добавить ещё одну область"),
    ("hotkey_screen", "Перевести экран / последнюю область"),
    ("hotkey_refresh", "Обновить перевод сейчас"),
    ("hotkey_autorefresh", "Вкл / Выкл автообновление"),
    ("hotkey_toggle_hide", "Скрыть / Показать перевод (До/После)"),
    ("hotkey_freeze", "Заморозить / Разморозить область"),
    ("hotkey_pin_window", "Привязать / Отвязать область к окну"),
    ("hotkey_compact", "Компактный шрифт (Aa)"),
    ("hotkey_screenshot", "Скриншот области с переводом"),
    ("hotkey_copy_all", "Копировать весь текст области"),
    ("hotkey_ai_toggle", "Переключить ИИ-перевод"),
    ("hotkey_pin", "Закрепить / открепить предпросмотр"),
    ("hotkey_help", "Полноэкранная интерактивная Помощь"),
]

DEFAULT_CONFIG: dict[str, Any] = {
    "theme": "dark",
    "source_lang": "auto",
    "target_lang": "ru",
    "engine_mode": "auto",               # "auto", "online", "offline"
    "ocr_mode": "auto",                  # "auto", "winocr", "rapidocr"
    "winocr_enhance": True,              # Апскейл 2x + автоконтраст для мелких тёмных шрифтов (3ds Max)
    "skip_target_lang": True,
    "split_camel_case": True,
    "highlight_custom_dict": True,
    "chameleon_bg": False,
    "block_border_enabled": False,       # Окантовка плашек (разделение соседних кнопок)
    "block_border_auto": True,           # Авто-контраст цвета обводки
    "block_border_color": "#7A869A",     # Пользовательский цвет обводки
    "font_size": 12,                     # Обычный размер шрифта (6..36)
    "compact_font_size": 9,              # Независимый размер шрифта в компактном режиме Aa (6..32)
    "min_font_size": 8,                  # Минимальный порог шрифта при автоподгоне (6..24)
    "text_color": "#FFFFFF",
    "bg_color": "#000000",
    "bg_opacity": 88,
    "compact_by_default": False,
    "auto_refresh": False,
    "refresh_interval": 3.0,             # 0.15 .. 60.0 сек
    "anti_flicker_threshold": 0.90,
    "show_region_bar": True,
    "show_progress_bar": True,
    "border_color": "#00B4FF",
    "border_opacity": 75,
    "hidden_bar_on_key": False,
    "hidden_bar_trigger_key": "alt",     # "alt", "ctrl", "shift"
    "hidden_bar_on_hover": True,
    "toolbar_rows": 2,                   # По умолчанию 2 ряда
    "toolbar_layout": list(DEFAULT_TOOLBAR_LAYOUT),
    "copy_button_pos": "bar_right",      # "bar_right", "above_frame", "below_frame", "near_word"
    "freeze_bg_style": "acrylic",        # "transparent", "solid", "acrylic" (управляемое стекло), "snapshot"
    "freeze_solid_color": "#181C24",
    "freeze_solid_opacity": 55,          # Прозрачность тона (0..100%)
    "freeze_blur_radius": 6,             # Сила размытия матового стекла (0..25 px)
    "freeze_hide_word_bg": True,         # Скрывать отдельные плашки под словами на однотонном/матовом фоне
    "freeze_click_through": False,
    "freeze_frame_select": False,        # Стоп-кадр при выделении области
    "screenshot_mode": "both",           # "clipboard", "file", "both"
    "copy_all_mode": "translated",       # "translated", "original", "both"
    "mod_brush": "ctrl",
    "mod_area": "ctrl+shift",
    "mod_line": "ctrl+alt",
    "area_select_shape": "rect",         # "rect", "lasso"
    "close_after_copy": False,
    "dismiss_on_click": False,
    "tray_action": "region",             # "region", "fullscreen", "last_region"
    "swap_tray_buttons": False,
    "ai_enabled": False,
    "ai_context": "Интерфейс компьютерной программы",
    "ai_keys": [],
    "auto_profile_by_exe": True,
    # Все 14 горячих клавиш
    "hotkey_region": "Alt+Q",
    "hotkey_add_region": "Alt+Shift+Q",
    "hotkey_screen": "Alt+W",
    "hotkey_refresh": "Alt+R",
    "hotkey_autorefresh": "Alt+A",
    "hotkey_toggle_hide": "Alt+H",
    "hotkey_freeze": "Alt+F",
    "hotkey_pin_window": "Alt+L",
    "hotkey_compact": "Alt+K",
    "hotkey_screenshot": "Alt+S",
    "hotkey_copy_all": "Alt+Shift+C",
    "hotkey_ai_toggle": "Alt+I",
    "hotkey_pin": "Alt+P",
    "hotkey_help": "Alt+F1",
}


# =============================================================================
# АТОМАРНОЕ ЧТЕНИЕ / ЗАПИСЬ JSON И КОНФИГУРАЦИИ
# =============================================================================

_CONFIG_LOCK = threading.RLock()


def atomic_write_json(path: str, data: Any) -> None:
    """Атомарно записывает JSON-файл через временный файл для защиты от повреждения."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(tmp_path, path)


def normalize_config(raw: dict[str, Any]) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k in cfg:
                cfg[k] = v

    cfg["refresh_interval"] = clamp_interval(cfg.get("refresh_interval", 3.0))
    cfg["min_font_size"] = max(6, min(24, int(cfg.get("min_font_size", 8))))
    cfg["font_size"] = max(cfg["min_font_size"], min(36, int(cfg.get("font_size", 12))))
    cfg["compact_font_size"] = max(
        cfg["min_font_size"], min(32, int(cfg.get("compact_font_size", 9)))
    )
    cfg["bg_opacity"] = max(0, min(100, int(cfg.get("bg_opacity", 88))))
    cfg["border_opacity"] = max(10, min(100, int(cfg.get("border_opacity", 75))))
    cfg["freeze_solid_opacity"] = max(0, min(100, int(cfg.get("freeze_solid_opacity", 55))))
    cfg["freeze_blur_radius"] = max(0, min(25, int(cfg.get("freeze_blur_radius", 6))))
    cfg["toolbar_rows"] = 2 if int(cfg.get("toolbar_rows", 2)) == 2 else 1

    layout = cfg.get("toolbar_layout")
    if not isinstance(layout, list) or not layout:
        cfg["toolbar_layout"] = list(DEFAULT_TOOLBAR_LAYOUT)
    else:
        valid_ids = set(TOOLBAR_BUTTONS_META.keys()) | {TOOLBAR_ROW_BREAK}
        cleaned: list[str] = []
        seen_break = False
        for item in layout:
            if item not in valid_ids:
                continue
            if item == TOOLBAR_ROW_BREAK:
                if not seen_break:
                    cleaned.append(item)
                    seen_break = True
            elif item not in cleaned:
                cleaned.append(item)
        cfg["toolbar_layout"] = cleaned if cleaned else list(DEFAULT_TOOLBAR_LAYOUT)

    ai_keys = cfg.get("ai_keys")
    if not isinstance(ai_keys, list):
        cfg["ai_keys"] = []
    else:
        norm_keys: list[dict[str, Any]] = []
        for idx, item in enumerate(ai_keys):
            if not isinstance(item, dict):
                continue
            pid = str(item.get("provider", "gemini"))
            preset = AI_PROVIDERS_MAP.get(pid, AI_PROVIDERS_MAP["custom"])
            norm_keys.append(
                {
                    "id": str(item.get("id") or f"key_{idx + 1}"),
                    "provider": pid,
                    "name": str(item.get("name") or preset["name"]),
                    "api_key": str(item.get("api_key", "")),
                    "model": str(item.get("model") or preset["default_model"]),
                    "base_url": str(item.get("base_url") or preset["base_url"]),
                    "api_type": str(item.get("api_type") or preset["api_type"]),
                    "enabled": bool(item.get("enabled", True)),
                }
            )
        cfg["ai_keys"] = norm_keys

    mods = [cfg["mod_brush"], cfg["mod_area"], cfg["mod_line"]]
    if len(set(mods)) < 3:
        cfg["mod_brush"] = "ctrl"
        cfg["mod_area"] = "ctrl+shift"
        cfg["mod_line"] = "ctrl+alt"

    return cfg


def load_config() -> dict[str, Any]:
    with _CONFIG_LOCK:
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return normalize_config(data)
            except Exception as exc:
                logger.warning("Ошибка чтения config.json, используются значения по умолчанию: %s", exc)
        return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any]) -> None:
    with _CONFIG_LOCK:
        try:
            atomic_write_json(CONFIG_PATH, normalize_config(cfg))
        except Exception as exc:
            logger.error("Ошибка сохранения config.json: %s", exc)


def sanitize_config_for_export(
    cfg: dict[str, Any], include_api_keys: bool = False
) -> dict[str, Any]:
    out = copy.deepcopy(normalize_config(cfg))
    if not include_api_keys:
        for item in out.get("ai_keys", []):
            if isinstance(item, dict):
                item["api_key"] = ""
    return out


# =============================================================================
# ОПРЕДЕЛЕНИЕ ЯЗЫКА, РАЗДЕЛЕНИЕ CAMELCASE И ФИЛЬТР OCR-МУСОРА
# =============================================================================

_RE_CAMEL_1 = re.compile(r"([a-z0-9])([A-Z])")
_RE_CAMEL_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_RE_LETTERS = re.compile(
    r"[A-Za-z\u0400-\u04ff\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7afÀ-ÖØ-öø-ÿ]"
)
_RE_INTERNAL_DIGIT_CORRUPT = re.compile(r"[A-Za-z\u0400-\u04ff]\d+[a-z\u0430-\u044f]{2,}")
_RE_LEADING_DIGIT_WORD = re.compile(r"^\d[a-z]{3,}$")
_RE_INTERNAL_PUNCT_CORRUPT = re.compile(r"[A-Za-z]['\"`~^][A-Za-z0-9]|[A-Za-z]\.\.[A-Za-z]")


def split_camel_case_text(text: str) -> str:
    """Разделяет слитные термины CamelCase (AutoGrid → Auto Grid, TextPlus → Text Plus)."""
    if not text:
        return text
    step1 = _RE_CAMEL_2.sub(r"\1 \2", text)
    step2 = _RE_CAMEL_1.sub(r"\1 \2", step1)
    return re.sub(r"\s{2,}", " ", step2).strip()


def detect_script_lang(text: str) -> str:
    if not text:
        return "en"
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    cyr = len(re.findall(r"[\u0400-\u04ff]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    if cyr > lat:
        if re.search(r"[іїєґІЇЄҐ]", text):
            return "uk"
        return "ru"
    if re.search(r"[äöüßÄÖÜ]", text):
        return "de"
    if re.search(r"[éèêëàâçùûôîïœ]", text, re.IGNORECASE):
        return "fr"
    if re.search(r"[ñ¡¿áíóú]", text, re.IGNORECASE):
        return "es"
    if re.search(r"[ąćęłńóśźż]", text, re.IGNORECASE):
        return "pl"
    return "en"


def is_pure_symbols_or_numbers(text: str) -> bool:
    return len(_RE_LETTERS.findall(text)) == 0


def is_garbage_ocr_text(text: str) -> bool:
    """Отсекает очевидные кракозябры OCR (например, русскую строку, прочитанную EN-движком)."""
    s = text.strip()
    if not s or is_pure_symbols_or_numbers(s):
        return True
    # Пропускаем короткие валидные названия, пути и горячие клавиши
    if len(s) <= 2:
        return len(re.findall(r"[A-Za-z\u0400-\u04ff\u4e00-\u9fff]", s)) == 0

    tokens = s.split()
    corrupt_tokens = 0
    for tok in tokens:
        clean_tok = tok.strip(".,:;!?()[]{}")
        if not clean_tok:
            continue
        # Не считаем мусором обычные слова вроде "don't", "it's", "3ds", "Box001", "v3.2"
        if clean_tok.lower().endswith(("'s", "'t", "'re", "'ve", "'ll", "'m", "'d")):
            continue
        if _RE_INTERNAL_DIGIT_CORRUPT.search(clean_tok):
            corrupt_tokens += 1
            continue
        if _RE_LEADING_DIGIT_WORD.match(clean_tok):
            corrupt_tokens += 1
            continue
        if _RE_INTERNAL_PUNCT_CORRUPT.search(clean_tok):
            corrupt_tokens += 1
            continue
        # Смесь кириллицы и латиницы в одном слове
        if re.search(r"[A-Za-z]", clean_tok) and re.search(r"[\u0400-\u04ff]", clean_tok):
            corrupt_tokens += 1

    if len(tokens) == 1:
        return corrupt_tokens >= 1
    if len(tokens) <= 3:
        return corrupt_tokens >= 2
    return (corrupt_tokens / max(1, len(tokens))) >= 0.35


def is_already_target_lang(text: str, target_lang: str) -> bool:
    if is_pure_symbols_or_numbers(text):
        return True
    cyr = len(re.findall(r"[\u0400-\u04ff]", text))
    lat = len(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]", text))
    cjk = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    total = cyr + lat + cjk
    if total == 0:
        return True
    if target_lang in ("ru", "uk"):
        return (cyr / total) >= 0.55
    if target_lang == "zh":
        return (cjk / total) >= 0.55
    if target_lang == "ja":
        return bool(re.search(r"[\u3040-\u30ff]", text)) and (cjk / total) >= 0.4
    if target_lang == "ko":
        return bool(re.search(r"[\uac00-\ud7af]", text)) and (cjk / total) >= 0.4
    if target_lang == "en":
        return detect_script_lang(text) == "en" and (lat / total) >= 0.85
    return False


def lang_code_for_google(code: str) -> str:
    for c, _, g, _ in LANGUAGES:
        if c == code:
            return g
    return code


def lang_code_for_argos(code: str) -> str:
    for c, _, _, a in LANGUAGES:
        if c == code:
            return a
    return code


def lang_title(code: str) -> str:
    for c, title, _, _ in LANGUAGES:
        if c == code:
            return title
    return code.upper()


# =============================================================================
# ПОСТОЯННЫЙ СЛОВАРЬ-КЭШ v3.3 (original / machine / custom / is_custom)
# =============================================================================

class DictionaryCache:
    """Потокобезопасный словарь-кэш с поддержкой пользовательских правок и дедупликацией."""

    def __init__(self, path: str = DICT_CACHE_PATH):
        self.path = path
        self._lock = threading.RLock()
        self._data: dict[str, dict[str, dict[str, Any]]] = {}
        self.load()

    @staticmethod
    def _normalize_entry(orig: str, raw_val: Any) -> Optional[dict[str, Any]]:
        clean_orig = orig.strip()
        if not clean_orig:
            return None
        if isinstance(raw_val, str):
            tr = raw_val.strip()
            if not tr:
                return None
            return {
                "original": clean_orig,
                "machine": tr,
                "custom": "",
                "is_custom": False,
            }
        if isinstance(raw_val, dict):
            machine = str(raw_val.get("machine", "")).strip()
            custom = str(raw_val.get("custom", "")).strip()
            is_custom = bool(raw_val.get("is_custom", bool(custom)))
            if not is_custom:
                custom = ""
            if not machine and not custom:
                return None
            return {
                "original": clean_orig,
                "machine": machine or custom,
                "custom": custom,
                "is_custom": is_custom,
            }
        return None

    def load(self) -> None:
        with self._lock:
            self._data = {}
            if not os.path.exists(self.path):
                return
            changed = False
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    for bucket_key, bucket_val in loaded.items():
                        if not isinstance(bucket_val, dict):
                            continue
                        clean_bucket: dict[str, dict[str, Any]] = {}
                        for orig, val in bucket_val.items():
                            clean_orig = str(orig).strip()
                            if clean_orig != str(orig) or isinstance(val, str):
                                changed = True
                            norm = self._normalize_entry(clean_orig, val)
                            if norm is not None:
                                prev = clean_bucket.get(clean_orig)
                                if prev and prev.get("is_custom") and not norm.get("is_custom"):
                                    changed = True
                                    continue
                                clean_bucket[clean_orig] = norm
                        if clean_bucket:
                            self._data[str(bucket_key)] = clean_bucket
                if changed:
                    self._save_unlocked()
            except Exception as exc:
                logger.warning("Ошибка загрузки dictionary_cache.json: %s", exc)
                self._data = {}

    def _save_unlocked(self) -> None:
        try:
            atomic_write_json(self.path, self._data)
        except Exception as exc:
            logger.error("Ошибка сохранения dictionary_cache.json: %s", exc)

    def _bucket_keys_for_lookup(self, norm: str, src: str, tgt: str) -> list[str]:
        detected = detect_script_lang(norm) if src == "auto" else src
        keys = [f"{detected}->{tgt}"]
        if src != "auto" and f"{src}->{tgt}" not in keys:
            keys.append(f"{src}->{tgt}")
        if f"auto->{tgt}" not in keys:
            keys.append(f"auto->{tgt}")
        return keys

    def get_entry(self, text: str, src: str, tgt: str) -> Optional[dict[str, Any]]:
        norm = text.strip()
        if not norm:
            return None
        with self._lock:
            for k in self._bucket_keys_for_lookup(norm, src, tgt):
                bucket = self._data.get(k)
                if bucket and norm in bucket:
                    entry = copy.deepcopy(bucket[norm])
                    entry["bucket"] = k
                    return entry
            suffix = f"->{tgt}"
            for k, bucket in self._data.items():
                if k.endswith(suffix) and norm in bucket:
                    entry = copy.deepcopy(bucket[norm])
                    entry["bucket"] = k
                    return entry
        return None

    def get(self, text: str, src: str, tgt: str) -> Optional[tuple[str, bool, str]]:
        """Возвращает (активный_перевод, is_custom, machine_translation) или None."""
        entry = self.get_entry(text, src, tgt)
        if not entry:
            return None
        if entry.get("is_custom") and entry.get("custom"):
            return str(entry["custom"]), True, str(entry.get("machine", ""))
        return str(entry.get("machine", "")), False, str(entry.get("machine", ""))

    def put_many(self, pairs: list[tuple[str, str]], src: str, tgt: str) -> None:
        if not pairs:
            return
        changed = False
        with self._lock:
            for orig, tr in pairs:
                norm = orig.strip()
                tr_clean = tr.strip()
                if not norm or not tr_clean or norm == tr_clean:
                    continue
                if is_garbage_ocr_text(norm):
                    continue
                detected = detect_script_lang(norm) if src == "auto" else src
                bucket_key = f"{detected}->{tgt}"
                bucket = self._data.setdefault(bucket_key, {})
                existing = bucket.get(norm)
                if existing:
                    if existing.get("is_custom"):
                        if not existing.get("machine"):
                            existing["machine"] = tr_clean
                            changed = True
                        continue
                    if existing.get("machine") != tr_clean:
                        existing["machine"] = tr_clean
                        changed = True
                else:
                    bucket[norm] = {
                        "original": norm,
                        "machine": tr_clean,
                        "custom": "",
                        "is_custom": False,
                    }
                    changed = True
            if changed:
                self._save_unlocked()

    def set_custom(
        self,
        original: str,
        custom_text: str,
        src: str,
        tgt: str,
        machine_fallback: str = "",
        bucket_key: Optional[str] = None,
    ) -> str:
        norm = original.strip()
        cust = custom_text.strip()
        if not norm or not cust:
            return ""
        with self._lock:
            bkey = bucket_key
            if not bkey:
                existing = self.get_entry(norm, src, tgt)
                if existing and existing.get("bucket"):
                    bkey = str(existing["bucket"])
                else:
                    detected = detect_script_lang(norm) if src == "auto" else src
                    bkey = f"{detected}->{tgt}"
            bucket = self._data.setdefault(bkey, {})
            cur = bucket.get(norm)
            machine_val = (
                str(cur.get("machine", "")) if cur else (machine_fallback.strip() or cust)
            )
            bucket[norm] = {
                "original": norm,
                "machine": machine_val,
                "custom": cust,
                "is_custom": True,
            }
            self._save_unlocked()
            return bkey

    def revert_custom(self, bucket_key: str, original: str) -> Optional[str]:
        norm = original.strip()
        with self._lock:
            bucket = self._data.get(bucket_key)
            if not bucket or norm not in bucket:
                return None
            entry = bucket[norm]
            entry["custom"] = ""
            entry["is_custom"] = False
            self._save_unlocked()
            return str(entry.get("machine", ""))

    def revert_custom_by_text(self, original: str, src: str, tgt: str) -> Optional[str]:
        entry = self.get_entry(original, src, tgt)
        if not entry or not entry.get("bucket"):
            return None
        return self.revert_custom(str(entry["bucket"]), original)

    def delete_entry(self, bucket_key: str, original: str) -> bool:
        norm = original.strip()
        with self._lock:
            bucket = self._data.get(bucket_key)
            if not bucket or norm not in bucket:
                return False
            del bucket[norm]
            if not bucket:
                del self._data[bucket_key]
            self._save_unlocked()
            return True

    def all_entries(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        with self._lock:
            for bkey, bucket in sorted(self._data.items()):
                for orig, entry in sorted(bucket.items(), key=lambda x: x[0].lower()):
                    rows.append(
                        {
                            "bucket": bkey,
                            "original": orig,
                            "machine": str(entry.get("machine", "")),
                            "custom": str(entry.get("custom", "")),
                            "is_custom": bool(entry.get("is_custom", False)),
                        }
                    )
        return rows

    def count(self) -> int:
        with self._lock:
            return sum(len(v) for v in self._data.values())

    def custom_count(self) -> int:
        with self._lock:
            return sum(
                1
                for bucket in self._data.values()
                for entry in bucket.values()
                if entry.get("is_custom")
            )

    def clear(self) -> None:
        with self._lock:
            self._data = {}
            self._save_unlocked()

    def export_data(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def import_data(self, raw_data: dict[str, Any], merge: bool = True) -> int:
        if not isinstance(raw_data, dict):
            return 0
        imported_count = 0
        with self._lock:
            if not merge:
                self._data = {}
            for bkey, bucket in raw_data.items():
                if not isinstance(bucket, dict):
                    continue
                target_bucket = self._data.setdefault(str(bkey), {})
                for orig, val in bucket.items():
                    clean_orig = str(orig).strip()
                    norm = self._normalize_entry(clean_orig, val)
                    if norm is None:
                        continue
                    existing = target_bucket.get(clean_orig)
                    if existing and merge and existing.get("is_custom") and not norm.get("is_custom"):
                        continue
                    target_bucket[clean_orig] = norm
                    imported_count += 1
            self._save_unlocked()
        return imported_count


# =============================================================================
# МЕНЕДЖЕР ПРОФИЛЕЙ РАСКЛАДОК ОБЛАСТЕЙ (profiles.json)
# =============================================================================

class ProfileManager:
    """Управление сохранёнными раскладками областей и авто-привязкой к .exe."""

    def __init__(self, path: str = PROFILES_PATH):
        self.path = path
        self._lock = threading.RLock()
        self._profiles: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        with self._lock:
            self._profiles = {}
            if not os.path.exists(self.path):
                return
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    for name, item in loaded.items():
                        if isinstance(item, dict) and isinstance(item.get("regions"), list):
                            self._profiles[str(name)] = {
                                "name": str(name),
                                "exe_name": str(item.get("exe_name", "")).strip(),
                                "regions": list(item["regions"]),
                            }
            except Exception as exc:
                logger.warning("Ошибка загрузки profiles.json: %s", exc)
                self._profiles = {}

    def _save_unlocked(self) -> None:
        try:
            atomic_write_json(self.path, self._profiles)
        except Exception as exc:
            logger.error("Ошибка сохранения profiles.json: %s", exc)

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                copy.deepcopy(v)
                for _, v in sorted(self._profiles.items(), key=lambda x: x[0].lower())
            ]

    def get_profile(self, name: str) -> Optional[dict[str, Any]]:
        with self._lock:
            p = self._profiles.get(name)
            return copy.deepcopy(p) if p else None

    def save_profile(
        self, name: str, regions: list[dict[str, Any]], exe_name: Optional[str] = None
    ) -> None:
        clean_name = name.strip()
        if not clean_name:
            return
        with self._lock:
            prev_exe = ""
            if clean_name in self._profiles:
                prev_exe = str(self._profiles[clean_name].get("exe_name", ""))
            final_exe = prev_exe if exe_name is None else exe_name.strip()
            self._profiles[clean_name] = {
                "name": clean_name,
                "exe_name": final_exe,
                "regions": copy.deepcopy(regions),
            }
            self._save_unlocked()

    def rename_profile(self, old_name: str, new_name: str) -> bool:
        new_clean = new_name.strip()
        if not new_clean or old_name == new_clean:
            return False
        with self._lock:
            if old_name not in self._profiles or new_clean in self._profiles:
                return False
            item = self._profiles.pop(old_name)
            item["name"] = new_clean
            self._profiles[new_clean] = item
            self._save_unlocked()
            return True

    def set_profile_exe(self, name: str, exe_name: str) -> bool:
        with self._lock:
            if name not in self._profiles:
                return False
            self._profiles[name]["exe_name"] = exe_name.strip()
            self._save_unlocked()
            return True

    def delete_profile(self, name: str) -> bool:
        with self._lock:
            if name not in self._profiles:
                return False
            del self._profiles[name]
            self._save_unlocked()
            return True

    def find_by_exe(self, exe_name: str) -> Optional[dict[str, Any]]:
        target = exe_name.strip().lower()
        if not target:
            return None
        with self._lock:
            for item in self._profiles.values():
                bound = str(item.get("exe_name", "")).strip().lower()
                if bound and bound == target:
                    return copy.deepcopy(item)
        return None

    def export_data(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._profiles)

    def import_data(self, raw_data: dict[str, Any], merge: bool = True) -> int:
        if not isinstance(raw_data, dict):
            return 0
        count = 0
        with self._lock:
            if not merge:
                self._profiles = {}
            for name, item in raw_data.items():
                if not isinstance(item, dict) or not isinstance(item.get("regions"), list):
                    continue
                self._profiles[str(name)] = {
                    "name": str(name),
                    "exe_name": str(item.get("exe_name", "")).strip(),
                    "regions": copy.deepcopy(item["regions"]),
                }
                count += 1
            self._save_unlocked()
        return count


# =============================================================================
# ЭКСПОРТ / ИМПОРТ РЕЗЕРВНОЙ КОПИИ В ОДИН ФАЙЛ .JSON
# =============================================================================

def export_backup_json(
    filepath: str,
    cfg: dict[str, Any],
    cache: DictionaryCache,
    profiles: ProfileManager,
    include_config: bool = True,
    include_dict: bool = True,
    include_profiles: bool = True,
    include_api_keys: bool = False,
) -> dict[str, int]:
    payload: dict[str, Any] = {
        "format": "ScreenTranslatorProBackup",
        "version": APP_VERSION,
        "sections": {},
    }
    stats = {"config": 0, "dictionary": 0, "profiles": 0}
    if include_config:
        payload["sections"]["config"] = sanitize_config_for_export(
            cfg, include_api_keys=include_api_keys
        )
        stats["config"] = 1
    if include_dict:
        payload["sections"]["dictionary"] = cache.export_data()
        stats["dictionary"] = cache.count()
    if include_profiles:
        payload["sections"]["profiles"] = profiles.export_data()
        stats["profiles"] = len(payload["sections"]["profiles"])
    atomic_write_json(filepath, payload)
    return stats


def inspect_backup_json(filepath: str) -> dict[str, Any]:
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or "sections" not in data:
        raise ValueError("Некорректный формат файла резервной копии.")
    sections = data.get("sections", {})
    dict_sec = sections.get("dictionary")
    dict_count = (
        sum(len(b) for b in dict_sec.values() if isinstance(b, dict))
        if isinstance(dict_sec, dict)
        else 0
    )
    prof_sec = sections.get("profiles")
    prof_count = len(prof_sec) if isinstance(prof_sec, dict) else 0
    return {
        "version": str(data.get("version", "?")),
        "has_config": isinstance(sections.get("config"), dict),
        "has_dictionary": isinstance(dict_sec, dict),
        "dict_count": dict_count,
        "has_profiles": isinstance(prof_sec, dict),
        "profiles_count": prof_count,
        "raw": data,
    }


def import_backup_json(
    filepath: str,
    current_cfg: dict[str, Any],
    cache: DictionaryCache,
    profiles: ProfileManager,
    import_config: bool = True,
    import_dict: bool = True,
    dict_merge: bool = True,
    import_profiles: bool = True,
    profiles_merge: bool = True,
    preserve_existing_api_keys: bool = True,
) -> tuple[dict[str, Any], dict[str, int]]:
    info = inspect_backup_json(filepath)
    sections = info["raw"].get("sections", {})
    new_cfg = copy.deepcopy(current_cfg)
    stats = {"config": 0, "dictionary": 0, "profiles": 0}

    if import_config and isinstance(sections.get("config"), dict):
        imported_cfg = normalize_config(sections["config"])
        if preserve_existing_api_keys:
            existing_map = {
                (k.get("provider"), k.get("name")): k.get("api_key", "")
                for k in current_cfg.get("ai_keys", [])
                if isinstance(k, dict) and k.get("api_key")
            }
            for item in imported_cfg.get("ai_keys", []):
                if not item.get("api_key"):
                    saved_key = existing_map.get((item.get("provider"), item.get("name")), "")
                    if saved_key:
                        item["api_key"] = saved_key
            if not imported_cfg.get("ai_keys") and current_cfg.get("ai_keys"):
                imported_cfg["ai_keys"] = copy.deepcopy(current_cfg["ai_keys"])
        new_cfg = imported_cfg
        save_config(new_cfg)
        stats["config"] = 1

    if import_dict and isinstance(sections.get("dictionary"), dict):
        stats["dictionary"] = cache.import_data(sections["dictionary"], merge=dict_merge)

    if import_profiles and isinstance(sections.get("profiles"), dict):
        stats["profiles"] = profiles.import_data(sections["profiles"], merge=profiles_merge)

    return new_cfg, stats