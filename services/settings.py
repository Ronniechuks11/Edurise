"""Database-backed non-secret site settings with environment fallbacks."""
from extensions import db
from models import SiteSetting


def get_setting(key, default=""):
    row = SiteSetting.query.filter_by(key=key).first()
    return row.value if row is not None else default


def get_boolean_setting(key, default=False):
    fallback = "true" if default else "false"
    value = str(get_setting(key, fallback) or "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def save_setting(key, value):
    row = SiteSetting.query.filter_by(key=key).first()
    if row is None:
        row = SiteSetting(key=key, value=str(value or ""))
        db.session.add(row)
    else:
        row.value = str(value or "")
    return row
