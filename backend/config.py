"""Dalila — FastAPI backend configuration (reads exclusively from .env, swappable providers BNF10)."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Extensible 8-language registry: v1 activates tn, ar, fr, en; dz, ly, de, tr ready with zero refactoring
LANGUAGE_REGISTRY: dict[str, dict[str, object]] = {
    "tn": {"name": "Tunisien (Derja)", "v1_enabled": True, "rtl_arabic": True, "tts_voice": "ar-TN-ReemNeural", "whisper_lang": "ar"},
    "ar": {"name": "Arabe standard", "v1_enabled": True, "rtl_arabic": True, "tts_voice": "ar-SA-ZariyahNeural", "whisper_lang": "ar"},
    "fr": {"name": "Français", "v1_enabled": True, "rtl_arabic": False, "tts_voice": "fr-FR-DeniseNeural", "whisper_lang": "fr"},
    "en": {"name": "English", "v1_enabled": True, "rtl_arabic": False, "tts_voice": "en-US-JennyNeural", "whisper_lang": "en"},
    "dz": {"name": "Algérien", "v1_enabled": True, "rtl_arabic": True, "tts_voice": "ar-DZ-AminaNeural", "whisper_lang": "ar"},
    "ly": {"name": "Libyen", "v1_enabled": True, "rtl_arabic": True, "tts_voice": "ar-LY-ImanNeural", "whisper_lang": "ar"},
    "de": {"name": "Deutsch", "v1_enabled": True, "rtl_arabic": False, "tts_voice": "de-DE-KatjaNeural", "whisper_lang": "de"},
    "tr": {"name": "Türkçe", "v1_enabled": True, "rtl_arabic": False, "tts_voice": "tr-TR-EmelNeural", "whisper_lang": "tr"},
    "es": {"name": "Español", "v1_enabled": True, "rtl_arabic": False, "tts_voice": "es-ES-ElviraNeural", "whisper_lang": "es"},
    "it": {"name": "Italiano", "v1_enabled": True, "rtl_arabic": False, "tts_voice": "it-IT-ElsaNeural", "whisper_lang": "it"},
}

TTS_VOICES: dict[str, str] = {code: str(meta["tts_voice"]) for code, meta in LANGUAGE_REGISTRY.items()}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM settings (local-first Ollama qwen3:4b 100% VRAM on RTX 3050 6GB + Derja-ready Model Router BNF10)
    llm_provider: str = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model_general: str = "qwen3:4b"
    ollama_model_tn: str = ""
    tn_llm_base_url: str = ""
    ollama_think: bool = False
    ollama_timeout_seconds: float = 14.0
    chat_rewrite_enabled: bool = False
    chat_model_budget_seconds: float = 4.0

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    @property
    def ollama_model(self) -> str:
        return self.ollama_model_general

    # Voice settings (local-first faster-whisper + edge-tts)
    stt_provider: str = "faster_whisper"
    whisper_model: str = "small"
    whisper_model_tn: str = ""
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_beam_size: int = 1
    whisper_word_timestamps: bool = True
    whisper_second_pass: bool = True
    whisper_retry_budget_seconds: float = 5.0
    tts_provider: str = "edge_tts"

    # Database backend (sqlite | mariadb — BNF11 compatibility with AFI MariaDB 10.11)
    db_backend: str = "sqlite"
    mariadb_host: str = "127.0.0.1"
    mariadb_port: int = 3306
    mariadb_user: str = "afi"
    mariadb_password: str = ""
    mariadb_database: str = "dbzimetier"

    # Data paths
    afi_db_path: str = "data/afi.db"
    ontology_path: str = "data/dalila_ontology.ttl"
    zone_cahiers_index_path: str = "data/zone_cahiers_index.json"
    derja_lexicon_path: str = "data/derja_lexicon.json"

    # Server & Staff Auth (AFI Admin Token — fail-closed if unset)
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    afi_admin_token: str = ""
    analytics_enabled: bool = True
    analytics_db_path: str = "data/client_insights.db"

    @property
    def analytics_db_file(self) -> Path:
        p = Path(self.analytics_db_path)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def db_file(self) -> Path:
        p = Path(self.afi_db_path)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def ontology_file(self) -> Path:
        p = Path(self.ontology_path)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def cahiers_index_file(self) -> Path:
        p = Path(self.zone_cahiers_index_path)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def derja_lexicon_file(self) -> Path:
        p = Path(self.derja_lexicon_path)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
