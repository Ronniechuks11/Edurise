import hashlib
import html
import secrets
from datetime import datetime, timedelta

import bleach
from flask import current_app
from sqlalchemy import and_, or_, false

from extensions import db
from models import (
    CampaignRecipient, NewsletterCampaign, NewsletterSubscriber,
    SubscriberSuppression, SubscriberToken,
)

ALLOWED_EMAIL_TAGS = {
    "a", "p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li",
    "h1", "h2", "h3", "blockquote", "hr", "img", "span", "div",
}
ALLOWED_EMAIL_ATTRIBUTES = {
    "a": ["href", "title", "target", "rel"],
    "img": ["src", "alt", "width", "height"],
    "td": ["align", "valign", "colspan"],
    "table": ["role", "width", "cellpadding", "cellspacing", "border"],
    "th": ["align"],
}


def sanitise_email_html(value):
    cleaned = bleach.clean(
        value or "", tags=ALLOWED_EMAIL_TAGS,
        attributes=ALLOWED_EMAIL_ATTRIBUTES, protocols={"https", "http", "mailto"},
        strip=True,
    )
    return cleaned[:60000]


def html_to_text(value):
    text = bleach.clean(value or "", tags=set(), strip=True)
    return html.unescape(text).replace("\r", "").strip()[:30000]


def new_unsubscribe_token(subscriber_id):
    raw = secrets.token_urlsafe(32)
    row = SubscriberToken(subscriber_id=subscriber_id, token_hash=hashlib.sha256(raw.encode()).hexdigest())
    db.session.add(row)
    db.session.flush()
    return row, raw


def active_eligible_subscribers(audience="all_active", selected_ids=None, now=None):
    now = now or datetime.utcnow()
    query = NewsletterSubscriber.query.filter_by(active=True)
    if audience == "recent_30":
        query = query.filter(NewsletterSubscriber.consented_at >= now - timedelta(days=30))
    elif audience == "recent_90":
        query = query.filter(NewsletterSubscriber.consented_at >= now - timedelta(days=90))
    if selected_ids is not None:
        selected_ids = [int(value) for value in selected_ids if str(value).isdigit()]
        query = query.filter(NewsletterSubscriber.id.in_(selected_ids)) if selected_ids else query.filter(false())
    suppressed = db.session.query(SubscriberSuppression.email)
    return query.filter(~NewsletterSubscriber.email.in_(suppressed)).order_by(NewsletterSubscriber.id.asc()).all()


def queue_campaign(campaign, selected_ids=None, scheduled_at=None):
    """Snapshot eligible recipients. The worker rechecks consent and suppression at send time."""
    subscribers = active_eligible_subscribers(campaign.audience_key, selected_ids)
    created = 0
    for subscriber in subscribers:
        exists = CampaignRecipient.query.filter_by(campaign_id=campaign.id, email=subscriber.email).first()
        if exists:
            continue
        token, _raw = new_unsubscribe_token(subscriber.id)
        recipient = CampaignRecipient(
            campaign_id=campaign.id,
            subscriber_id=subscriber.id,
            email=subscriber.email,
            status="scheduled" if scheduled_at else "queued",
            next_attempt_at=scheduled_at or datetime.utcnow(),
            unsubscribe_token_id=token.id,
        )
        db.session.add(recipient)
        created += 1
    campaign.scheduled_at = scheduled_at
    campaign.status = "scheduled" if scheduled_at else "queued"
    campaign.started_at = datetime.utcnow() if not scheduled_at else None
    db.session.flush()
    return created


def unsubscribe_url(raw_token):
    # This function also runs in the standalone worker, where there is no request context.
    # The token is URL-safe output from secrets.token_urlsafe, so it needs no path rewriting.
    return f"{current_app.config['SITE_URL'].rstrip('/')}/newsletter/unsubscribe/{raw_token}"
