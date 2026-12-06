import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _bool(value, default=False):
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-this-before-deployment")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'edurise.db'}")
    if SQLALCHEMY_DATABASE_URI.startswith("postgres://"):
        SQLALCHEMY_DATABASE_URI = SQLALCHEMY_DATABASE_URI.replace("postgres://", "postgresql+psycopg://", 1)
    elif SQLALCHEMY_DATABASE_URI.startswith("postgresql://"):
        SQLALCHEMY_DATABASE_URI = SQLALCHEMY_DATABASE_URI.replace("postgresql://", "postgresql+psycopg://", 1)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool(os.getenv("SESSION_COOKIE_SECURE"), False)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = _bool(os.getenv("SESSION_COOKIE_SECURE"), False)
    WTF_CSRF_TIME_LIMIT = 3600
    MAX_CONTENT_LENGTH = 6 * 1024 * 1024
    SITE_URL = os.getenv("SITE_URL", "https://your-domain.example").rstrip("/")
    CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "").strip()
    CONTACT_PHONE = os.getenv("CONTACT_PHONE", "").strip()
    WHATSAPP_NUMBER = "".join(ch for ch in os.getenv("WHATSAPP_NUMBER", "") if ch.isdigit())
    CONTACT_LOCATION = os.getenv("CONTACT_LOCATION", "Nigeria").strip()
    SOCIAL_INSTAGRAM = os.getenv("SOCIAL_INSTAGRAM", "").strip()
    SOCIAL_FACEBOOK = os.getenv("SOCIAL_FACEBOOK", "").strip()
    SOCIAL_LINKEDIN = os.getenv("SOCIAL_LINKEDIN", "").strip()
    SOCIAL_TIKTOK = os.getenv("SOCIAL_TIKTOK", "").strip()
    MAILING_LIST_NAME = os.getenv("MAILING_LIST_NAME", "EduRise updates")
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_DEFAULT = "200 per day;50 per hour"

    # Email delivery. Secrets are read from the environment only.
    MAIL_PROVIDER = os.getenv("MAIL_PROVIDER", "").strip().lower()
    MAIL_DEFAULT_NAME = os.getenv("MAIL_DEFAULT_NAME", "EduRise").strip()
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", "").strip()
    RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
    SMTP_HOST = os.getenv("SMTP_HOST", "")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_USE_TLS = _bool(os.getenv("SMTP_USE_TLS"), True)
    SMTP_USE_SSL = _bool(os.getenv("SMTP_USE_SSL"), False)
    SMTP_TIMEOUT = int(os.getenv("SMTP_TIMEOUT", "25"))
    RESEND_WEBHOOK_SECRET = os.getenv("RESEND_WEBHOOK_SECRET", "")
    EMAIL_WORKER_POLL_SECONDS = int(os.getenv("EMAIL_WORKER_POLL_SECONDS", "10"))
    EMAIL_WORKER_BATCH_SIZE = int(os.getenv("EMAIL_WORKER_BATCH_SIZE", "20"))
    EMAIL_SEND_INTERVAL_SECONDS = float(os.getenv("EMAIL_SEND_INTERVAL_SECONDS", "0.25"))
    AUTO_CREATE_DB = _bool(os.getenv("AUTO_CREATE_DB"), False)
    POPUP_TIMEZONE = os.getenv("POPUP_TIMEZONE", "Africa/Lagos").strip() or "UTC"
    NEWSLETTER_DOUBLE_OPT_IN = _bool(os.getenv("NEWSLETTER_DOUBLE_OPT_IN"), False)
