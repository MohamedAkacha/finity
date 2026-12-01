from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    secret_key: str = "change-me"
    access_token_minutes: int = 30
    refresh_token_days: int = 7

    database_url: str = "postgresql+psycopg://finity:finity@db:5432/finity"
    redis_url: str = "redis://redis:6379/0"

    s3_endpoint: str = "http://minio:9000"
    s3_access_key: str = "finity"
    s3_secret_key: str = "finity-secret"
    s3_bucket: str = "finity-documents"
    s3_region: str = "us-east-1"

    # LLM: "anthropic", "gemini" or "fake" (fake = no API calls, for local dev and tests)
    llm_provider: str = "fake"
    anthropic_api_key: str = ""
    # Google Gemini (free tier available via Google AI Studio). "gemini-flash-latest" always
    # points to Google's current Flash model; set a fixed model name here if you prefer.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"
    gemini_model_strong: str = "gemini-flash-latest"
    # used at once when the main model answers "overloaded" (503) or "quota exceeded" (429); empty = no fallback
    gemini_model_fallback: str = "gemini-flash-lite-latest"
    gemini_max_retries: int = 4
    llm_model_fast: str = "claude-haiku-5-5"
    llm_model_main: str = "claude-sonnet-5-5"
    llm_model_strong: str = "claude-opus-5-5"
    llm_send_images: bool = True
    llm_max_image_pages: int = 5
    # Prices in USD per million tokens, e.g. {"claude-sonnet-5-5": [3, 15]} — copy them
    # from the provider's official pricing page; cost is 0 when a model is missing.
    llm_prices_json: str = "{}"

    # OCR: "paddle" or "none" (none = only digital PDFs / structured files)
    ocr_engine: str = "paddle"
    ocr_lang: str = "fr"
    render_dpi: int = 200
    # Separate OCR workers (queue "ocr"): the CPU only reads pages, it never waits for the AI model.
    # true in docker-compose (service worker-ocr); false = OCR inside the document worker (tests, dev).
    ocr_remote: bool = False
    ocr_timeout_s: int = 600
    # Accuracy first: change these ONLY after `python -m app.cli eval` shows no loss on the golden set.
    ocr_dpi: int = 0  # 0 = read the page at render_dpi (default); e.g. 150 = smaller image for the OCR only
    ocr_angle_cls: bool = True  # detect upside-down text lines
    ocr_threads: int = 0  # CPU threads per OCR process; 0 = PaddleOCR default

    max_upload_mb: int = 25
    # Encryption at rest of stored documents: 32 bytes in base64 (python -m app.cli new-key).
    # Empty = not encrypted. KEEP A COPY OF THIS KEY: without it the files cannot be read.
    file_encryption_key: str = ""
    # Max login attempts per IP and per minute (Redis counter); 0 = no limit
    login_rate_per_minute: int = 10
    cors_origins: str = "http://localhost:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()
