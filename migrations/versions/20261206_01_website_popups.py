"""Add the admin-managed website popup table.

This migration is strictly additive and leaves all existing tables and records
untouched.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261206_01"
down_revision = "20261205_01"
branch_labels = None
depends_on = None


def upgrade():
    # The previous baseline migration creates all currently registered metadata
    # tables on a brand-new database. On an existing installation it has
    # already run, so this table will not exist yet. Guard both paths.
    if sa.inspect(op.get_bind()).has_table("website_popup"):
        return
    op.create_table(
        "website_popup",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("headline", sa.String(length=140), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("additional_info", sa.Text(), nullable=False, server_default=""),
        sa.Column("image_path", sa.String(length=500), nullable=True),
        sa.Column("button_text", sa.String(length=70), nullable=False, server_default=""),
        sa.Column("button_url", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("frequency", sa.String(length=24), nullable=False, server_default="once_session"),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("starts_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("admin_user.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_website_popup_is_enabled", "website_popup", ["is_enabled"])
    op.create_index("ix_website_popup_is_published", "website_popup", ["is_published"])
    op.create_index("ix_website_popup_starts_at", "website_popup", ["starts_at"])
    op.create_index("ix_website_popup_expires_at", "website_popup", ["expires_at"])
    op.create_index("ix_website_popup_created_at", "website_popup", ["created_at"])
    op.create_index(
        "ix_website_popup_public_window", "website_popup",
        ["is_published", "is_enabled", "starts_at", "expires_at"],
    )


def downgrade():
    op.drop_index("ix_website_popup_public_window", table_name="website_popup")
    op.drop_index("ix_website_popup_created_at", table_name="website_popup")
    op.drop_index("ix_website_popup_expires_at", table_name="website_popup")
    op.drop_index("ix_website_popup_starts_at", table_name="website_popup")
    op.drop_index("ix_website_popup_is_published", table_name="website_popup")
    op.drop_index("ix_website_popup_is_enabled", table_name="website_popup")
    op.drop_table("website_popup")
