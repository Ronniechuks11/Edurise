from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash
from sqlalchemy import UniqueConstraint, Index
from extensions import db


class AdminUser(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    last_login_at = db.Column(db.DateTime)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Enquiry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(254), nullable=False, index=True)
    phone = db.Column(db.String(40), nullable=False)
    school_name = db.Column(db.String(180), default="")
    location = db.Column(db.String(180), nullable=False)
    school_category = db.Column(db.String(80), default="")
    school_stage = db.Column(db.String(100), nullable=False)
    enquiry_type = db.Column(db.String(100), nullable=False)
    services = db.Column(db.Text, default="")
    project_description = db.Column(db.Text, nullable=False)
    preferred_contact = db.Column(db.String(40), default="Email")
    status = db.Column(db.String(30), default="New", nullable=False, index=True)
    internal_notes = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class PortfolioProject(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    slug = db.Column(db.String(170), unique=True, nullable=False, index=True)
    category = db.Column(db.String(90), nullable=False)
    description = db.Column(db.Text, nullable=False)
    image_path = db.Column(db.String(500), nullable=False)
    label = db.Column(db.String(60), default="Concept project")
    featured = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class NewsletterSubscriber(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    consented_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)


# The following tables are additive extensions. Existing enquiry, subscriber,
# portfolio and administrator records remain in their original tables.

class AdminAccess(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="CASCADE"), unique=True, nullable=False)
    role = db.Column(db.String(32), default="super_admin", nullable=False, index=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    session_version = db.Column(db.Integer, default=1, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class AdminActivityLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="SET NULL"), nullable=True, index=True)
    action = db.Column(db.String(60), nullable=False, index=True)
    object_type = db.Column(db.String(60), default="", nullable=False)
    object_id = db.Column(db.String(80), default="", nullable=False)
    summary = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)


class LeadProfile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    enquiry_id = db.Column(db.Integer, db.ForeignKey("enquiry.id", ondelete="CASCADE"), unique=True, nullable=False)
    stage = db.Column(db.String(40), default="New Lead", nullable=False, index=True)
    priority = db.Column(db.String(20), default="Normal", nullable=False, index=True)
    source = db.Column(db.String(100), default="Website enquiry", nullable=False)
    follow_up_at = db.Column(db.DateTime, index=True)
    follow_up_reminder_sent_at = db.Column(db.DateTime)
    assigned_admin_id = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="SET NULL"), nullable=True, index=True)
    tags = db.Column(db.String(500), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class LeadActivity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    enquiry_id = db.Column(db.Integer, db.ForeignKey("enquiry.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_admin_id = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="SET NULL"), nullable=True)
    activity_type = db.Column(db.String(40), default="note", nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)


class LeadTask(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    enquiry_id = db.Column(db.Integer, db.ForeignKey("enquiry.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(180), nullable=False)
    due_at = db.Column(db.DateTime, nullable=False, index=True)
    status = db.Column(db.String(20), default="open", nullable=False, index=True)
    assigned_admin_id = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    completed_at = db.Column(db.DateTime)
    reminder_sent_at = db.Column(db.DateTime)


class SubscriberConsentEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    subscriber_id = db.Column(db.Integer, db.ForeignKey("newsletter_subscriber.id", ondelete="SET NULL"), nullable=True, index=True)
    email = db.Column(db.String(254), nullable=False, index=True)
    event = db.Column(db.String(30), nullable=False)
    source = db.Column(db.String(160), default="", nullable=False)
    ip_address = db.Column(db.String(64), default="", nullable=False)
    user_agent = db.Column(db.String(300), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)


class SubscriberSuppression(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    reason = db.Column(db.String(30), nullable=False, index=True)
    source = db.Column(db.String(100), default="", nullable=False)
    detail = db.Column(db.String(500), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class SubscriberToken(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    subscriber_id = db.Column(db.Integer, db.ForeignKey("newsletter_subscriber.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    token_type = db.Column(db.String(20), default="unsubscribe", nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    used_at = db.Column(db.DateTime)


class NewsletterCampaign(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    subject = db.Column(db.String(220), nullable=False)
    preview_text = db.Column(db.String(250), default="", nullable=False)
    sender_name = db.Column(db.String(120), default="EduRise", nullable=False)
    sender_email = db.Column(db.String(254), default="", nullable=False)
    html_body = db.Column(db.Text, nullable=False)
    text_body = db.Column(db.Text, nullable=False)
    audience_key = db.Column(db.String(40), default="all_active", nullable=False)
    status = db.Column(db.String(24), default="draft", nullable=False, index=True)
    scheduled_at = db.Column(db.DateTime, index=True)
    created_by = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class CampaignRecipient(db.Model):
    __table_args__ = (UniqueConstraint("campaign_id", "email", name="uq_campaign_recipient_email"), Index("ix_recipient_queue", "status", "next_attempt_at"))
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("newsletter_campaign.id", ondelete="CASCADE"), nullable=False, index=True)
    subscriber_id = db.Column(db.Integer, db.ForeignKey("newsletter_subscriber.id", ondelete="SET NULL"), nullable=True, index=True)
    email = db.Column(db.String(254), nullable=False, index=True)
    status = db.Column(db.String(24), default="queued", nullable=False, index=True)
    attempts = db.Column(db.Integer, default=0, nullable=False)
    next_attempt_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    last_attempt_at = db.Column(db.DateTime)
    accepted_at = db.Column(db.DateTime)
    provider_message_id = db.Column(db.String(180), index=True)
    unsubscribe_token_id = db.Column(db.Integer, db.ForeignKey("subscriber_token.id", ondelete="SET NULL"), nullable=True)
    automation_execution_id = db.Column(db.Integer, db.ForeignKey("automation_execution.id", ondelete="SET NULL"), nullable=True, index=True)
    error_message = db.Column(db.String(1000), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class EmailDeliveryEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    recipient_id = db.Column(db.Integer, db.ForeignKey("campaign_recipient.id", ondelete="SET NULL"), nullable=True, index=True)
    provider_event_id = db.Column(db.String(180), unique=True, nullable=True)
    event_type = db.Column(db.String(60), nullable=False, index=True)
    payload_json = db.Column(db.Text, default="{}", nullable=False)
    occurred_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)


class EmailTemplate(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    subject = db.Column(db.String(220), nullable=False)
    preview_text = db.Column(db.String(250), default="", nullable=False)
    html_body = db.Column(db.Text, nullable=False)
    text_body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class EmailAutomation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    trigger = db.Column(db.String(60), nullable=False, index=True)
    delay_minutes = db.Column(db.Integer, default=0, nullable=False)
    subject = db.Column(db.String(220), nullable=False)
    html_body = db.Column(db.Text, nullable=False)
    text_body = db.Column(db.Text, nullable=False)
    enabled = db.Column(db.Boolean, default=False, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class AutomationExecution(db.Model):
    __table_args__ = (UniqueConstraint("automation_id", "subscriber_id", name="uq_automation_subscriber"),)
    id = db.Column(db.Integer, primary_key=True)
    automation_id = db.Column(db.Integer, db.ForeignKey("email_automation.id", ondelete="CASCADE"), nullable=False, index=True)
    subscriber_id = db.Column(db.Integer, db.ForeignKey("newsletter_subscriber.id", ondelete="CASCADE"), nullable=False, index=True)
    status = db.Column(db.String(24), default="scheduled", nullable=False, index=True)
    due_at = db.Column(db.DateTime, nullable=False, index=True)
    executed_at = db.Column(db.DateTime)
    error_message = db.Column(db.String(1000), default="", nullable=False)


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="CASCADE"), nullable=True, index=True)
    title = db.Column(db.String(180), nullable=False)
    body = db.Column(db.String(500), default="", nullable=False)
    category = db.Column(db.String(40), default="general", nullable=False)
    target_url = db.Column(db.String(500), default="", nullable=False)
    read_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)


class SiteSetting(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True, nullable=False)
    value = db.Column(db.Text, default="", nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class WebsitePopup(db.Model):
    """Admin-managed announcement shown at most once at a time on public pages."""
    __tablename__ = "website_popup"
    __table_args__ = (
        Index("ix_website_popup_public_window", "is_published", "is_enabled", "starts_at", "expires_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    headline = db.Column(db.String(140), nullable=False)
    description = db.Column(db.String(1000), default="", nullable=False)
    additional_info = db.Column(db.Text, default="", nullable=False)
    image_path = db.Column(db.String(500), nullable=True)
    button_text = db.Column(db.String(70), default="", nullable=False)
    button_url = db.Column(db.String(1000), default="", nullable=False)
    frequency = db.Column(db.String(24), default="once_session", nullable=False)
    is_enabled = db.Column(db.Boolean, default=True, nullable=False, index=True)
    is_published = db.Column(db.Boolean, default=False, nullable=False, index=True)
    starts_at = db.Column(db.DateTime, nullable=True, index=True)
    expires_at = db.Column(db.DateTime, nullable=True, index=True)
    created_by = db.Column(db.Integer, db.ForeignKey("admin_user.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    @property
    def publication_status(self):
        now = datetime.utcnow()
        if not self.is_published:
            return "Draft"
        if not self.is_enabled:
            return "Disabled"
        if self.expires_at and self.expires_at <= now:
            return "Expired"
        if self.starts_at and self.starts_at > now:
            return "Scheduled"
        return "Published"
