import io
import os
import re
import sqlite3
import tempfile
from datetime import datetime

from flask import current_app, flash, redirect, render_template, request, url_for, Response, send_file, abort, session
from flask_login import current_user, login_required
from sqlalchemy import text
from werkzeug.utils import secure_filename
from PIL import Image, UnidentifiedImageError

from extensions import db
from models import AdminUser, AdminAccess, AdminActivityLog, Notification, NewsletterCampaign, CampaignRecipient, Enquiry, NewsletterSubscriber, SiteSetting
from app.admin import bp
from app.admin.permissions import role_required, ROLE_LABELS
from app.admin.routes import audit
from services.email_provider import provider_configuration
from services.settings import get_setting, get_boolean_setting, save_setting

ALLOWED_ROLES = set(ROLE_LABELS)
ALLOWED_IMAGE_FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}


@bp.get("/notifications")
@login_required
@role_required("notifications")
def notifications():
    rows = Notification.query.filter((Notification.user_id == current_user.id) | (Notification.user_id.is_(None))).order_by(Notification.created_at.desc()).limit(100).all()
    return render_template("admin/notifications.html", notifications=rows)


@bp.post("/notifications/<int:notification_id>/read")
@login_required
@role_required("notifications")
def notification_read(notification_id):
    row = Notification.query.filter(
        Notification.id == notification_id,
        (Notification.user_id == current_user.id) | (Notification.user_id.is_(None)),
    ).first_or_404()
    row.read_at = datetime.utcnow()
    db.session.commit()
    target = (request.form.get("next") or "").strip()
    if not target.startswith("/") or target.startswith("//"):
        target = url_for("admin.notifications")
    return redirect(target)


@bp.get("/settings")
@login_required
@role_required("settings")
def settings():
    try:
        db.session.execute(text("SELECT 1"))
        database_status = "Connected"
    except Exception:
        db.session.rollback()
        database_status = "Unavailable"
    pending_jobs = CampaignRecipient.query.filter_by(status="queued").count()
    failed_jobs = CampaignRecipient.query.filter_by(status="failed").count()
    provider = provider_configuration(current_app)
    site_values = {
        "business_name": get_setting("business_name", "EduRise"),
        "official_email": get_setting("official_email", current_app.config.get("CONTACT_EMAIL", "")),
        "official_phone": get_setting("official_phone", current_app.config.get("CONTACT_PHONE", "")),
        "whatsapp_number": get_setting("whatsapp_number", current_app.config.get("WHATSAPP_NUMBER", "")),
        "contact_location": get_setting("contact_location", current_app.config.get("CONTACT_LOCATION", "Nigeria")),
        "homepage_announcement": get_setting("homepage_announcement", ""),
        "newsletter_footer": get_setting("newsletter_footer", "EduRise — Digital Foundations. Stronger Schools."),
        "newsletter_double_opt_in": get_boolean_setting("newsletter_double_opt_in", current_app.config.get("NEWSLETTER_DOUBLE_OPT_IN", False)),
        "default_audience": get_setting("default_newsletter_audience", "all_active"),
    }
    return render_template("admin/settings.html", database_status=database_status, pending_jobs=pending_jobs,
                           failed_jobs=failed_jobs, provider=provider, site_values=site_values,
                           app_version=current_app.config.get("APP_VERSION", "1.1"))


@bp.post("/settings/business")
@login_required
@role_required("business_settings")
def update_business_settings():
    business_name = (request.form.get("business_name") or "EduRise").strip()[:100] or "EduRise"
    official_email = (request.form.get("official_email") or "").strip().lower()[:254]
    official_phone = (request.form.get("official_phone") or "").strip()[:40]
    whatsapp_number = "".join(ch for ch in (request.form.get("whatsapp_number") or "") if ch.isdigit())[:15]
    contact_location = (request.form.get("contact_location") or "").strip()[:180]
    announcement = (request.form.get("homepage_announcement") or "").strip()[:280]
    footer = (request.form.get("newsletter_footer") or "").strip()[:500]
    audience = (request.form.get("default_audience") or "all_active").strip()
    double_opt_in = "true" if request.form.get("newsletter_double_opt_in") == "yes" else "false"
    if official_email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}", official_email):
        flash("Enter a valid official business email address.", "error")
        return redirect(url_for("admin.settings"))
    if whatsapp_number and not 8 <= len(whatsapp_number) <= 15:
        flash("WhatsApp number must contain 8–15 digits including country code.", "error")
        return redirect(url_for("admin.settings"))
    if audience not in {"all_active", "recent_30", "recent_90"}:
        flash("Choose a valid default newsletter audience.", "error")
        return redirect(url_for("admin.settings"))
    values = {
        "business_name": business_name,
        "official_email": official_email,
        "official_phone": official_phone,
        "whatsapp_number": whatsapp_number,
        "contact_location": contact_location,
        "homepage_announcement": announcement,
        "newsletter_footer": footer,
        "newsletter_double_opt_in": double_opt_in,
        "default_newsletter_audience": audience,
    }
    for key, value in values.items():
        save_setting(key, value)
    audit("site_settings.updated", "site_settings", "business", "Updated business identity, homepage announcement and newsletter preferences")
    db.session.commit()
    flash("Business and newsletter settings saved. The homepage announcement is now published if text was entered.", "success")
    return redirect(url_for("admin.settings"))


@bp.post("/settings/password")
@login_required
def change_password():
    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""
    confirm_password = request.form.get("confirm_password") or ""
    if not current_user.check_password(current_password):
        flash("Your current password was not recognised.", "error")
    elif len(new_password) < 12 or new_password != confirm_password:
        flash("Use a matching password of at least 12 characters.", "error")
    else:
        current_user.set_password(new_password)
        access = AdminAccess.query.filter_by(user_id=current_user.id).first()
        if access is None:
            access = AdminAccess(user_id=current_user.id, role="super_admin", is_active=True, session_version=1)
            db.session.add(access)
        access.session_version += 1
        audit("password.changed", "admin", current_user.id, f"Password changed for {current_user.username}; prior sessions revoked")
        db.session.commit()
        from flask_login import logout_user
        logout_user()
        session.pop("edurise_admin_session_version", None)
        flash("Password updated. All administrator sessions have been revoked; sign in again.", "success")
    return redirect(url_for("admin.settings"))


@bp.get("/team")
@login_required
@role_required("team")
def team():
    users = AdminUser.query.order_by(AdminUser.created_at.asc()).all()
    access_rows = {item.user_id: item for item in AdminAccess.query.all()}
    return render_template("admin/team.html", users=users, access_rows=access_rows, roles=ROLE_LABELS)


@bp.post("/team/new")
@login_required
@role_required("team")
def team_create():
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    role = (request.form.get("role") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", username) or len(password) < 12 or role not in ALLOWED_ROLES:
        flash("Use a valid username, a password of at least 12 characters and a valid role.", "error")
    elif AdminUser.query.filter_by(username=username).first():
        flash("That username is already in use.", "error")
    else:
        user = AdminUser(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
        db.session.add(AdminAccess(user_id=user.id, role=role, is_active=True))
        audit("admin.created", "admin", user.id, f"Created administrator {username} with role {role}")
        db.session.commit()
        flash("Administrator account created.", "success")
    return redirect(url_for("admin.team"))


@bp.post("/team/<int:user_id>/access")
@login_required
@role_required("team")
def team_access(user_id):
    user = AdminUser.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You cannot change your own access from this page.", "error")
        return redirect(url_for("admin.team"))
    role = (request.form.get("role") or "").strip()
    active = request.form.get("active") == "yes"
    if role not in ALLOWED_ROLES:
        flash("Choose a valid role.", "error")
    else:
        access = AdminAccess.query.filter_by(user_id=user.id).first()
        if access is None:
            access = AdminAccess(user_id=user.id)
            db.session.add(access)
        access.role, access.is_active = role, active
        access.session_version += 1  # Revoke all previously issued administrator sessions.
        audit("admin.access_changed", "admin", user.id, f"Updated administrator {user.username}: {role}, active={active}")
        db.session.commit()
        flash("Administrator permissions updated.", "success")
    return redirect(url_for("admin.team"))


@bp.get("/reports")
@login_required
@role_required("reports")
def reports():
    total = Enquiry.query.count()
    active = NewsletterSubscriber.query.filter_by(active=True).count()
    campaigns = NewsletterCampaign.query.count()
    queued = CampaignRecipient.query.filter_by(status="queued").count()
    accepted = CampaignRecipient.query.filter_by(status="accepted").count()
    delivered = CampaignRecipient.query.filter_by(status="delivered").count()
    failed = CampaignRecipient.query.filter_by(status="failed").count()
    return render_template("admin/reports.html", total=total, active=active, campaigns=campaigns,
                           queued=queued, accepted=accepted, delivered=delivered, failed=failed)


@bp.get("/media")
@login_required
@role_required("portfolio")
def media_library():
    upload_dir = os.path.join(current_app.static_folder, "uploads")
    os.makedirs(upload_dir, exist_ok=True)
    q = (request.args.get("q") or "").strip().lower()
    files = []
    for name in sorted(os.listdir(upload_dir)):
        path = os.path.join(upload_dir, name)
        if not os.path.isfile(path) or (q and q not in name.lower()):
            continue
        try:
            with Image.open(path) as im:
                width, height = im.size
                fmt = im.format
            size = os.path.getsize(path)
            files.append({"name": name, "width": width, "height": height, "format": fmt, "size": size})
        except (UnidentifiedImageError, OSError):
            continue
    return render_template("admin/media.html", files=files, search=q)


@bp.post("/media/upload")
@login_required
@role_required("portfolio")
def media_upload():
    file = request.files.get("media_file")
    if not file or not file.filename:
        flash("Choose an image to upload.", "error")
        return redirect(url_for("admin.media_library"))
    if len(file.read(5 * 1024 * 1024 + 1)) > 5 * 1024 * 1024:
        flash("Images must be 5 MB or smaller.", "error")
        return redirect(url_for("admin.media_library"))
    file.stream.seek(0)
    try:
        image = Image.open(file.stream)
        image.verify()
        fmt = image.format
    except (UnidentifiedImageError, OSError):
        flash("The uploaded file is not a supported valid image.", "error")
        return redirect(url_for("admin.media_library"))
    if fmt not in ALLOWED_IMAGE_FORMATS:
        flash("Use a JPEG, PNG or WebP image.", "error")
        return redirect(url_for("admin.media_library"))
    base = secure_filename(os.path.splitext(file.filename)[0])[:80] or "edurise-image"
    filename = f"{base}-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}{ALLOWED_IMAGE_FORMATS[fmt]}"
    upload_dir = os.path.join(current_app.static_folder, "uploads")
    os.makedirs(upload_dir, exist_ok=True)
    target = os.path.join(upload_dir, filename)
    file.stream.seek(0)
    with open(target, "wb") as destination:
        destination.write(file.read(5 * 1024 * 1024 + 1))
    audit("media.uploaded", "media", filename, f"Uploaded media asset {filename}")
    db.session.commit()
    flash("Image uploaded to the media library. Uploaded files are served as public website assets.", "success")
    return redirect(url_for("admin.media_library"))


@bp.post("/media/<filename>/delete")
@login_required
@role_required("portfolio")
def media_delete(filename):
    if secure_filename(filename) != filename or not re.fullmatch(r"[A-Za-z0-9_.-]+\.(jpg|png|webp)", filename, re.I):
        abort(400)
    project_ref = f"uploads/{filename}"
    from models import PortfolioProject
    if PortfolioProject.query.filter_by(image_path=project_ref).first():
        flash("This image is currently used by a portfolio entry and cannot be deleted.", "error")
        return redirect(url_for("admin.media_library"))
    path = os.path.join(current_app.static_folder, "uploads", filename)
    if os.path.isfile(path):
        os.remove(path)
        audit("media.deleted", "media", filename, f"Deleted unused media asset {filename}")
        db.session.commit()
        flash("Unused image deleted.", "success")
    return redirect(url_for("admin.media_library"))


@bp.post("/backup")
@login_required
@role_required("team")
def backup_database():
    uri = current_app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if not uri.startswith("sqlite:"):
        flash("This download backup is available for SQLite databases. Use your managed PostgreSQL provider's encrypted backup facility for production PostgreSQL.", "error")
        return redirect(url_for("admin.settings"))
    temp_path = None
    try:
        temp = tempfile.NamedTemporaryFile(prefix="edurise-backup-", suffix=".sqlite", delete=False)
        temp_path = temp.name
        temp.close()
        source = db.engine.raw_connection()
        target = sqlite3.connect(temp_path)
        try:
            source_driver = getattr(source, "driver_connection", source.connection)
            source_driver.backup(target)
        finally:
            target.close()
            source.close()
        with open(temp_path, "rb") as stream:
            payload = io.BytesIO(stream.read())
        payload.seek(0)
        audit("database.backup", "database", "sqlite", "Downloaded a SQLite database backup")
        db.session.commit()
        return send_file(payload, mimetype="application/vnd.sqlite3", as_attachment=True,
                         download_name=f"edurise-backup-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.sqlite")
    except Exception as exc:
        db.session.rollback()
        flash(f"Backup could not be created: {str(exc)[:240]}", "error")
        return redirect(url_for("admin.settings"))
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
