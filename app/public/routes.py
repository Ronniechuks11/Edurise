import re
import hashlib
import hmac
import base64
import json
import time
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse

from flask import current_app, flash, redirect, render_template, request, url_for, Response, abort
from sqlalchemy import or_

from extensions import db, csrf
from models import (Enquiry, LeadProfile, NewsletterSubscriber, PortfolioProject, AdminActivityLog, Notification, SubscriberConsentEvent,
                    SubscriberSuppression, SubscriberToken, CampaignRecipient, EmailDeliveryEvent)
from app.public import bp


STAGES = [
    "Planning to establish a school",
    "Newly established school",
    "Existing school",
    "Preparing for 2027 resumption",
    "Other",
]
ENQUIRY_TYPES = [
    "New School Launch",
    "Existing School Growth",
    "Website Development",
    "Admission Systems",
    "School Branding",
    "Digital Marketing",
    "Other Services",
]
SERVICES = [
    "School Branding & Identity",
    "School Website Development",
    "Digital Admission Systems",
    "Digital Marketing & Visibility",
    "Parent Communication",
    "School Technology",
]


def valid_email(value):
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}", value or ""))


def _trim(field, limit):
    return (request.form.get(field) or "").strip()[:limit]


@bp.get("/")
def home():
    projects = PortfolioProject.query.filter_by(featured=True).order_by(PortfolioProject.created_at.desc()).limit(3).all()
    return render_template("public/home.html", projects=projects, stages=STAGES, enquiry_types=ENQUIRY_TYPES, services=SERVICES)


@bp.get("/new-school-launch")
def new_school_launch():
    return render_template("public/new-school-launch.html")


@bp.get("/school-growth")
def school_growth():
    return render_template("public/school-growth.html")


@bp.get("/solutions")
def solutions():
    return render_template("public/solutions.html", services=SERVICES)


@bp.get("/our-work")
def our_work():
    categories = [row[0] for row in db.session.query(PortfolioProject.category).distinct().order_by(PortfolioProject.category).all()]
    selected = (request.args.get("category") or "").strip()
    query = PortfolioProject.query
    if selected and selected in categories:
        query = query.filter_by(category=selected)
    projects = query.order_by(PortfolioProject.featured.desc(), PortfolioProject.created_at.desc()).all()
    return render_template("public/our-work.html", projects=projects, categories=categories, selected=selected)


@bp.get("/our-work/<slug>")
def project_detail(slug):
    project = PortfolioProject.query.filter_by(slug=slug).first_or_404()
    return render_template("public/project-detail.html", project=project)


@bp.get("/about")
def about():
    return render_template("public/about.html")


@bp.get("/contact")
def contact():
    requested_service = (request.args.get("service") or "").strip()
    service_to_checkbox = {
        "School Branding": "School Branding & Identity",
        "Website Development": "School Website Development",
        "Admission Systems": "Digital Admission Systems",
        "Digital Marketing": "Digital Marketing & Visibility",
        "Parent Communication": "Parent Communication",
        "School Technology": "School Technology",
    }
    selected_enquiry_type = requested_service if requested_service in ENQUIRY_TYPES else ("Other Services" if requested_service in {"Parent Communication", "School Technology"} else "")
    selected_services = [service_to_checkbox[requested_service]] if requested_service in service_to_checkbox else []
    return render_template(
        "public/contact.html",
        stages=STAGES,
        enquiry_types=ENQUIRY_TYPES,
        services=SERVICES,
        preselected_service=selected_enquiry_type,
        preselected_services=selected_services,
        preselected_stage=request.args.get("stage", ""),
    )


@bp.post("/enquiry")
def submit_enquiry():
    full_name = _trim("full_name", 120)
    email = _trim("email", 254).lower()
    phone = _trim("phone", 40)
    school_name = _trim("school_name", 180)
    location = _trim("location", 180)
    school_category = _trim("school_category", 80)
    school_stage = _trim("school_stage", 100)
    enquiry_type = _trim("enquiry_type", 100)
    project_description = _trim("project_description", 5000)
    preferred_contact = _trim("preferred_contact", 40) or "Email"
    selected_services = [item for item in request.form.getlist("services") if item in SERVICES]

    errors = []
    if len(full_name) < 2:
        errors.append("Please enter your full name.")
    if not valid_email(email):
        errors.append("Please enter a valid email address.")
    if len(re.sub(r"\D", "", phone)) < 7:
        errors.append("Please enter a valid phone number.")
    if not location:
        errors.append("Please add your school or project location.")
    if school_stage not in STAGES:
        errors.append("Please choose the stage that best describes your school.")
    if enquiry_type not in ENQUIRY_TYPES:
        errors.append("Please choose an enquiry type.")
    if len(project_description) < 12:
        errors.append("Please tell us a little more about the project (at least 12 characters).")
    if preferred_contact not in {"Email", "Phone call", "WhatsApp"}:
        preferred_contact = "Email"

    if request.form.get("terms_consent") != "yes":
        errors.append("Please confirm that EduRise may use these details to respond to your enquiry.")

    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for("public.contact", service=enquiry_type, stage=school_stage) + "#project-enquiry")

    enquiry = Enquiry(
        full_name=full_name,
        email=email,
        phone=phone,
        school_name=school_name,
        location=location,
        school_category=school_category,
        school_stage=school_stage,
        enquiry_type=enquiry_type,
        services=", ".join(selected_services),
        project_description=project_description,
        preferred_contact=preferred_contact,
    )
    db.session.add(enquiry)
    db.session.flush()
    db.session.add(LeadProfile(enquiry_id=enquiry.id, stage="New Lead", priority="Normal", source="Website enquiry"))
    db.session.add(AdminActivityLog(action="enquiry.created", object_type="enquiry", object_id=str(enquiry.id), summary=f"New enquiry from {enquiry.full_name}"))
    db.session.add(Notification(title="New project enquiry", body=f"{enquiry.full_name} · {enquiry.enquiry_type}", category="enquiry", target_url=url_for("admin.enquiry_detail", enquiry_id=enquiry.id)))
    db.session.commit()
    flash("Thank you. Your enquiry has been received. The EduRise team can follow up using the contact details you provided.", "success")
    return redirect(url_for("public.contact") + "#project-enquiry")


@bp.post("/newsletter")
def subscribe_newsletter():
    email = (request.form.get("email") or "").strip().lower()
    consent = request.form.get("consent") == "yes"
    referrer = request.referrer or ""
    parsed = urlparse(referrer)
    local_referrer = referrer if parsed.netloc == request.host and parsed.scheme in {"http", "https"} else url_for("public.home") + "#newsletter"
    if not valid_email(email) or not consent:
        flash("Enter a valid email and confirm that you agree to receive occasional EduRise updates.", "error")
        return redirect(local_referrer)

    subscriber = NewsletterSubscriber.query.filter_by(email=email).first()
    suppression = SubscriberSuppression.query.filter_by(email=email).first()
    if suppression and suppression.reason in {"bounce", "complaint", "manual"}:
        flash("This address is currently suppressed and cannot be subscribed through this form. Please contact EduRise for assistance.", "error")
        return redirect(local_referrer)

    from services.settings import get_boolean_setting
    double_opt_in = get_boolean_setting("newsletter_double_opt_in", current_app.config.get("NEWSLETTER_DOUBLE_OPT_IN", False))
    if subscriber is None:
        subscriber = NewsletterSubscriber(email=email, active=not double_opt_in)
        db.session.add(subscriber)
        db.session.flush()
    elif double_opt_in:
        subscriber.active = False
        subscriber.consented_at = datetime.utcnow()
    else:
        subscriber.active = True
        subscriber.consented_at = datetime.utcnow()

    if double_opt_in:
        # A new confirmation request invalidates older unconsumed links.
        SubscriberToken.query.filter_by(subscriber_id=subscriber.id, token_type="confirmation", used_at=None).update(
            {"used_at": datetime.utcnow()}, synchronize_session=False
        )
        raw = __import__("secrets").token_urlsafe(32)
        confirmation = SubscriberToken(subscriber_id=subscriber.id, token_hash=hashlib.sha256(raw.encode()).hexdigest(), token_type="confirmation")
        db.session.add(confirmation)
        db.session.add(SubscriberConsentEvent(
            subscriber_id=subscriber.id, email=email, event="pending_confirmation",
            source="Website newsletter form", ip_address=(request.remote_addr or "")[:64],
            user_agent=(request.user_agent.string or "")[:300],
        ))
        db.session.flush()
        confirm_link = f"{current_app.config['SITE_URL'].rstrip('/')}{url_for('public.confirm_newsletter', token=raw)}"
        db.session.commit()
        try:
            from services.email_provider import send_email
            send_email(current_app, to_email=email, subject="Confirm your EduRise newsletter subscription",
                       html_body=f"<p>Thanks for subscribing to EduRise updates. <a href=\"{confirm_link}\">Confirm your email address</a> to complete your subscription.</p>",
                       text_body=f"Confirm your EduRise newsletter subscription: {confirm_link}")
            flash("Check your email and confirm your subscription to complete sign-up.", "success")
        except Exception:
            flash("Your subscription is pending email confirmation. EduRise could not send the confirmation message yet; please try again later.", "error")
    else:
        if suppression and suppression.reason == "unsubscribe":
            db.session.delete(suppression)  # Fresh direct opt-in is a new, explicit consent event.
        db.session.add(SubscriberConsentEvent(
            subscriber_id=subscriber.id, email=email, event="subscribed",
            source="Website newsletter form", ip_address=(request.remote_addr or "")[:64],
            user_agent=(request.user_agent.string or "")[:300],
        ))
        from models import EmailAutomation, AutomationExecution
        automations = EmailAutomation.query.filter_by(trigger="subscriber.created", enabled=True).all()
        for automation in automations:
            existing = AutomationExecution.query.filter_by(automation_id=automation.id, subscriber_id=subscriber.id).first()
            if not existing:
                db.session.add(AutomationExecution(
                    automation_id=automation.id, subscriber_id=subscriber.id, status="scheduled",
                    due_at=datetime.utcnow() + timedelta(minutes=max(0, automation.delay_minutes)),
                ))
        db.session.flush()
        db.session.add(AdminActivityLog(action="subscriber.created", object_type="subscriber", object_id=str(subscriber.id), summary="New consent-based newsletter subscription"))
        db.session.add(Notification(title="New newsletter subscriber", body=email, category="subscriber", target_url=url_for("admin.subscribers")))
        db.session.commit()
        flash("Thank you for subscribing to EduRise updates.", "success")
    return redirect(local_referrer)


@bp.route("/newsletter/confirm/<token>", methods=["GET", "POST"])
def confirm_newsletter(token):
    token_hash = hashlib.sha256((token or "").encode()).hexdigest()
    token_row = SubscriberToken.query.filter_by(token_hash=token_hash, token_type="confirmation", used_at=None).first()
    if not token_row or token_row.created_at < datetime.utcnow() - timedelta(hours=48):
        return render_template("public/unsubscribe.html", token_invalid=True, confirmation_link=True), 404
    subscriber = db.session.get(NewsletterSubscriber, token_row.subscriber_id)
    if not subscriber:
        return render_template("public/unsubscribe.html", token_invalid=True, confirmation_link=True), 404
    if request.method == "GET":
        return render_template("public/newsletter-confirm.html", token=token, email=subscriber.email), 200

    now = datetime.utcnow()
    subscriber.active = True
    subscriber.consented_at = now
    token_row.used_at = now
    suppression = SubscriberSuppression.query.filter_by(email=subscriber.email).first()
    if suppression and suppression.reason == "unsubscribe":
        db.session.delete(suppression)
    db.session.add(SubscriberConsentEvent(subscriber_id=subscriber.id, email=subscriber.email,
                                          event="confirmed", source="Email double opt-in confirmation"))
    from models import EmailAutomation, AutomationExecution
    for automation in EmailAutomation.query.filter_by(trigger="subscriber.created", enabled=True).all():
        if not AutomationExecution.query.filter_by(automation_id=automation.id, subscriber_id=subscriber.id).first():
            db.session.add(AutomationExecution(automation_id=automation.id, subscriber_id=subscriber.id,
                                               status="scheduled", due_at=now + timedelta(minutes=max(0, automation.delay_minutes))))
    db.session.add(AdminActivityLog(action="subscriber.confirmed", object_type="subscriber", object_id=str(subscriber.id), summary="Newsletter subscriber confirmed double opt-in"))
    db.session.commit()
    return render_template("public/unsubscribe.html", subscription_confirmed=True), 200


@bp.route("/newsletter/unsubscribe/<token>", methods=["GET", "POST"])
@csrf.exempt
def unsubscribe_token(token):
    token_hash = hashlib.sha256((token or "").encode()).hexdigest()
    token_row = SubscriberToken.query.filter_by(token_hash=token_hash, token_type="unsubscribe").first()
    if not token_row:
        return render_template("public/unsubscribe.html", token_invalid=True), 404
    subscriber = db.session.get(NewsletterSubscriber, token_row.subscriber_id)
    if not subscriber:
        return render_template("public/unsubscribe.html", token_invalid=True), 404
    if request.method == "POST":
        now = datetime.utcnow()
        subscriber.active = False
        token_row.used_at = now
        suppression = SubscriberSuppression.query.filter_by(email=subscriber.email).first()
        if suppression is None:
            db.session.add(SubscriberSuppression(email=subscriber.email, reason="unsubscribe", source="Email unsubscribe link"))
        else:
            suppression.reason = "unsubscribe"
            suppression.source = "Email unsubscribe link"
        campaign_recipient = CampaignRecipient.query.filter_by(unsubscribe_token_id=token_row.id).first()
        if campaign_recipient:
            db.session.add(EmailDeliveryEvent(recipient_id=campaign_recipient.id, event_type="unsubscribed", payload_json="{}"))
        db.session.add(SubscriberConsentEvent(
            subscriber_id=subscriber.id, email=subscriber.email, event="unsubscribed",
            source="Email unsubscribe link", ip_address=(request.remote_addr or "")[:64],
            user_agent=(request.user_agent.string or "")[:300],
        ))
        CampaignRecipient.query.filter(
            CampaignRecipient.subscriber_id == subscriber.id,
            CampaignRecipient.status.in_(["queued", "scheduled"]),
        ).update({"status": "suppressed", "error_message": "Subscriber unsubscribed."}, synchronize_session=False)
        db.session.commit()
        return render_template("public/unsubscribe.html", unsubscribed=True), 200
    return render_template("public/unsubscribe.html", token=token, subscriber_email=subscriber.email), 200


@bp.route("/newsletter/unsubscribe", methods=["GET", "POST"])
def unsubscribe_newsletter():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not valid_email(email):
            flash("Please enter the email address used for the subscription.", "error")
        else:
            subscriber = NewsletterSubscriber.query.filter_by(email=email).first()
            if subscriber:
                subscriber.active = False
                suppression = SubscriberSuppression.query.filter_by(email=email).first()
                if suppression is None:
                    db.session.add(SubscriberSuppression(email=email, reason="unsubscribe", source="Unsubscribe form"))
                db.session.add(SubscriberConsentEvent(subscriber_id=subscriber.id, email=email, event="unsubscribed", source="Unsubscribe form"))
                CampaignRecipient.query.filter(
                    CampaignRecipient.subscriber_id == subscriber.id,
                    CampaignRecipient.status.in_(["queued", "scheduled"]),
                ).update({"status": "suppressed", "error_message": "Subscriber unsubscribed."}, synchronize_session=False)
                db.session.commit()
            flash("Your request has been processed. If that address was subscribed, it will no longer receive EduRise updates.", "success")
            return redirect(url_for("public.unsubscribe_newsletter"))
    return render_template("public/unsubscribe.html")


@bp.post("/webhooks/resend")
@csrf.exempt
def resend_webhook():
    secret = current_app.config.get("RESEND_WEBHOOK_SECRET") or ""
    if not secret:
        abort(404)
    raw = request.get_data(cache=True)
    event_id = request.headers.get("svix-id", "")
    timestamp = request.headers.get("svix-timestamp", "")
    signature = request.headers.get("svix-signature", "")
    try:
        timestamp_int = int(timestamp)
        if abs(time.time() - timestamp_int) > 300:
            abort(400)
        secret_bytes = base64.b64decode(secret.removeprefix("whsec_"))
        signed_content = event_id.encode() + b"." + timestamp.encode() + b"." + raw
        expected = base64.b64encode(hmac.new(secret_bytes, signed_content, hashlib.sha256).digest()).decode()
        signatures = [part.split(",", 1)[1] for part in signature.split() if part.startswith("v1,")]
        if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
            abort(401)
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, TypeError, json.JSONDecodeError):
        abort(400)
    event_type = str(payload.get("type", "unknown"))[:60]
    data = payload.get("data") or {}
    provider_id = str(data.get("email_id") or data.get("id") or "")[:180]
    recipient = CampaignRecipient.query.filter_by(provider_message_id=provider_id).first() if provider_id else None
    if recipient and not EmailDeliveryEvent.query.filter_by(provider_event_id=event_id).first():
        mapped = {
            "email.delivered": "delivered", "email.bounced": "bounced",
            "email.complained": "complained", "email.opened": "opened", "email.clicked": "clicked",
        }.get(event_type, event_type)
        db.session.add(EmailDeliveryEvent(
            recipient_id=recipient.id, provider_event_id=event_id or None,
            event_type=mapped, payload_json=json.dumps(payload)[:10000],
        ))
        if mapped in {"delivered", "bounced", "complained"}:
            recipient.status = mapped
        if mapped in {"bounced", "complained"}:
            subscriber = db.session.get(NewsletterSubscriber, recipient.subscriber_id) if recipient.subscriber_id else None
            if subscriber:
                subscriber.active = False
                existing = SubscriberSuppression.query.filter_by(email=subscriber.email).first()
                if existing is None:
                    db.session.add(SubscriberSuppression(email=subscriber.email, reason=mapped, source="Resend webhook"))
                else:
                    existing.reason = mapped
                    existing.source = "Resend webhook"
                CampaignRecipient.query.filter(
                    CampaignRecipient.subscriber_id == subscriber.id,
                    CampaignRecipient.status.in_(["queued", "scheduled"]),
                ).update({"status": "suppressed", "error_message": f"Address suppressed by provider event: {mapped}."}, synchronize_session=False)
                db.session.add(SubscriberConsentEvent(subscriber_id=subscriber.id, email=subscriber.email,
                                                      event=mapped, source="Resend webhook"))
                db.session.add(Notification(title=f"Newsletter address {mapped}", body=subscriber.email,
                                            category="email_delivery", target_url=url_for("admin.subscribers")))
    db.session.commit()
    return {"received": True}, 200


@bp.get("/privacy")
def privacy():
    return render_template("public/privacy.html")


@bp.get("/terms")
def terms():
    return render_template("public/terms.html")


@bp.get("/robots.txt")
def robots():
    body = f"User-agent: *\nAllow: /\nDisallow: /admin/\nSitemap: {urljoin(current_app.config['SITE_URL'] + '/', 'sitemap.xml')}\n"
    return Response(body, mimetype="text/plain")


@bp.get("/sitemap.xml")
def sitemap():
    paths = ["", "new-school-launch", "school-growth", "solutions", "our-work", "about", "contact", "privacy", "terms"]
    lastmod = datetime.utcnow().date().isoformat()
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path in paths:
        xml.append(f"<url><loc>{urljoin(current_app.config['SITE_URL'] + '/', path)}</loc><lastmod>{lastmod}</lastmod></url>")
    for project in PortfolioProject.query.all():
        xml.append(f"<url><loc>{urljoin(current_app.config['SITE_URL'] + '/', 'our-work/' + project.slug)}</loc><lastmod>{lastmod}</lastmod></url>")
    xml.append("</urlset>")
    return Response("\n".join(xml), mimetype="application/xml")


@bp.get("/health")
def health():
    return {"status": "ok", "service": "EduRise"}
