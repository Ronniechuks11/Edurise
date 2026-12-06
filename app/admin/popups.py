"""Database-backed public announcement popup management."""
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from PIL import Image, ImageOps, UnidentifiedImageError
from extensions import db
from models import WebsitePopup
from app.admin import bp
from app.admin.permissions import role_required
from app.admin.routes import audit

MAX_POPUP_IMAGE_BYTES = 5 * 1024 * 1024
MAX_POPUP_IMAGE_PIXELS = 25_000_000
ALLOWED_IMAGE_FORMATS = {
    "JPEG": (".jpg", "JPEG"),
    "PNG": (".png", "PNG"),
    "WEBP": (".webp", "WEBP"),
}
ALLOWED_FREQUENCIES = {"once_session", "once_day", "every_visit"}


def _site_timezone():
    name = current_app.config.get("POPUP_TIMEZONE", "UTC")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, TypeError):
        return timezone.utc


def _parse_site_datetime(value):
    value = (value or "").strip()
    if not value:
        return None
    try:
        local_value = datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise ValueError("Enter a valid scheduled or expiration date.") from exc
    return local_value.replace(tzinfo=_site_timezone()).astimezone(timezone.utc).replace(tzinfo=None)


def _format_site_datetime(value):
    if not value:
        return ""
    return value.replace(tzinfo=timezone.utc).astimezone(_site_timezone()).strftime("%Y-%m-%d %H:%M")


def _datetime_input_value(value):
    if not value:
        return ""
    return value.replace(tzinfo=timezone.utc).astimezone(_site_timezone()).strftime("%Y-%m-%dT%H:%M")


def _safe_destination(value):
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) > 1000 or any(ord(char) < 32 for char in value) or "\\" in value:
        raise ValueError("Enter a valid button destination URL.")
    parsed = urlsplit(value)
    if value.startswith("/") and not value.startswith("//") and not parsed.netloc:
        return value
    if parsed.scheme == "https" and parsed.netloc:
        return value
    raise ValueError("Use a secure https:// link or a relative website path beginning with /.")


def _store_popup_image(upload):
    if not upload or not upload.filename:
        return None
    raw = upload.read(MAX_POPUP_IMAGE_BYTES + 1)
    if not raw:
        raise ValueError("The selected image is empty.")
    if len(raw) > MAX_POPUP_IMAGE_BYTES:
        raise ValueError("Popup images must be 5 MB or smaller.")

    try:
        with Image.open(BytesIO(raw)) as probe:
            image_format = probe.format
            width, height = probe.size
            probe.verify()
        if image_format not in ALLOWED_IMAGE_FORMATS:
            raise ValueError("Use a JPEG, PNG or WebP image.")
        if width < 1 or height < 1 or width * height > MAX_POPUP_IMAGE_PIXELS:
            raise ValueError("The image dimensions are too large. Use an image under 25 megapixels.")
        with Image.open(BytesIO(raw)) as source:
            image = ImageOps.exif_transpose(source)
            image.load()
            output = BytesIO()
            if image_format == "JPEG":
                if image.mode not in {"RGB", "L"}:
                    image = image.convert("RGB")
                image.save(output, format="JPEG", quality=88, optimize=True, progressive=True)
            elif image_format == "PNG":
                if image.mode not in {"RGB", "RGBA", "L", "LA", "P"}:
                    image = image.convert("RGBA")
                image.save(output, format="PNG", optimize=True, compress_level=8)
            else:
                if image.mode not in {"RGB", "RGBA"}:
                    image = image.convert("RGBA" if "transparency" in image.info else "RGB")
                image.save(output, format="WEBP", quality=86, method=5)
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("The uploaded file is not a supported, valid image.") from exc

    optimized = output.getvalue()
    if len(optimized) > MAX_POPUP_IMAGE_BYTES:
        raise ValueError("The optimized image is still over 5 MB. Choose a smaller image.")

    extension = ALLOWED_IMAGE_FORMATS[image_format][0]
    filename = f"popup-{secrets.token_hex(16)}{extension}"
    relative_path = f"uploads/popups/{filename}"
    upload_dir = Path(current_app.static_folder) / "uploads" / "popups"
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / filename
    with target.open("xb") as destination:
        destination.write(optimized)
    return relative_path


def _remove_popup_image(relative_path):
    """Remove only a file inside the dedicated popup upload directory."""
    if not relative_path or not relative_path.startswith("uploads/popups/"):
        return
    filename = relative_path.removeprefix("uploads/popups/")
    if not filename or Path(filename).name != filename:
        return
    base = (Path(current_app.static_folder) / "uploads" / "popups").resolve()
    target = (base / filename).resolve()
    if target.parent == base and target.is_file():
        target.unlink(missing_ok=True)


def _editor_values(popup=None):
    return {
        "popup": popup,
        "starts_value": _datetime_input_value(popup.starts_at if popup else None),
        "expires_value": _datetime_input_value(popup.expires_at if popup else None),
        "timezone_label": getattr(_site_timezone(), "key", "UTC"),
        "frequencies": [
            ("once_session", "Once per session"),
            ("once_day", "Once per day"),
            ("every_visit", "Every visit"),
        ],
    }


def _save_popup_from_form(popup):
    headline = (request.form.get("headline") or "").strip()
    description = (request.form.get("description") or "").strip()
    additional_info = (request.form.get("additional_info") or "").strip()
    button_text = (request.form.get("button_text") or "").strip()
    button_url_raw = (request.form.get("button_url") or "").strip()
    frequency = (request.form.get("frequency") or "once_session").strip()

    if not headline or len(headline) > 140:
        raise ValueError("Add a headline of 1–140 characters.")
    if len(description) > 1000 or len(additional_info) > 3000:
        raise ValueError("The popup description or additional information is too long.")
    if len(button_text) > 70:
        raise ValueError("Button text must be 70 characters or fewer.")
    if frequency not in ALLOWED_FREQUENCIES:
        raise ValueError("Choose a valid popup display frequency.")
    if bool(button_text) != bool(button_url_raw):
        raise ValueError("Add both the button text and destination URL, or leave both empty.")
    button_url = _safe_destination(button_url_raw)

    starts_at = _parse_site_datetime(request.form.get("starts_at"))
    expires_at = _parse_site_datetime(request.form.get("expires_at"))
    if starts_at and expires_at and expires_at <= starts_at:
        raise ValueError("The expiration date must be after the scheduled publication date.")

    upload = request.files.get("popup_image")
    new_image_path = _store_popup_image(upload) if upload and upload.filename else None
    old_image_path = popup.image_path if popup else None

    if popup is None:
        popup = WebsitePopup(created_by=current_user.id)
        db.session.add(popup)

    popup.headline = headline
    popup.description = description
    popup.additional_info = additional_info
    popup.button_text = button_text
    popup.button_url = button_url
    popup.frequency = frequency
    popup.starts_at = starts_at
    popup.expires_at = expires_at
    popup.is_enabled = request.form.get("is_enabled") == "yes"
    popup.is_published = request.form.get("submit_action") == "publish"

    if new_image_path:
        popup.image_path = new_image_path
    elif request.form.get("remove_image") == "yes":
        popup.image_path = None

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        if new_image_path:
            _remove_popup_image(new_image_path)
        raise

    if old_image_path and old_image_path != popup.image_path:
        _remove_popup_image(old_image_path)
    return popup


@bp.get("/popups")
@login_required
@role_required("popups")
def popups():
    rows = WebsitePopup.query.order_by(WebsitePopup.updated_at.desc(), WebsitePopup.id.desc()).all()
    return render_template("admin/popups.html", popups=rows, format_site_datetime=_format_site_datetime,
                           timezone_label=getattr(_site_timezone(), "key", "UTC"))


@bp.route("/popups/new", methods=["GET", "POST"])
@login_required
@role_required("popups")
def popup_new():
    if request.method == "POST":
        try:
            popup = _save_popup_from_form(None)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("admin.popup_new"))
        except Exception:
            current_app.logger.exception("Popup creation failed")
            flash("The popup could not be saved. Please try again.", "error")
            return redirect(url_for("admin.popup_new"))
        audit("popup.created", "website_popup", popup.id, f"Created popup: {popup.headline}")
        db.session.commit()
        flash("Popup published." if popup.is_published else "Popup saved as a draft.", "success")
        return redirect(url_for("admin.popup_edit", popup_id=popup.id))
    return render_template("admin/popup-form.html", **_editor_values())


@bp.route("/popups/<int:popup_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("popups")
def popup_edit(popup_id):
    popup = db.session.get(WebsitePopup, popup_id) or abort(404)
    if request.method == "POST":
        try:
            popup = _save_popup_from_form(popup)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("admin.popup_edit", popup_id=popup.id))
        except Exception:
            current_app.logger.exception("Popup update failed")
            flash("The popup could not be updated. Please try again.", "error")
            return redirect(url_for("admin.popup_edit", popup_id=popup.id))
        audit("popup.updated", "website_popup", popup.id, f"Updated popup: {popup.headline}")
        db.session.commit()
        flash("Popup published." if popup.is_published else "Popup saved as a draft.", "success")
        return redirect(url_for("admin.popup_edit", popup_id=popup.id))
    return render_template("admin/popup-form.html", **_editor_values(popup))


@bp.post("/popups/<int:popup_id>/publication")
@login_required
@role_required("popups")
def popup_publication(popup_id):
    popup = db.session.get(WebsitePopup, popup_id) or abort(404)
    action = request.form.get("action")
    if action == "publish":
        popup.is_published = True
        audit("popup.published", "website_popup", popup.id, f"Published popup: {popup.headline}")
        flash("Popup is published. It will appear when its schedule and display settings allow it.", "success")
    elif action == "unpublish":
        popup.is_published = False
        audit("popup.unpublished", "website_popup", popup.id, f"Unpublished popup: {popup.headline}")
        flash("Popup unpublished. It will no longer appear on the public website.", "success")
    else:
        abort(400)
    db.session.commit()
    return redirect(url_for("admin.popups"))


@bp.post("/popups/<int:popup_id>/delete")
@login_required
@role_required("popups")
def popup_delete(popup_id):
    popup = db.session.get(WebsitePopup, popup_id) or abort(404)
    image_path = popup.image_path
    title = popup.headline
    audit("popup.deleted", "website_popup", popup.id, f"Deleted popup: {title}")
    db.session.delete(popup)
    db.session.commit()
    _remove_popup_image(image_path)
    flash("Popup deleted.", "success")
    return redirect(url_for("admin.popups"))
