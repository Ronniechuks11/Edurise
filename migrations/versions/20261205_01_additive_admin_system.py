"""Additive CRM, newsletter and admin workspace tables.

The revision creates any missing tables from the current metadata so a fresh
install is complete. On an existing site, legacy tables are left untouched by
checkfirst; downgrade removes only the new workspace tables.
"""
from alembic import op
from datetime import datetime
from sqlalchemy import case, literal, select
from extensions import db
import models  # noqa: F401 - registers the full model metadata

revision = "20261205_01"
down_revision = None
branch_labels = None
depends_on = None

NEW_TABLES = [
    "admin_access", "admin_activity_log", "lead_profile", "lead_activity", "lead_task",
    "subscriber_consent_event", "subscriber_suppression", "subscriber_token",
    "newsletter_campaign", "campaign_recipient", "email_delivery_event", "email_template",
    "email_automation", "automation_execution", "notification", "site_setting",
]


def upgrade():
    # Creates legacy tables only when absent (fresh database); existing records
    # and schemas are not dropped or replaced. New tables are added alongside.
    bind = op.get_bind()
    db.metadata.create_all(bind=bind, checkfirst=True)

    # Preserve every legacy enquiry and give it a pipeline profile, translating
    # existing status values into the new CRM stages exactly once.
    enquiry = db.metadata.tables["enquiry"]
    profile = db.metadata.tables["lead_profile"]
    now = datetime.utcnow()
    legacy_stage = case(
        (enquiry.c.status == "Pending", "Contacted"),
        (enquiry.c.status == "In progress", "Consultation Scheduled"),
        (enquiry.c.status == "Completed", "Won"),
        (enquiry.c.status == "Archived", "Archived"),
        else_="New Lead",
    )
    rows = select(
        enquiry.c.id, legacy_stage, literal("Normal"), literal("Website enquiry"),
        literal(""), literal(now), literal(now),
    ).where(~enquiry.c.id.in_(select(profile.c.enquiry_id)))
    bind.execute(profile.insert().from_select(
        ["enquiry_id", "stage", "priority", "source", "tags", "created_at", "updated_at"], rows
    ))


def downgrade():
    metadata = db.metadata
    tables = [metadata.tables[name] for name in reversed(NEW_TABLES) if name in metadata.tables]
    metadata.drop_all(bind=op.get_bind(), tables=tables, checkfirst=True)
