import csv
import io
import re
from datetime import datetime, date, timedelta
from functools import wraps

from flask import (abort, flash, redirect, render_template, request, url_for, Response,
                   current_app, send_file, session)
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import or_, func
from werkzeug.security import check_password_hash

from extensions import db, limiter
from models import (AdminUser, AdminAccess, AdminActivityLog, Enquiry, LeadProfile,
                    LeadActivity, LeadTask, PortfolioProject, NewsletterSubscriber,
                    SubscriberSuppression, SubscriberConsentEvent, Notification,
                    CampaignRecipient, NewsletterCampaign)
from app.admin import bp
from app.admin.permissions import role_required, current_role, ROLE_LABELS
from services.email_provider import send_email, provider_configuration

STATUSES = ["New", "Pending", "In progress", "Completed", "Archived"]
PIPELINE_STAGES = ["New Lead", "Contacted", "Consultation Scheduled", "Proposal Sent", "Negotiation", "Won", "Lost", "Archived"]
PRIORITIES = ["Low", "Normal", "High", "Urgent"]
CATEGORIES = ["School branding", "Website concept", "Admission experience", "Digital campaign", "School technology", "Other"]


def audit(action, object_type="", object_id="", summary=""):
    actor_id = current_user.id if current_user.is_authenticated else None
    db.session.add(AdminActivityLog(actor_id=actor_id, action=action, object_type=object_type,
                                    object_id=str(object_id or ""), summary=(summary or "")[:500]))


def make_slug(value):
    value = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return value[:160] or "project"


def safe_image_path(value):
    value = (value or "").strip()
    if value.startswith(("images/", "uploads/")) and ".." not in value and "\\" not in value:
        return value
    if value.startswith("https://") and len(value) <= 500:
        return value
    return "images/students-together.jpg"


def parse_datetime_local(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def legacy_status_for_stage(stage):
    if stage == "New Lead":
        return "New"
    if stage == "Won":
        return "Completed"
    if stage in {"Lost", "Archived"}:
        return "Archived"
    return "In progress"


def ensure_lead_profile(enquiry):
    profile = LeadProfile.query.filter_by(enquiry_id=enquiry.id).first()
    if profile:
        return profile
    stage_map = {"New": "New Lead", "Pending": "Contacted", "In progress": "Consultation Scheduled",
                 "Completed": "Won", "Archived": "Archived"}
    profile = LeadProfile(enquiry_id=enquiry.id, stage=stage_map.get(enquiry.status, "New Lead"))
    db.session.add(profile)
    db.session.flush()
    return profile


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard"))
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = AdminUser.query.filter_by(username=username).first()
        access = AdminAccess.query.filter_by(user_id=user.id).first() if user else None
        if user and user.check_password(password) and (not access or access.is_active):
            if access is None:
                access = AdminAccess(user_id=user.id, role="super_admin", is_active=True, session_version=1)
                db.session.add(access)
                db.session.flush()
            user.last_login_at = datetime.utcnow()
            db.session.commit()
            login_user(user, remember=False, fresh=True)
            session["edurise_admin_session_version"] = access.session_version
            audit("login", "admin", user.id, f"{username} signed in")
            db.session.commit()
            next_url = request.args.get("next", "")
            if next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("admin.dashboard"))
        flash("The username or password was not recognised, or the account is inactive.", "error")
    return render_template("admin/login.html")


@bp.post("/logout")
@login_required
def logout():
    audit("logout", "admin", current_user.id, f"{current_user.username} signed out")
    db.session.commit()
    logout_user()
    flash("You have been signed out.", "success")
    return redirect(url_for("admin.login"))


@bp.get("/")
@login_required
@role_required("dashboard")
def dashboard():
    period = (request.args.get("period") or "30d").strip()
    now = datetime.utcnow()
    starts = {
        "today": datetime.combine(now.date(), datetime.min.time()),
        "7d": now - timedelta(days=7),
        "30d": now - timedelta(days=30),
        "90d": now - timedelta(days=90),
        "year": datetime(now.year, 1, 1),
    }
    if period == "custom":
        try:
            start_date = datetime.strptime(request.args.get("start", ""), "%Y-%m-%d")
            end_date = datetime.strptime(request.args.get("end", ""), "%Y-%m-%d") + timedelta(days=1)
            if end_date <= start_date or (end_date - start_date).days > 366:
                raise ValueError
            date_from, date_to = start_date, end_date
        except ValueError:
            date_from, date_to, period = starts["30d"], now + timedelta(seconds=1), "30d"
    else:
        date_from, date_to = starts.get(period, starts["30d"]), now + timedelta(seconds=1)
    base_query = Enquiry.query.filter(Enquiry.created_at >= date_from, Enquiry.created_at < date_to)
    counts = {
        "total": Enquiry.query.count(),
        "period": base_query.count(),
        "new": Enquiry.query.filter_by(status="New").count(),
        "pending": Enquiry.query.filter_by(status="Pending").count(),
        "in_progress": Enquiry.query.filter_by(status="In progress").count(),
        "completed": Enquiry.query.filter_by(status="Completed").count(),
        "archived": Enquiry.query.filter_by(status="Archived").count(),
    }
    subscriber_total = NewsletterSubscriber.query.count()
    active_subscribers = NewsletterSubscriber.query.filter_by(active=True).count()
    suppressed_count = SubscriberSuppression.query.count()
    campaign_count = NewsletterCampaign.query.count()
    accepted_emails = CampaignRecipient.query.filter(CampaignRecipient.status.in_(["accepted", "delivered"])).count()
    delivered_emails = CampaignRecipient.query.filter_by(status="delivered").count()
    failed_emails = CampaignRecipient.query.filter_by(status="failed").count()
    project_count = PortfolioProject.query.count()
    latest = Enquiry.query.order_by(Enquiry.created_at.desc()).limit(7).all()
    activities = AdminActivityLog.query.order_by(AdminActivityLog.created_at.desc()).limit(10).all()

    month_labels, month_values, subscriber_month_values = [], [], []
    for offset in range(5, -1, -1):
        month_date = (now.replace(day=1) - timedelta(days=offset * 28)).replace(day=1)
        next_month = (month_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        month_labels.append(month_date.strftime("%b"))
        month_values.append(Enquiry.query.filter(Enquiry.created_at >= month_date, Enquiry.created_at < next_month).count())
        subscriber_month_values.append(SubscriberConsentEvent.query.filter(
            SubscriberConsentEvent.event.in_(["subscribed", "confirmed"]),
            SubscriberConsentEvent.created_at >= month_date,
            SubscriberConsentEvent.created_at < next_month,
        ).count())
    requested_services = db.session.query(Enquiry.enquiry_type, func.count(Enquiry.id)).group_by(Enquiry.enquiry_type).order_by(func.count(Enquiry.id).desc()).limit(6).all()
    service_values = [{"label": label or "Not specified", "value": value} for label, value in requested_services]
    stage_values = [
        {"label": label, "value": Enquiry.query.filter_by(status=status).count()}
        for label, status in [("New", "New"), ("Pending", "Pending"), ("In progress", "In progress"),
                              ("Completed", "Completed"), ("Archived", "Archived")]
    ]
    return render_template("admin/dashboard.html", counts=counts, latest=latest, activities=activities,
                           subscriber_count=active_subscribers, subscriber_total=subscriber_total,
                           suppressed_count=suppressed_count, project_count=project_count,
                           campaign_count=campaign_count, accepted_emails=accepted_emails,
                           delivered_emails=delivered_emails, failed_emails=failed_emails,
                           month_labels=month_labels, month_values=month_values,
                           subscriber_month_values=subscriber_month_values, service_values=service_values,
                           stage_values=stage_values,
                           period=period, date_from=date_from.date(), date_to=(date_to - timedelta(seconds=1)).date())


@bp.get("/enquiries")
@login_required
@role_required("crm")
def enquiries():
    search = (request.args.get("q") or "").strip()[:120]
    status = (request.args.get("status") or "").strip()
    service = (request.args.get("service") or "").strip()[:100]
    location = (request.args.get("location") or "").strip()[:120]
    category = (request.args.get("category") or "").strip()[:80]
    date_from_value = (request.args.get("date_from") or "").strip()
    date_to_value = (request.args.get("date_to") or "").strip()
    sort = (request.args.get("sort") or "newest").strip()
    stage = (request.args.get("stage") or "").strip()
    query = Enquiry.query
    if search:
        pattern = f"%{search}%"
        query = query.filter(or_(Enquiry.full_name.ilike(pattern), Enquiry.email.ilike(pattern), Enquiry.school_name.ilike(pattern), Enquiry.location.ilike(pattern)))
    if status in STATUSES:
        query = query.filter_by(status=status)
    if service:
        query = query.filter(Enquiry.services.ilike(f"%{service}%"))
    if location:
        query = query.filter(Enquiry.location.ilike(f"%{location}%"))
    if category:
        query = query.filter(Enquiry.school_category.ilike(f"%{category}%"))
    if date_from_value:
        try:
            query = query.filter(Enquiry.created_at >= datetime.strptime(date_from_value, "%Y-%m-%d"))
        except ValueError:
            date_from_value = ""
    if date_to_value:
        try:
            query = query.filter(Enquiry.created_at < datetime.strptime(date_to_value, "%Y-%m-%d") + timedelta(days=1))
        except ValueError:
            date_to_value = ""
    if stage in PIPELINE_STAGES:
        query = query.join(LeadProfile, LeadProfile.enquiry_id == Enquiry.id).filter(LeadProfile.stage == stage)
    order_by = {
        "newest": Enquiry.created_at.desc(),
        "oldest": Enquiry.created_at.asc(),
        "name": Enquiry.full_name.asc(),
    }.get(sort, Enquiry.created_at.desc())
    page = max(1, request.args.get("page", 1, type=int))
    rows = query.order_by(order_by).paginate(page=page, per_page=20, error_out=False)
    profiles = {p.enquiry_id: p for p in LeadProfile.query.filter(LeadProfile.enquiry_id.in_([r.id for r in rows.items])).all()} if rows.items else {}
    return render_template("admin/enquiries.html", enquiries=rows, statuses=STATUSES,
                           selected_status=status, selected_stage=stage, search=search,
                           service=service, location=location, category=category,
                           date_from=date_from_value, date_to=date_to_value, sort=sort,
                           stages=PIPELINE_STAGES, profiles=profiles)


@bp.post("/enquiries/bulk")
@login_required
@role_required("crm")
def enquiry_bulk():
    ids = [int(value) for value in request.form.getlist("enquiry_ids") if str(value).isdigit()]
    ids = list(dict.fromkeys(ids))[:100]
    action = request.form.get("bulk_action")
    if not ids or action not in {"archive", "status"}:
        flash("Select at least one enquiry and a valid bulk action.", "error")
        return redirect(url_for("admin.enquiries"))
    rows = Enquiry.query.filter(Enquiry.id.in_(ids)).all()
    status = (request.form.get("bulk_status") or "").strip()
    if action == "status" and status not in STATUSES:
        flash("Choose a valid status for the selected enquiries.", "error")
        return redirect(url_for("admin.enquiries"))
    for row in rows:
        row.status = "Archived" if action == "archive" else status
        profile = ensure_lead_profile(row)
        status_stage = {"New": "New Lead", "Pending": "Contacted", "In progress": "Consultation Scheduled",
                        "Completed": "Won", "Archived": "Archived"}
        profile.stage = status_stage.get(row.status, "New Lead")
        audit("enquiry.bulk_update", "enquiry", row.id, f"Bulk update set {row.full_name} to {row.status}")
    db.session.commit()
    flash(f"Updated {len(rows)} enquiry record(s).", "success")
    return redirect(url_for("admin.enquiries"))


@bp.get("/enquiries/export.csv")
@login_required
@role_required("reports")
def enquiry_export():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Name", "Email", "Phone", "School", "Location", "Category", "Stage", "Enquiry Type", "Services", "Status", "Created UTC"])
    for row in Enquiry.query.order_by(Enquiry.created_at.desc()).yield_per(500):
        writer.writerow([row.id, row.full_name, row.email, row.phone, row.school_name, row.location, row.school_category,
                         row.school_stage, row.enquiry_type, row.services, row.status, row.created_at.isoformat()])
    audit("export", "enquiries", "all", "Exported enquiry CSV")
    db.session.commit()
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=edurise-enquiries.csv"})


@bp.route("/enquiries/<int:enquiry_id>", methods=["GET", "POST"])
@login_required
@role_required("crm")
def enquiry_detail(enquiry_id):
    enquiry = Enquiry.query.get_or_404(enquiry_id)
    profile = ensure_lead_profile(enquiry)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "update":
            stage = (request.form.get("stage") or profile.stage).strip()
            priority = (request.form.get("priority") or profile.priority).strip()
            if stage not in PIPELINE_STAGES or priority not in PRIORITIES:
                flash("Choose a valid lead stage and priority.", "error")
            else:
                old_stage = profile.stage
                profile.stage = stage
                profile.priority = priority
                profile.source = (request.form.get("source") or profile.source).strip()[:100]
                profile.tags = (request.form.get("tags") or "").strip()[:500]
                follow_up_value = parse_datetime_local(request.form.get("follow_up_at"))
                if profile.follow_up_at != follow_up_value:
                    profile.follow_up_reminder_sent_at = None
                profile.follow_up_at = follow_up_value
                assigned = request.form.get("assigned_admin_id", "").strip()
                profile.assigned_admin_id = int(assigned) if assigned.isdigit() and AdminUser.query.get(int(assigned)) else None
                enquiry.status = legacy_status_for_stage(stage)
                note = (request.form.get("internal_note") or "").strip()[:2000]
                if note:
                    stamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
                    entry = f"[{stamp}] {current_user.username}: {note}"
                    enquiry.internal_notes = (enquiry.internal_notes + "\n" + entry).strip()
                    db.session.add(LeadActivity(enquiry_id=enquiry.id, actor_admin_id=current_user.id, activity_type="note", body=note))
                if old_stage != stage:
                    db.session.add(LeadActivity(enquiry_id=enquiry.id, actor_admin_id=current_user.id, activity_type="stage", body=f"Lead moved from {old_stage} to {stage}."))
                audit("enquiry.updated", "enquiry", enquiry.id, f"Updated lead {enquiry.full_name}: {stage}")
                db.session.commit()
                flash("Lead record updated.", "success")
                return redirect(url_for("admin.enquiry_detail", enquiry_id=enquiry.id))
        elif action == "activity":
            activity_type = request.form.get("activity_type", "note")
            body = (request.form.get("body") or "").strip()[:3000]
            if activity_type not in {"note", "call", "meeting", "email", "whatsapp"} or not body:
                flash("Add a valid interaction note.", "error")
            else:
                db.session.add(LeadActivity(enquiry_id=enquiry.id, actor_admin_id=current_user.id, activity_type=activity_type, body=body))
                audit("lead.activity", "enquiry", enquiry.id, f"Recorded {activity_type} for {enquiry.full_name}")
                db.session.commit()
                flash("Contact history updated.", "success")
                return redirect(url_for("admin.enquiry_detail", enquiry_id=enquiry.id))
        elif action == "task":
            title = (request.form.get("task_title") or "").strip()[:180]
            due_at = parse_datetime_local(request.form.get("task_due_at"))
            if not title or not due_at:
                flash("A task title and valid follow-up date are required.", "error")
            else:
                db.session.add(LeadTask(enquiry_id=enquiry.id, title=title, due_at=due_at, assigned_admin_id=current_user.id))
                db.session.add(Notification(user_id=current_user.id, title="Follow-up scheduled", body=f"{title} · {enquiry.full_name}", category="follow_up", target_url=url_for("admin.enquiry_detail", enquiry_id=enquiry.id)))
                audit("lead.task_created", "enquiry", enquiry.id, f"Created follow-up task: {title}")
                db.session.commit()
                flash("Follow-up task created.", "success")
                return redirect(url_for("admin.enquiry_detail", enquiry_id=enquiry.id))
        elif action == "complete_task":
            task_id = request.form.get("task_id", type=int)
            task = LeadTask.query.filter_by(id=task_id, enquiry_id=enquiry.id).first_or_404()
            task.status = "completed"
            task.completed_at = datetime.utcnow()
            db.session.commit()
            flash("Follow-up marked complete.", "success")
            return redirect(url_for("admin.enquiry_detail", enquiry_id=enquiry.id))
        elif action == "email":
            subject = (request.form.get("email_subject") or "").strip()[:220]
            body = (request.form.get("email_body") or "").strip()[:5000]
            if not subject or not body:
                flash("Enter an email subject and message.", "error")
            else:
                try:
                    escaped = body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
                    send_email(current_app, to_email=enquiry.email, subject=subject,
                               html_body=f"<div style='font-family:Arial,sans-serif;line-height:1.7'>{escaped}</div>", text_body=body)
                    db.session.add(LeadActivity(enquiry_id=enquiry.id, actor_admin_id=current_user.id, activity_type="email", body=f"Email sent: {subject}"))
                    audit("lead.email_sent", "enquiry", enquiry.id, f"Sent direct enquiry response to {enquiry.email}")
                    db.session.commit()
                    flash("Email accepted by the configured provider.", "success")
                except Exception as exc:
                    flash(f"Email could not be sent: {str(exc)[:240]}", "error")
        elif action == "delete":
            audit("enquiry.deleted", "enquiry", enquiry.id, f"Deleted enquiry {enquiry.full_name}")
            db.session.delete(enquiry)
            db.session.commit()
            flash("Enquiry deleted.", "success")
            return redirect(url_for("admin.enquiries"))
    activities = LeadActivity.query.filter_by(enquiry_id=enquiry.id).order_by(LeadActivity.created_at.desc()).limit(100).all()
    tasks = LeadTask.query.filter_by(enquiry_id=enquiry.id).order_by(LeadTask.status.asc(), LeadTask.due_at.asc()).all()
    admins = AdminUser.query.order_by(AdminUser.username.asc()).all()
    return render_template("admin/enquiry-detail.html", enquiry=enquiry, statuses=STATUSES,
                           profile=profile, stages=PIPELINE_STAGES, priorities=PRIORITIES,
                           activities=activities, tasks=tasks, admins=admins)


@bp.get("/projects")
@login_required
@role_required("portfolio")
def projects():
    rows = PortfolioProject.query.order_by(PortfolioProject.created_at.desc()).all()
    return render_template("admin/projects.html", projects=rows)


@bp.route("/projects/new", methods=["GET", "POST"])
@bp.route("/projects/<int:project_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("portfolio")
def project_form(project_id=None):
    project = PortfolioProject.query.get_or_404(project_id) if project_id else None
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()[:150]
        category = (request.form.get("category") or "Other").strip()
        description = (request.form.get("description") or "").strip()[:3000]
        label = (request.form.get("label") or "Concept project").strip()[:60]
        image_path = safe_image_path(request.form.get("image_path"))
        featured = request.form.get("featured") == "yes"
        if not title or not description or category not in CATEGORIES:
            flash("Add a title, description and valid category.", "error")
        else:
            slug = make_slug(request.form.get("slug") or title)
            existing = PortfolioProject.query.filter_by(slug=slug).first()
            if existing and (not project or existing.id != project.id):
                slug = f"{slug}-{int(datetime.utcnow().timestamp())}"
            if project is None:
                project = PortfolioProject(title=title, slug=slug, category=category, description=description, image_path=image_path, label=label, featured=featured)
                db.session.add(project)
            else:
                project.title = title
                project.slug = slug
                project.category = category
                project.description = description
                project.image_path = image_path
                project.label = label
                project.featured = featured
            audit("portfolio.saved", "portfolio", project.id or "new", f"Saved portfolio entry {title}")
            db.session.commit()
            flash("Portfolio entry saved.", "success")
            return redirect(url_for("admin.projects"))
    return render_template("admin/project-form.html", project=project, categories=CATEGORIES)


@bp.post("/projects/<int:project_id>/delete")
@login_required
@role_required("portfolio")
def project_delete(project_id):
    project = PortfolioProject.query.get_or_404(project_id)
    audit("portfolio.deleted", "portfolio", project.id, f"Deleted portfolio entry {project.title}")
    db.session.delete(project)
    db.session.commit()
    flash("Portfolio entry deleted.", "success")
    return redirect(url_for("admin.projects"))


@bp.get("/subscribers")
@login_required
@role_required("marketing")
def subscribers():
    search = (request.args.get("q") or "").strip()[:180]
    status = (request.args.get("status") or "active").strip()
    query = NewsletterSubscriber.query
    if search:
        query = query.filter(NewsletterSubscriber.email.ilike(f"%{search}%"))
    if status == "active":
        query = query.filter_by(active=True)
    elif status == "unsubscribed":
        query = query.filter_by(active=False)
    elif status == "suppressed":
        query = query.filter(NewsletterSubscriber.email.in_(db.session.query(SubscriberSuppression.email)))
    page = max(1, request.args.get("page", 1, type=int))
    rows = query.order_by(NewsletterSubscriber.consented_at.desc()).paginate(page=page, per_page=30, error_out=False)
    suppressed_rows = SubscriberSuppression.query.all()
    suppressed_emails = {row.email for row in suppressed_rows}
    latest_consent = {}
    for event in SubscriberConsentEvent.query.order_by(SubscriberConsentEvent.created_at.desc()).all():
        latest_consent.setdefault(event.email, event.event)
    pending_emails = {email for email, event in latest_consent.items() if event == "pending_confirmation"}
    return render_template("admin/subscribers.html", subscribers=rows, search=search, selected_status=status,
                           total=NewsletterSubscriber.query.count(), active=NewsletterSubscriber.query.filter_by(active=True).count(),
                           inactive=NewsletterSubscriber.query.filter_by(active=False).count(), suppressed=SubscriberSuppression.query.count(),
                           suppressed_emails=suppressed_emails, pending_emails=pending_emails,
                           suppression_map={row.email: row.reason for row in suppressed_rows})
