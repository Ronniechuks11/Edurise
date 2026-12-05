import hashlib
import logging
import secrets
import time
from datetime import datetime, timedelta

from flask import url_for
from sqlalchemy import and_, or_

from extensions import db
from models import (
    AutomationExecution, CampaignRecipient, EmailAutomation, EmailDeliveryEvent, NewsletterCampaign,
    NewsletterSubscriber, SubscriberSuppression, SubscriberToken, LeadTask, LeadProfile, Notification,
)
from services.email_provider import EmailDeliveryError, send_email, provider_configuration
from services.marketing import unsubscribe_url

logger = logging.getLogger(__name__)


def activate_scheduled_campaigns(now=None):
    now = now or datetime.utcnow()
    campaigns = NewsletterCampaign.query.filter(
        NewsletterCampaign.status == "scheduled",
        NewsletterCampaign.scheduled_at <= now,
    ).all()
    for campaign in campaigns:
        campaign.status = "queued"
        campaign.started_at = now
        CampaignRecipient.query.filter_by(campaign_id=campaign.id, status="scheduled").update(
            {"status": "queued", "next_attempt_at": now}, synchronize_session=False
        )
    if campaigns:
        db.session.commit()
    return len(campaigns)


def queue_due_automations(now=None):
    now = now or datetime.utcnow()
    due = AutomationExecution.query.filter(
        AutomationExecution.status == "scheduled",
        AutomationExecution.due_at <= now,
    ).order_by(AutomationExecution.id.asc()).with_for_update(skip_locked=True, of=AutomationExecution).limit(100).all()
    count = 0
    for execution in due:
        subscriber = db.session.get(NewsletterSubscriber, execution.subscriber_id)
        automation = db.session.get(EmailAutomation, execution.automation_id)
        if not subscriber or not subscriber.active or not automation or not automation.enabled:
            execution.status = "suppressed"
            execution.executed_at = now
            continue
        suppressed = SubscriberSuppression.query.filter_by(email=subscriber.email).first()
        if suppressed:
            execution.status = "suppressed"
            execution.executed_at = now
            continue
        campaign = NewsletterCampaign(
            name=f"Automation: {automation.name}", subject=automation.subject,
            preview_text="EduRise subscriber update", sender_name="EduRise",
            sender_email="", html_body=("<html><body style=\"font-family:Arial,sans-serif;color:#101b2d;line-height:1.7\"><div style=\"max-width:640px;margin:auto;padding:28px\">" + automation.html_body + "<hr><p style=\"font-size:12px;color:#727c8c\">EduRise — Digital Foundations. Stronger Schools.<br><a href=\"{{unsubscribe_url}}\">Unsubscribe</a></p></div></body></html>"), text_body=automation.text_body,
            audience_key="single_subscriber", status="queued", started_at=now,
        )
        db.session.add(campaign)
        db.session.flush()
        token_raw = secrets.token_urlsafe(32)
        token = SubscriberToken(subscriber_id=subscriber.id, token_hash=hashlib.sha256(token_raw.encode()).hexdigest())
        db.session.add(token)
        db.session.flush()
        db.session.add(CampaignRecipient(
            campaign_id=campaign.id, subscriber_id=subscriber.id, email=subscriber.email,
            status="queued", next_attempt_at=now, unsubscribe_token_id=token.id,
            automation_execution_id=execution.id,
        ))
        execution.status = "queued"
        count += 1
    if due:
        db.session.commit()
    return count


def _mark_campaign_completion(campaign_id):
    campaign = db.session.get(NewsletterCampaign, campaign_id)
    if not campaign:
        return
    pending = CampaignRecipient.query.filter(
        CampaignRecipient.campaign_id == campaign_id,
        CampaignRecipient.status.in_(["queued", "scheduled", "sending"]),
    ).count()
    if pending == 0 and campaign.status in {"queued", "sending", "scheduled"}:
        campaign.status = "completed"
        campaign.finished_at = datetime.utcnow()
        db.session.commit()


def queue_due_followup_reminders(now=None):
    """Create one admin notification for each open task due within the next day."""
    now = now or datetime.utcnow()
    due_tasks = LeadTask.query.filter(
        LeadTask.status == "open",
        LeadTask.reminder_sent_at.is_(None),
        LeadTask.due_at <= now + timedelta(hours=24),
    ).order_by(LeadTask.due_at.asc()).with_for_update(skip_locked=True, of=LeadTask).limit(200).all()
    for task in due_tasks:
        task.reminder_sent_at = now
        db.session.add(Notification(
            user_id=task.assigned_admin_id,
            title="Lead follow-up due",
            body=f"{task.title} is due {task.due_at.strftime('%d %b %Y %H:%M')} UTC",
            category="follow_up",
            target_url=f"/admin/enquiries/{task.enquiry_id}",
        ))
    due_profiles = LeadProfile.query.filter(
        LeadProfile.follow_up_at.is_not(None),
        LeadProfile.follow_up_reminder_sent_at.is_(None),
        LeadProfile.follow_up_at <= now + timedelta(hours=24),
    ).order_by(LeadProfile.follow_up_at.asc()).with_for_update(skip_locked=True, of=LeadProfile).limit(200).all()
    for profile in due_profiles:
        profile.follow_up_reminder_sent_at = now
        db.session.add(Notification(
            user_id=profile.assigned_admin_id,
            title="Lead follow-up due",
            body=f"Lead enquiry #{profile.enquiry_id} follow-up is due {profile.follow_up_at.strftime('%d %b %Y %H:%M')} UTC",
            category="follow_up",
            target_url=f"/admin/enquiries/{profile.enquiry_id}",
        ))
    if due_tasks or due_profiles:
        db.session.commit()
    return len(due_tasks) + len(due_profiles)


def sweep_campaign_completion():
    """Close queued campaigns whose recipients were all suppressed or cancelled."""
    candidates = NewsletterCampaign.query.filter(NewsletterCampaign.status.in_(["queued", "sending", "scheduled"])).all()
    completed = 0
    for campaign in candidates:
        if campaign.status == "scheduled" and campaign.scheduled_at and campaign.scheduled_at > datetime.utcnow():
            continue
        pending = CampaignRecipient.query.filter(
            CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status.in_(["queued", "scheduled", "sending"]),
        ).count()
        if pending == 0:
            campaign.status = "completed"
            campaign.finished_at = datetime.utcnow()
            completed += 1
    if completed:
        db.session.commit()
    return completed


def process_campaign_batch(app, batch_size=20, minimum_interval=0.25):
    """Process durable recipient rows; Postgres row locks allow multiple worker processes."""
    activate_scheduled_campaigns()
    site_url = (app.config.get("SITE_URL") or "").strip()
    sender_ready = provider_configuration(app)["configured"]
    if sender_ready and site_url.startswith("https://") and ".example" not in site_url:
        queue_due_automations()
    queue_due_followup_reminders()
    processed = 0
    for _ in range(max(1, min(int(batch_size), 200))):
        now = datetime.utcnow()
        recipient = CampaignRecipient.query.join(NewsletterCampaign).filter(
            CampaignRecipient.status == "queued",
            CampaignRecipient.next_attempt_at <= now,
            NewsletterCampaign.status.in_(["queued", "sending"]),
        ).order_by(CampaignRecipient.id.asc()).with_for_update(skip_locked=True, of=CampaignRecipient).first()
        if not recipient:
            break
        campaign_id = recipient.campaign_id
        campaign = db.session.get(NewsletterCampaign, campaign_id)
        subscriber = db.session.get(NewsletterSubscriber, recipient.subscriber_id) if recipient.subscriber_id else None
        suppression = SubscriberSuppression.query.filter_by(email=recipient.email).first()
        if not subscriber or not subscriber.active or suppression or subscriber.email.lower() != recipient.email.lower():
            recipient.status = "suppressed"
            recipient.error_message = "Recipient no longer has active consent or is on the suppression list."
            db.session.commit()
            processed += 1
            _mark_campaign_completion(campaign_id)
            continue
        token_row = db.session.get(SubscriberToken, recipient.unsubscribe_token_id) if recipient.unsubscribe_token_id else None
        raw_token = secrets.token_urlsafe(32)
        if token_row is None:
            token_row = SubscriberToken(subscriber_id=subscriber.id, token_hash=hashlib.sha256(raw_token.encode()).hexdigest())
            db.session.add(token_row)
            db.session.flush()
            recipient.unsubscribe_token_id = token_row.id
        else:
            # Keep only a digest; the raw URL token is never stored in plaintext.
            token_row.token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
            token_row.used_at = None
        recipient.status = "sending"
        recipient.last_attempt_at = datetime.utcnow()
        recipient.attempts += 1
        campaign.status = "sending"
        db.session.commit()  # Reservation and token rotation commit atomically before network I/O.

        if not raw_token:
            recipient.status = "failed"
            recipient.error_message = "Unable to create the recipient unsubscribe token."
            db.session.commit()
            processed += 1
            _mark_campaign_completion(campaign_id)
            continue

        unsubscribe_link = unsubscribe_url(raw_token)
        html_body = (campaign.html_body or "").replace("{{unsubscribe_url}}", unsubscribe_link)
        text_body = (campaign.text_body or "") + f"\n\nUnsubscribe: {unsubscribe_link}"
        headers = {
            "List-Unsubscribe": f"<{unsubscribe_link}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
        try:
            message_id = send_email(
                app,
                to_email=recipient.email,
                subject=campaign.subject,
                html_body=html_body,
                text_body=text_body,
                sender_name=campaign.sender_name,
                sender_email=campaign.sender_email or None,
                headers=headers,
                idempotency_key=f"edurise-campaign-{campaign.id}-recipient-{recipient.id}",
            )
            recipient.status = "accepted"
            recipient.accepted_at = datetime.utcnow()
            recipient.provider_message_id = message_id[:180] if message_id else None
            recipient.error_message = ""
            if recipient.automation_execution_id:
                execution = db.session.get(AutomationExecution, recipient.automation_execution_id)
                if execution:
                    execution.status = "accepted"
                    execution.executed_at = datetime.utcnow()
            db.session.add(EmailDeliveryEvent(recipient_id=recipient.id, event_type="accepted", payload_json="{}"))
        except EmailDeliveryError as exc:
            recipient.error_message = str(exc)[:1000]
            if recipient.attempts < 5:
                recipient.status = "queued"
                recipient.next_attempt_at = datetime.utcnow() + timedelta(seconds=min(3600, 30 * (2 ** (recipient.attempts - 1))))
            else:
                recipient.status = "failed"
                db.session.add(Notification(
                    title="Newsletter delivery failed",
                    body=f"Campaign #{campaign.id} could not deliver to {recipient.email} after five attempts.",
                    category="campaign",
                    target_url=f"/admin/campaigns/{campaign.id}",
                ))
                if recipient.automation_execution_id:
                    execution = db.session.get(AutomationExecution, recipient.automation_execution_id)
                    if execution:
                        execution.status = "failed"
                        execution.error_message = recipient.error_message
                        execution.executed_at = datetime.utcnow()
        except Exception as exc:  # unexpected failure is persisted and retried conservatively
            logger.exception("Unexpected newsletter worker exception")
            recipient.error_message = f"Unexpected delivery error: {exc}"[:1000]
            recipient.status = "queued" if recipient.attempts < 5 else "failed"
            recipient.next_attempt_at = datetime.utcnow() + timedelta(seconds=min(3600, 30 * (2 ** (recipient.attempts - 1))))
            if recipient.status == "failed":
                db.session.add(Notification(
                    title="Newsletter delivery failed",
                    body=f"Campaign #{campaign.id} could not deliver to {recipient.email} after five attempts.",
                    category="campaign",
                    target_url=f"/admin/campaigns/{campaign.id}",
                ))
        db.session.commit()
        processed += 1
        _mark_campaign_completion(campaign_id)
        if minimum_interval:
            time.sleep(max(0, float(minimum_interval)))
    sweep_campaign_completion()
    return processed


def run_worker_forever(app, poll_seconds=10, batch_size=20, minimum_interval=0.25):
    logger.info("EduRise email worker started")
    while True:
        try:
            with app.app_context():
                processed = process_campaign_batch(app, batch_size=batch_size, minimum_interval=minimum_interval)
                if processed:
                    logger.info("Processed %s newsletter recipient(s)", processed)
        except Exception:
            logger.exception("Email worker cycle failed")
        time.sleep(max(2, int(poll_seconds)))
