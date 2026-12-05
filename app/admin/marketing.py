import csv
import html
import io
import re
from datetime import datetime, timedelta

from flask import current_app, flash, redirect, render_template, request, url_for, Response, abort
from flask_login import current_user, login_required
from sqlalchemy import func

from extensions import db
from models import (NewsletterSubscriber, SubscriberSuppression, SubscriberConsentEvent,
                    NewsletterCampaign, CampaignRecipient, EmailTemplate, EmailAutomation,
                    AutomationExecution, AdminActivityLog, Notification)
from app.admin import bp
from app.admin.permissions import role_required
from app.admin.routes import audit
from services.email_provider import send_email, provider_configuration
from services.marketing import (active_eligible_subscribers, queue_campaign, sanitise_email_html,
                                html_to_text)
from services.settings import get_setting

EMAIL_TEMPLATES = {
    "Monthly newsletter": {
        "subject": "The EduRise monthly briefing",
        "preview": "Ideas and updates for building stronger schools.",
        "body": "<h1>Ideas for stronger schools</h1><p>Welcome to the EduRise monthly briefing. Each edition brings practical ideas for school founders, leaders and teams.</p><h2>In this edition</h2><ul><li>A useful school growth insight</li><li>A digital improvement worth considering</li><li>One practical next step for your school</li></ul><p>Thank you for being part of the EduRise community.</p>",
    },
    "School launch insights": {
        "subject": "Planning a stronger school launch",
        "preview": "A few foundations to think through before opening day.",
        "body": "<h1>Build your school launch on clear foundations</h1><p>A strong school launch is more than an opening date. It takes a clear identity, a useful digital presence and a thoughtful admissions journey.</p><h2>Start with the essentials</h2><p>Make it easy for families to understand your values, programmes, location and next steps.</p><p>EduRise helps schools bring those digital foundations together.</p>",
    },
    "School growth update": {
        "subject": "A digital growth note from EduRise",
        "preview": "Practical ways to make your school's digital presence work harder.",
        "body": "<h1>Make your digital presence more useful</h1><p>Your website, admissions information and communication channels should help families take the next step with confidence.</p><p>Review the questions families ask most often, then make the answers easy to find.</p><p>Stronger digital foundations create a clearer experience for everyone.</p>",
    },
}


def wrap_newsletter_body(content, preview_text="", footer_text="EduRise — Digital Foundations. Stronger Schools."):
    safe_content = sanitise_email_html(content)
    safe_preview = html.escape((preview_text or "")[:250])
    safe_footer = html.escape((footer_text or "EduRise — Digital Foundations. Stronger Schools.")[:500])
    return f'''<!doctype html><html><body style="margin:0;padding:24px;background:#f4f5f0;font-family:Arial,Helvetica,sans-serif;color:#101b2d">
      <span style="display:none!important;visibility:hidden;opacity:0;color:transparent;height:0;width:0;overflow:hidden">{safe_preview}</span>
      <div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #e7e9e1">
        <div style="padding:22px 28px;background:#101b2d;color:#ffffff;font-weight:bold;letter-spacing:2px">EDURISE</div>
        <div style="padding:30px 28px;line-height:1.7;font-size:15px">{safe_content}</div>
        <div style="padding:22px 28px;background:#f7f6f1;color:#727c8c;font-size:12px;line-height:1.6">
          <strong style="color:#101b2d">{safe_footer}</strong><br>
          You are receiving this email because you subscribed to EduRise updates.<br>
          <a href="{{{{unsubscribe_url}}}}" style="color:#536b24">Unsubscribe from future marketing emails</a>
        </div>
      </div></body></html>'''


def valid_email(value):
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}", value or ""))


@bp.post("/subscribers/import.csv")
@login_required
@role_required("marketing")
def subscriber_import():
    upload = request.files.get("subscriber_csv")
    if not upload or not upload.filename or not upload.filename.lower().endswith(".csv"):
        flash("Choose a CSV file for import.", "error")
        return redirect(url_for("admin.subscribers"))
    raw = upload.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        flash("Subscriber CSV files must be 2 MB or smaller.", "error")
        return redirect(url_for("admin.subscribers"))
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    except UnicodeDecodeError:
        flash("Upload a UTF-8 encoded CSV file.", "error")
        return redirect(url_for("admin.subscribers"))
    required = {"email", "consent", "consent_source", "consented_at"}
    if not reader.fieldnames or not required.issubset({h.strip().lower() for h in reader.fieldnames}):
        flash("CSV must include email, consent, consent_source and consented_at columns.", "error")
        return redirect(url_for("admin.subscribers"))
    imported = skipped = 0
    for index, row in enumerate(reader):
        if index >= 500:
            skipped += 1
            continue
        normalized = {str(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        email = normalized.get("email", "").lower()
        consent = normalized.get("consent", "").lower()
        source = normalized.get("consent_source", "")[:160]
        timestamp = normalized.get("consented_at", "")
        if not valid_email(email) or consent not in {"yes", "true", "1"} or not source or not timestamp:
            skipped += 1
            continue
        try:
            consented_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            skipped += 1
            continue
        if SubscriberSuppression.query.filter_by(email=email).first():
            skipped += 1
            continue
        subscriber = NewsletterSubscriber.query.filter_by(email=email).first()
        if subscriber and subscriber.active:
            skipped += 1
            continue
        if subscriber is None:
            subscriber = NewsletterSubscriber(email=email, active=True, consented_at=consented_at)
            db.session.add(subscriber)
            db.session.flush()
        else:
            subscriber.active = True
            subscriber.consented_at = consented_at
        db.session.add(SubscriberConsentEvent(
            subscriber_id=subscriber.id, email=email, event="subscribed",
            source=f"Verified CSV import: {source}"[:160], created_at=consented_at,
            ip_address=(request.remote_addr or "")[:64], user_agent=(request.user_agent.string or "")[:300],
        ))
        imported += 1
    audit("subscriber.imported", "subscriber", "csv", f"Imported {imported} consent-verified contacts; skipped {skipped}")
    db.session.commit()
    flash(f"Imported {imported} consent-verified subscriber(s); skipped {skipped} row(s) without adequate evidence or eligible status.", "success")
    return redirect(url_for("admin.subscribers"))


@bp.get("/subscribers/export.csv")
@login_required
@role_required("marketing")
def subscriber_export():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Email", "Active", "Consent date UTC", "Suppression reason"])
    for subscriber in NewsletterSubscriber.query.order_by(NewsletterSubscriber.consented_at.desc()).yield_per(500):
        suppression = SubscriberSuppression.query.filter_by(email=subscriber.email).first()
        if subscriber.active and not suppression:
            writer.writerow([subscriber.email, "active", subscriber.consented_at.isoformat(), ""])
    audit("export", "subscribers", "active", "Exported eligible active subscribers")
    db.session.commit()
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=edurise-active-subscribers.csv"})


@bp.post("/subscribers/<int:subscriber_id>/suppress")
@login_required
@role_required("marketing")
def subscriber_suppress(subscriber_id):
    subscriber = NewsletterSubscriber.query.get_or_404(subscriber_id)
    reason = (request.form.get("reason") or "manual").strip()
    if reason not in {"manual", "unsubscribe", "bounce", "complaint"}:
        abort(400)
    subscriber.active = False
    row = SubscriberSuppression.query.filter_by(email=subscriber.email).first()
    if row:
        row.reason = reason
        row.source = "Admin suppression"
    else:
        db.session.add(SubscriberSuppression(email=subscriber.email, reason=reason, source="Admin suppression"))
    db.session.add(SubscriberConsentEvent(subscriber_id=subscriber.id, email=subscriber.email, event="suppressed", source="Admin action"))
    CampaignRecipient.query.filter(CampaignRecipient.subscriber_id == subscriber.id,
                                   CampaignRecipient.status.in_(["queued", "scheduled"])).update(
        {"status": "suppressed", "error_message": "Suppressed by an administrator."}, synchronize_session=False)
    audit("subscriber.suppressed", "subscriber", subscriber.id, f"Suppressed {subscriber.email}")
    db.session.commit()
    flash("Subscriber suppressed from future marketing campaigns.", "success")
    return redirect(url_for("admin.subscribers"))


@bp.get("/campaigns")
@login_required
@role_required("marketing")
def campaigns():
    rows = NewsletterCampaign.query.order_by(NewsletterCampaign.created_at.desc()).limit(100).all()
    return render_template("admin/campaigns.html", campaigns=rows, provider=provider_configuration(current_app))


@bp.route("/campaigns/new", methods=["GET", "POST"])
@login_required
@role_required("marketing")
def campaign_new():
    templates = [
        {"name": name, **content}
        for name, content in EMAIL_TEMPLATES.items()
    ]
    templates.extend(
        {"name": row.name, "subject": row.subject, "preview": row.preview_text, "body": row.html_body}
        for row in EmailTemplate.query.order_by(EmailTemplate.name.asc()).all()
    )
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:160]
        subject = (request.form.get("subject") or "").strip()[:220]
        preview = (request.form.get("preview_text") or "").strip()[:250]
        sender_name = (request.form.get("sender_name") or current_app.config.get("MAIL_DEFAULT_NAME") or "EduRise").strip()[:120]
        sender_email = (request.form.get("sender_email") or current_app.config.get("MAIL_DEFAULT_SENDER") or "").strip()[:254]
        template_name = (request.form.get("template_name") or "").strip()
        raw_body = request.form.get("html_body") or ""
        footer_text = (request.form.get("footer_text") or get_setting("newsletter_footer", "EduRise — Digital Foundations. Stronger Schools.")).strip()[:500]
        if not raw_body and template_name in EMAIL_TEMPLATES:
            raw_body = EMAIL_TEMPLATES[template_name]["body"]
            subject = subject or EMAIL_TEMPLATES[template_name]["subject"]
            preview = preview or EMAIL_TEMPLATES[template_name]["preview"]
        if not raw_body and template_name:
            saved = EmailTemplate.query.filter_by(name=template_name).first()
            if saved:
                raw_body = saved.html_body
                subject = subject or saved.subject
                preview = preview or saved.preview_text
        safe_body = sanitise_email_html(raw_body)
        if len(name) < 2 or len(subject) < 3 or not safe_body:
            flash("Add a campaign name, subject and email content.", "error")
        elif sender_email and not valid_email(sender_email):
            flash("Enter a valid sender email address.", "error")
        else:
            campaign = NewsletterCampaign(
                name=name, subject=subject, preview_text=preview,
                sender_name=sender_name or "EduRise", sender_email=sender_email,
                html_body=wrap_newsletter_body(safe_body, preview, footer_text),
                text_body=html_to_text(safe_body) + ("\n\n" + footer_text if footer_text else ""),
                created_by=current_user.id, status="draft",
            )
            db.session.add(campaign)
            db.session.flush()
            audit("campaign.created", "campaign", campaign.id, f"Created campaign: {campaign.name}")
            db.session.commit()
            flash("Campaign draft created. Review the audience and preview before queueing.", "success")
            return redirect(url_for("admin.campaign_confirm", campaign_id=campaign.id))
    return render_template("admin/campaign-form.html", templates=templates, provider=provider_configuration(current_app),
                           default_sender=current_app.config.get("MAIL_DEFAULT_SENDER", ""),
                           default_name=current_app.config.get("MAIL_DEFAULT_NAME", "EduRise"),
                           default_footer=get_setting("newsletter_footer", "EduRise — Digital Foundations. Stronger Schools."))


@bp.get("/campaigns/<int:campaign_id>/confirm")
@login_required
@role_required("marketing")
def campaign_confirm(campaign_id):
    campaign = NewsletterCampaign.query.get_or_404(campaign_id)
    audience = (request.args.get("audience") or get_setting("default_newsletter_audience", "all_active")).strip()
    if audience not in {"all_active", "recent_30", "recent_90", "selected"}:
        audience = "all_active"
    selected_ids = request.args.getlist("subscriber_id") if audience == "selected" else None
    eligible = active_eligible_subscribers("all_active" if audience == "selected" else audience, selected_ids)
    available = active_eligible_subscribers("all_active")[:100] if audience == "selected" else []
    suppressed_query = NewsletterSubscriber.query
    if audience in {"recent_30", "recent_90"}:
        days = 30 if audience == "recent_30" else 90
        suppressed_query = suppressed_query.filter(NewsletterSubscriber.consented_at >= datetime.utcnow() - timedelta(days=days))
    if audience == "selected":
        ids = [int(value) for value in (selected_ids or []) if str(value).isdigit()]
        suppressed_query = suppressed_query.filter(NewsletterSubscriber.id.in_(ids)) if ids else suppressed_query.filter(NewsletterSubscriber.id == -1)
    suppressed_count = suppressed_query.filter(
        NewsletterSubscriber.email.in_(db.session.query(SubscriberSuppression.email))
    ).count()
    return render_template("admin/campaign-confirm.html", campaign=campaign, audience=audience,
                           eligible=eligible, available=available, selected_ids=set(str(i) for i in (selected_ids or [])),
                           estimated_count=len(eligible), suppressed_count=suppressed_count,
                           provider=provider_configuration(current_app))


@bp.post("/campaigns/<int:campaign_id>/queue")
@login_required
@role_required("marketing")
def campaign_queue(campaign_id):
    campaign = NewsletterCampaign.query.get_or_404(campaign_id)
    if campaign.status not in {"draft", "cancelled"}:
        flash("Only a draft or cancelled campaign can be queued.", "error")
        return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))
    provider = provider_configuration(current_app)
    if not provider["configured"]:
        flash("Configure a real email provider before queueing a campaign.", "error")
        return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))
    site_url = current_app.config.get("SITE_URL", "")
    if not site_url.startswith("https://") or ".example" in site_url:
        flash("Set SITE_URL to the live HTTPS website domain before sending unsubscribe links.", "error")
        return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))
    audience = (request.form.get("audience") or "all_active").strip()
    if audience not in {"all_active", "recent_30", "recent_90", "selected"}:
        audience = "all_active"
    selected_ids = request.form.getlist("subscriber_ids") if audience == "selected" else None
    if audience == "selected" and not selected_ids:
        flash("Choose one or more active subscribers for this segment.", "error")
        return redirect(url_for("admin.campaign_confirm", campaign_id=campaign.id, audience="selected"))
    if not campaign.sender_email:
        campaign.sender_email = current_app.config.get("MAIL_DEFAULT_SENDER", "")
    if not valid_email(campaign.sender_email):
        flash("Configure a valid sender email address in the environment before sending.", "error")
        return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))
    schedule_value = (request.form.get("scheduled_at") or "").strip()
    scheduled_at = None
    if schedule_value:
        try:
            scheduled_local = datetime.strptime(schedule_value, "%Y-%m-%dT%H:%M")
            offset_minutes = request.form.get("timezone_offset", default=0, type=int)
            if offset_minutes < -840 or offset_minutes > 840:
                raise ValueError
            scheduled_at = scheduled_local + timedelta(minutes=offset_minutes)
            if scheduled_at < datetime.utcnow() + timedelta(minutes=5):
                raise ValueError
        except ValueError:
            flash("Choose a valid local schedule at least five minutes in the future.", "error")
            return redirect(url_for("admin.campaign_confirm", campaign_id=campaign.id, audience=audience))
    campaign.audience_key = audience
    campaign.scheduled_at = scheduled_at
    count = queue_campaign(campaign, selected_ids=selected_ids, scheduled_at=scheduled_at)
    if count == 0:
        db.session.rollback()
        flash("No eligible active, consented subscribers were found for this audience.", "error")
        return redirect(url_for("admin.campaign_confirm", campaign_id=campaign.id, audience=audience))
    audit("campaign.queued", "campaign", campaign.id, f"Queued {campaign.name} for {count} eligible recipient(s)")
    db.session.add(Notification(user_id=current_user.id, title="Campaign queued", body=f"{campaign.name}: {count} recipient(s)", category="campaign", target_url=url_for("admin.campaign_detail", campaign_id=campaign.id)))
    db.session.commit()
    flash(f"Campaign queued for {count} eligible recipient(s). Delivery runs in the background worker.", "success")
    return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))


@bp.get("/campaigns/<int:campaign_id>")
@login_required
@role_required("marketing")
def campaign_detail(campaign_id):
    campaign = NewsletterCampaign.query.get_or_404(campaign_id)
    grouped = db.session.query(CampaignRecipient.status, func.count(CampaignRecipient.id)).filter_by(campaign_id=campaign.id).group_by(CampaignRecipient.status).all()
    counts = {status: count for status, count in grouped}
    total = sum(counts.values())
    from models import EmailDeliveryEvent
    event_counts = {}
    event_kinds = db.session.query(EmailDeliveryEvent.event_type).join(
        CampaignRecipient, EmailDeliveryEvent.recipient_id == CampaignRecipient.id
    ).filter(CampaignRecipient.campaign_id == campaign.id).distinct().all()
    for (kind,) in event_kinds:
        metric = func.count(func.distinct(EmailDeliveryEvent.recipient_id)) if kind in {"opened", "clicked"} else func.count(EmailDeliveryEvent.id)
        event_counts[kind] = db.session.query(metric).join(
            CampaignRecipient, EmailDeliveryEvent.recipient_id == CampaignRecipient.id
        ).filter(CampaignRecipient.campaign_id == campaign.id, EmailDeliveryEvent.event_type == kind).scalar() or 0
    recipients = CampaignRecipient.query.filter_by(campaign_id=campaign.id).order_by(CampaignRecipient.created_at.desc()).limit(100).all()
    return render_template("admin/campaign-detail.html", campaign=campaign, counts=counts, total=total,
                           event_counts=event_counts, recipients=recipients, provider=provider_configuration(current_app))


@bp.post("/campaigns/<int:campaign_id>/test")
@login_required
@role_required("marketing")
def campaign_test(campaign_id):
    campaign = NewsletterCampaign.query.get_or_404(campaign_id)
    to_email = (request.form.get("test_email") or "").strip().lower()
    if not valid_email(to_email):
        flash("Enter a valid test email address.", "error")
        return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))
    try:
        html_body = campaign.html_body.replace("{{unsubscribe_url}}", current_app.config["SITE_URL"].rstrip("/") + "/newsletter/unsubscribe")
        text_body = campaign.text_body + "\n\nThis is a test preview. It was not sent to your subscriber list."
        send_email(current_app, to_email=to_email, subject=f"[TEST] {campaign.subject}",
                   html_body=html_body, text_body=text_body, sender_name=campaign.sender_name,
                   sender_email=campaign.sender_email or None)
        audit("campaign.test_sent", "campaign", campaign.id, f"Sent a test email for {campaign.name} to {to_email}")
        db.session.commit()
        flash("Test email accepted by the configured provider. Check the recipient inbox.", "success")
    except Exception as exc:
        flash(f"Test email failed: {str(exc)[:240]}", "error")
    return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))


@bp.post("/campaigns/<int:campaign_id>/duplicate")
@login_required
@role_required("marketing")
def campaign_duplicate(campaign_id):
    original = NewsletterCampaign.query.get_or_404(campaign_id)
    duplicate = NewsletterCampaign(
        name=f"{original.name} — copy", subject=original.subject, preview_text=original.preview_text,
        sender_name=original.sender_name, sender_email=original.sender_email,
        html_body=original.html_body, text_body=original.text_body,
        audience_key=original.audience_key, status="draft", created_by=current_user.id,
    )
    db.session.add(duplicate)
    db.session.flush()
    audit("campaign.duplicated", "campaign", duplicate.id, f"Duplicated campaign {original.id}")
    db.session.commit()
    flash("Campaign duplicated as a new draft.", "success")
    return redirect(url_for("admin.campaign_confirm", campaign_id=duplicate.id))


@bp.post("/campaigns/<int:campaign_id>/cancel")
@login_required
@role_required("marketing")
def campaign_cancel(campaign_id):
    campaign = NewsletterCampaign.query.get_or_404(campaign_id)
    if campaign.status not in {"draft", "queued", "scheduled", "sending"}:
        flash("This campaign is already complete and cannot be cancelled.", "error")
        return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))
    CampaignRecipient.query.filter(CampaignRecipient.campaign_id == campaign.id,
                                   CampaignRecipient.status.in_(["queued", "scheduled"])).update(
        {"status": "cancelled", "error_message": "Campaign cancelled by an administrator."}, synchronize_session=False)
    campaign.status = "cancelled"
    campaign.finished_at = datetime.utcnow()
    audit("campaign.cancelled", "campaign", campaign.id, f"Cancelled campaign {campaign.name}")
    db.session.commit()
    flash("Campaign cancelled. Any email already being processed cannot be recalled.", "success")
    return redirect(url_for("admin.campaign_detail", campaign_id=campaign.id))


@bp.get("/templates")
@login_required
@role_required("marketing")
def email_templates():
    rows = EmailTemplate.query.order_by(EmailTemplate.name.asc()).all()
    return render_template("admin/email-templates.html", templates=rows, builtins=EMAIL_TEMPLATES)


@bp.route("/templates/new", methods=["GET", "POST"])
@bp.route("/templates/<int:template_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("marketing")
def email_template_form(template_id=None):
    template = EmailTemplate.query.get_or_404(template_id) if template_id else None
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:120]
        subject = (request.form.get("subject") or "").strip()[:220]
        preview = (request.form.get("preview_text") or "").strip()[:250]
        body = sanitise_email_html(request.form.get("html_body") or "")
        existing = EmailTemplate.query.filter_by(name=name).first()
        if not name or not subject or not body or (existing and (not template or existing.id != template.id)):
            flash("Template name, unique name, subject and content are required.", "error")
        else:
            if template is None:
                template = EmailTemplate(name=name, subject=subject, preview_text=preview, html_body=body, text_body=html_to_text(body))
                db.session.add(template)
            else:
                template.name, template.subject, template.preview_text = name, subject, preview
                template.html_body, template.text_body = body, html_to_text(body)
            audit("email_template.saved", "template", template.id or "new", f"Saved email template {name}")
            db.session.commit()
            flash("Email template saved.", "success")
            return redirect(url_for("admin.email_templates"))
    return render_template("admin/email-template-form.html", template=template)


@bp.post("/templates/<int:template_id>/delete")
@login_required
@role_required("marketing")
def email_template_delete(template_id):
    template = EmailTemplate.query.get_or_404(template_id)
    db.session.delete(template)
    audit("email_template.deleted", "template", template_id, f"Deleted email template {template.name}")
    db.session.commit()
    flash("Email template deleted.", "success")
    return redirect(url_for("admin.email_templates"))


@bp.get("/automations")
@login_required
@role_required("marketing")
def automations():
    rows = EmailAutomation.query.order_by(EmailAutomation.created_at.desc()).all()
    executions = AutomationExecution.query.order_by(AutomationExecution.due_at.desc()).limit(50).all()
    summary = {
        "active": EmailAutomation.query.filter_by(enabled=True).count(),
        "paused": EmailAutomation.query.filter_by(enabled=False).count(),
        "executions": AutomationExecution.query.count(),
        "failed": AutomationExecution.query.filter_by(status="failed").count(),
    }
    return render_template("admin/automations.html", automations=rows, executions=executions, summary=summary)


@bp.route("/automations/new", methods=["GET", "POST"])
@bp.route("/automations/<int:automation_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("marketing")
def automation_form(automation_id=None):
    automation = EmailAutomation.query.get_or_404(automation_id) if automation_id else None
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:150]
        trigger = (request.form.get("trigger") or "subscriber.created").strip()
        subject = (request.form.get("subject") or "").strip()[:220]
        delay = request.form.get("delay_minutes", 0, type=int)
        body = sanitise_email_html(request.form.get("html_body") or "")
        enabled = request.form.get("enabled") == "yes"
        if not name or trigger != "subscriber.created" or not subject or not body or delay < 0 or delay > 43200:
            flash("Enter a name, supported trigger, subject, content and a valid delay (0–30 days).", "error")
        else:
            if automation is None:
                automation = EmailAutomation(name=name, trigger=trigger, subject=subject, html_body=body,
                                             text_body=html_to_text(body), delay_minutes=delay, enabled=enabled)
                db.session.add(automation)
            else:
                automation.name, automation.trigger, automation.subject = name, trigger, subject
                automation.html_body, automation.text_body = body, html_to_text(body)
                automation.delay_minutes, automation.enabled = delay, enabled
            audit("automation.saved", "automation", automation.id or "new", f"Saved automation {name}")
            db.session.commit()
            flash("Subscriber welcome automation saved.", "success")
            return redirect(url_for("admin.automations"))
    return render_template("admin/automation-form.html", automation=automation)


@bp.post("/automations/<int:automation_id>/toggle")
@login_required
@role_required("marketing")
def automation_toggle(automation_id):
    automation = EmailAutomation.query.get_or_404(automation_id)
    automation.enabled = not automation.enabled
    audit("automation.toggled", "automation", automation.id, f"Automation {automation.name} {'enabled' if automation.enabled else 'paused'}")
    db.session.commit()
    flash("Automation updated.", "success")
    return redirect(url_for("admin.automations"))


@bp.post("/automations/<int:automation_id>/delete")
@login_required
@role_required("marketing")
def automation_delete(automation_id):
    automation = EmailAutomation.query.get_or_404(automation_id)
    db.session.delete(automation)
    audit("automation.deleted", "automation", automation.id, f"Deleted automation {automation.name}")
    db.session.commit()
    flash("Automation deleted.", "success")
    return redirect(url_for("admin.automations"))
