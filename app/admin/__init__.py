from flask import Blueprint

bp = Blueprint("admin", __name__)

from app.admin import routes  # noqa: E402,F401
from app.admin import marketing  # noqa: E402,F401
from app.admin import system  # noqa: E402,F401
from app.admin import popups  # noqa: E402,F401
