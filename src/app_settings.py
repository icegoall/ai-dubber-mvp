from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from .atomic_io import atomic_write_json

DEFAULT_GATEWAY_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_TRANSLATION_MODEL = "gemini-3.8-flash"
LEGACY_GATEWAY_URL = "https://gateway.rayucode.com/anthropic/v1/messages"
LEGACY_TRANSLATION_MODELS = {
    "longcat-2.5": DEFAULT_TRANSLATION_MODEL,
    "deepseek-v4.1-flash": DEFAULT_TRANSLATION_MODEL,
}
DUCKING_STRENGTHS = ("light", "medium", "strong")
DEFAULT_SEPARATION_MODE = "background_only"
DEFAULT_KEEP_ORIGINAL_VOCALS = False
DEFAULT_CAPTION_BOX = {"x": .05, "y": .72, "w": .90, "h": .25}
DEFAULT_SUBTITLE_COLOR = "&H00FFFFFF"


def get_app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def get_resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", get_app_root()))
    return get_app_root()


@dataclass
class AppSettings:
    gemini_api_key: str = ""
    gateway_url: str = DEFAULT_GATEWAY_URL
    translation_model: str = DEFAULT_TRANSLATION_MODEL
    # Leelawadee UI ships with Windows and renders Khmer cleanly at subtitle sizes.
    default_khmer_font: str = "Leelawadee UI"
    ffmpeg_path: str = ""
    ffprobe_path: str = ""
    low_spec_mode: bool = False
    autosave_enabled: bool = True
    default_save_dir: str = ""
    # Reference render choices shared by the GUI (Auto-Dub All / Render MP4) and presets.
    # Settings files written before these keys existed keep loading: the dataclass
    # defaults below fill them in.
    render_bgm_volume: float = 0.28
    render_voice_volume: float = 1.8
    render_ducking_enabled: bool = True
    render_ducking_strength: str = "strong"
    render_burn_subs: bool = True
    render_font: str = "Leelawadee UI"
    render_font_size: int = 24
    render_outline: int = 2
    render_margin_v: int = 10
    render_final_speed: float = 1.0

    @property
    def rayu_api_key(self) -> str:
        """Backward-compatible alias for callers using the retired field name."""
        return self.gemini_api_key

    @rayu_api_key.setter
    def rayu_api_key(self, value: str) -> None:
        self.gemini_api_key = value

    @classmethod
    def load(cls, path=None):
        return load_settings(path)

    def save(self, path=None):
        return save_settings(self, path)


def settings_path():
    return get_app_root() / "config" / "settings.json"


def _env_key() -> str:
    key = os.getenv("GEMINI_API_KEY", "")
    if key:
        return key
    env_file = get_app_root() / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def load_settings(path=None):
    p = Path(path) if path else settings_path()
    data = {}
    if p.exists():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}

    allowed = AppSettings.__dataclass_fields__
    values = {key: value for key, value in data.items() if key in allowed}
    migrated = False
    if not values.get("gemini_api_key") and data.get("rayu_api_key"):
        values["gemini_api_key"] = data["rayu_api_key"]
        migrated = True
    if not values.get("gemini_api_key"):
        values["gemini_api_key"] = _env_key()

    model = values.get("translation_model")
    if model in LEGACY_TRANSLATION_MODELS:
        values["translation_model"] = LEGACY_TRANSLATION_MODELS[model]
        migrated = True
    if values.get("gateway_url") == LEGACY_GATEWAY_URL:
        values["gateway_url"] = DEFAULT_GATEWAY_URL
        migrated = True
    # A settings file from before the render defaults only has the app-wide Khmer font.
    # Treat that choice as the subtitle font so a legacy custom font is not silently lost.
    if "render_font" not in values and values.get("default_khmer_font"):
        values["render_font"] = values["default_khmer_font"]

    settings = AppSettings(**values)
    if migrated and p.exists():
        atomic_write_json(p, asdict(settings))
    return settings


def save_settings(settings, path=None):
    p = Path(path) if path else settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    settings.translation_model = LEGACY_TRANSLATION_MODELS.get(
        settings.translation_model, settings.translation_model
    )
    if settings.gateway_url == LEGACY_GATEWAY_URL:
        settings.gateway_url = DEFAULT_GATEWAY_URL
    atomic_write_json(p, asdict(settings))
    is_app_settings = p.resolve() == settings_path().resolve()
    if is_app_settings:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key
        ffmpeg, ffprobe = resolve_ffmpeg_binaries(settings)
        for module_name in (
            "src.transcriber", "src.audio_mixer", "src.audio_separator",
            "src.screen_reader", "src.vad_utils", "src.voice_profiles",
            "src.missed_parts", "src.crowd_voice",
        ):
            module = sys.modules.get(module_name)
            if module is not None:
                if hasattr(module, "FFMPEG"):
                    module.FFMPEG = ffmpeg
                if hasattr(module, "FFPROBE"):
                    module.FFPROBE = ffprobe
    return p


def resolve_ffmpeg_binaries(settings=None):
    settings = settings or load_settings()

    def choose(explicit, name):
        if explicit and Path(explicit).is_file():
            return str(Path(explicit).resolve())
        exe = name + ".exe" if os.name == "nt" else name
        for root in (get_app_root(), get_resource_root()):
            path = root / "bin" / exe
            if path.is_file():
                return str(path)
        return shutil.which(name) or name

    return choose(settings.ffmpeg_path, "ffmpeg"), choose(settings.ffprobe_path, "ffprobe")


def _ducking_strength(value) -> str:
    strength = str(value or "").strip().lower()
    return strength if strength in DUCKING_STRENGTHS else "strong"


def _final_speed(value) -> float:
    try:
        speed = float(value)
    except (TypeError, ValueError):
        return 1.0
    # audio_mixer rejects anything outside 1.0-1.25, so a hand-edited settings file
    # must not take the whole render down with it.
    return min(1.25, max(1.0, speed))


def mix_config_from_settings(settings, **overrides):
    """MixConfig from the app-level reference defaults, with live widget values on top.

    The GUI keeps its own widgets (the user's choice always wins), but the starting
    point lives here so a fresh install, a project with no saved mix data and presets
    all agree on the reference render. Imported lazily: audio_mixer imports this module.
    """
    from .audio_mixer import MixConfig

    values = {
        "bgm_volume": settings.render_bgm_volume,
        "voice_volume": settings.render_voice_volume,
        "ducking_enabled": settings.render_ducking_enabled,
        "ducking_strength": _ducking_strength(settings.render_ducking_strength),
        "final_speed": _final_speed(settings.render_final_speed),
    }
    values.update({k: v for k, v in overrides.items() if v is not None})
    return MixConfig(**{k: v for k, v in values.items() if k in MixConfig.__dataclass_fields__})


def subtitle_style_from_settings(settings, **overrides):
    """ASS style dict (font, size, colour, outline, MarginV) from the app defaults."""
    values = {
        "font": settings.render_font or settings.default_khmer_font,
        "font_size": settings.render_font_size,
        "color": DEFAULT_SUBTITLE_COLOR,
        "outline": settings.render_outline,
        "margin_v": settings.render_margin_v,
    }
    values.update({k: v for k, v in overrides.items() if v is not None})
    return values


def burn_subs_from_settings(settings) -> bool:
    """The reference render burns Khmer subtitles; the checkbox starts from here."""
    return bool(settings.render_burn_subs)


def render_options(settings, preset=None):
    """Apply the fixed export style while keeping levels and caption geometry editable."""
    preset = preset or {}
    style = preset.get("subtitle_style", {})
    cover = preset.get("cover_box", {})
    region = {key: cover.get(key, value) for key, value in DEFAULT_CAPTION_BOX.items()}
    # Old projects can have a disabled cover with zero width and height.
    if not cover.get("enabled") or not region["w"] or not region["h"]:
        region = dict(DEFAULT_CAPTION_BOX)
    return dict(
        config=mix_config_from_settings(settings, **{
            **preset.get("mix_config", {}), "original_in_gaps": False, "center_cancel": False
        }),
        burn_subs=True,
        subtitle_style=subtitle_style_from_settings(settings, **{
            k: v for k, v in style.items()
            if k in {"font", "font_size", "color", "outline", "shadow", "margin_v"}
        }),
        cover_box={"enabled": True, **region}, cover_mode="blur",
        separation_mode=DEFAULT_SEPARATION_MODE,
        keep_original_vocals=DEFAULT_KEEP_ORIGINAL_VOCALS,
    )
