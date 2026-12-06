import hashlib
from datetime import datetime, timedelta
from io import BytesIO

from PIL import Image

import pytest

from app import create_app, seed_concept_projects, seed_marketing_defaults, seed_legacy_lead_profiles
from extensions import db
from models import (
    AdminUser, AdminAccess, Enquiry, NewsletterSubscriber, PortfolioProject,
    SubscriberSuppression, SubscriberToken, SubscriberConsentEvent, LeadProfile,
    NewsletterCampaign, CampaignRecipient, LeadTask, WebsitePopup,
)


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-only-key"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False
    RATELIMIT_ENABLED = False
    RATELIMIT_STORAGE_URI = "memory://"
    SITE_URL = "https://example.test"
    CONTACT_EMAIL = ""
    CONTACT_PHONE = ""
    WHATSAPP_NUMBER = ""
    CONTACT_LOCATION = "Nigeria"
    NEWSLETTER_DOUBLE_OPT_IN = False
    MAIL_PROVIDER = ""
    MAIL_DEFAULT_NAME = "EduRise"
    MAIL_DEFAULT_SENDER = ""
    EMAIL_WORKER_BATCH_SIZE = 5
    EMAIL_SEND_INTERVAL_SECONDS = 0


@pytest.fixture()
def app():
    application = create_app(TestConfig)
    with application.app_context():
        db.drop_all()
        db.create_all()
        seed_concept_projects()
        seed_marketing_defaults()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def submit_enquiry(client):
    return client.post("/enquiry", data={
        "full_name": "A School Proprietor",
        "email": "owner@example.com",
        "phone": "+234 800 000 0000",
        "school_name": "Example Learning Centre",
        "location": "Warri, Delta State",
        "school_category": "Primary",
        "school_stage": "Planning to establish a school",
        "enquiry_type": "New School Launch",
        "services": ["School Branding & Identity", "School Website Development"],
        "project_description": "We are planning a new school and need a clear digital launch plan.",
        "preferred_contact": "Email",
        "terms_consent": "yes",
    }, follow_redirects=True)


def login_admin(client, app, username="site-admin", role=None):
    with app.app_context():
        admin = AdminUser(username=username)
        admin.set_password("a-long-test-password-123")
        db.session.add(admin)
        db.session.flush()
        if role:
            db.session.add(AdminAccess(user_id=admin.id, role=role, is_active=True))
        db.session.commit()
    return client.post("/admin/login", data={
        "username": username, "password": "a-long-test-password-123"
    }, follow_redirects=True)


def test_public_pages_and_seo_routes(client):
    paths = [
        "/", "/new-school-launch", "/school-growth", "/solutions", "/our-work",
        "/about", "/contact", "/privacy", "/terms", "/newsletter/unsubscribe",
        "/robots.txt", "/sitemap.xml", "/health",
    ]
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path


def test_enquiry_is_saved_and_never_auto_subscribed(app, client):
    response = submit_enquiry(client)
    assert response.status_code == 200
    with app.app_context():
        enquiry = Enquiry.query.one()
        assert enquiry.status == "New"
        assert "School Website Development" in enquiry.services
        assert NewsletterSubscriber.query.filter_by(email="owner@example.com").first() is None
        assert LeadProfile.query.filter_by(enquiry_id=enquiry.id).one().stage == "New Lead"


def test_newsletter_subscription_can_be_withdrawn(app, client):
    response = client.post("/newsletter", data={
        "email": "subscriber@example.com", "consent": "yes"
    })
    assert response.status_code == 302
    response = client.post("/newsletter/unsubscribe", data={"email": "subscriber@example.com"})
    assert response.status_code == 302
    with app.app_context():
        subscriber = NewsletterSubscriber.query.one()
        assert subscriber.active is False
        assert SubscriberSuppression.query.filter_by(email=subscriber.email, reason="unsubscribe").first()


def test_double_opt_in_get_does_not_activate_without_post(app, client):
    app.config["NEWSLETTER_DOUBLE_OPT_IN"] = True
    response = client.post("/newsletter", data={
        "email": "pending@example.com", "consent": "yes"
    })
    assert response.status_code == 302
    with app.app_context():
        subscriber = NewsletterSubscriber.query.filter_by(email="pending@example.com").one()
        token = SubscriberToken.query.filter_by(subscriber_id=subscriber.id, token_type="confirmation").one()
        raw = "confirm-test-token"
        token.token_hash = hashlib.sha256(raw.encode()).hexdigest()
        db.session.commit()
        assert subscriber.active is False
    page = client.get(f"/newsletter/confirm/{raw}")
    assert page.status_code == 200
    with app.app_context():
        assert NewsletterSubscriber.query.filter_by(email="pending@example.com").one().active is False
    confirmed = client.post(f"/newsletter/confirm/{raw}")
    assert confirmed.status_code == 200
    with app.app_context():
        subscriber = NewsletterSubscriber.query.filter_by(email="pending@example.com").one()
        assert subscriber.active is True
        assert SubscriberConsentEvent.query.filter_by(email=subscriber.email, event="confirmed").first()


def test_campaign_audience_excludes_suppressed_contacts(app):
    from services.marketing import active_eligible_subscribers
    with app.app_context():
        allowed = NewsletterSubscriber(email="allowed@example.com", active=True)
        suppressed = NewsletterSubscriber(email="blocked@example.com", active=True)
        inactive = NewsletterSubscriber(email="inactive@example.com", active=False)
        db.session.add_all([allowed, suppressed, inactive])
        db.session.flush()
        db.session.add(SubscriberSuppression(email="blocked@example.com", reason="unsubscribe", source="test"))
        db.session.commit()
        recipients = active_eligible_subscribers("all_active")
        assert [row.email for row in recipients] == ["allowed@example.com"]


def test_one_click_unsubscribe_suppresses_queued_campaign_recipient(app, client):
    raw = "one-click-test-token"
    with app.app_context():
        subscriber = NewsletterSubscriber(email="list@example.com", active=True)
        db.session.add(subscriber)
        db.session.flush()
        campaign = NewsletterCampaign(
            name="Test campaign", subject="Test subject", preview_text="",
            sender_name="EduRise", sender_email="news@example.com",
            html_body="<p>Test</p>", text_body="Test", status="queued",
        )
        db.session.add(campaign)
        db.session.flush()
        token = SubscriberToken(
            subscriber_id=subscriber.id,
            token_hash=hashlib.sha256(raw.encode()).hexdigest(),
            token_type="unsubscribe",
        )
        db.session.add(token)
        db.session.flush()
        recipient = CampaignRecipient(
            campaign_id=campaign.id, subscriber_id=subscriber.id,
            email=subscriber.email, status="queued", unsubscribe_token_id=token.id,
        )
        db.session.add(recipient)
        db.session.commit()
    response = client.post(f"/newsletter/unsubscribe/{raw}")
    assert response.status_code == 200
    with app.app_context():
        subscriber = NewsletterSubscriber.query.filter_by(email="list@example.com").one()
        recipient = CampaignRecipient.query.one()
        assert subscriber.active is False
        assert recipient.status == "suppressed"
        assert SubscriberSuppression.query.filter_by(email=subscriber.email).first()


def test_admin_authentication_and_dashboard(app, client):
    denied = client.get("/admin/", follow_redirects=False)
    assert denied.status_code in (302, 401)
    logged_in = login_admin(client, app)
    assert logged_in.status_code == 200
    dashboard = client.get("/admin/")
    assert dashboard.status_code == 200
    assert b"EDURISE / BUSINESS COMMAND CENTRE" in dashboard.data


def test_editor_role_cannot_access_crm_but_can_manage_portfolio(app, client):
    assert login_admin(client, app, username="content-editor", role="editor").status_code == 200
    assert client.get("/admin/enquiries").status_code == 403
    assert client.get("/admin/projects").status_code == 200




def test_editor_cannot_change_business_settings(app, client):
    assert login_admin(client, app, username="restricted-editor", role="editor").status_code == 200
    denied = client.post("/admin/settings/business", data={"business_name": "Changed"})
    assert denied.status_code == 403

def test_provider_failure_is_saved_for_exponential_retry(app, monkeypatch):
    from services import worker
    from services.email_provider import EmailDeliveryError

    app.config.update({
        "MAIL_PROVIDER": "resend",
        "RESEND_API_KEY": "re_test_key",
        "MAIL_DEFAULT_SENDER": "news@example.com",
        "SITE_URL": "https://example.test",
    })

    def fail_delivery(*_args, **_kwargs):
        raise EmailDeliveryError("simulated provider outage")

    monkeypatch.setattr(worker, "send_email", fail_delivery)
    with app.app_context():
        subscriber = NewsletterSubscriber(email="retry@example.com", active=True)
        db.session.add(subscriber)
        db.session.flush()
        campaign = NewsletterCampaign(
            name="Retry test", subject="Provider retry", preview_text="",
            sender_name="EduRise", sender_email="news@example.com",
            html_body='<p>Test</p><a href="{{unsubscribe_url}}">Unsubscribe</a>',
            text_body="Test", status="queued",
        )
        db.session.add(campaign)
        db.session.flush()
        db.session.add(CampaignRecipient(
            campaign_id=campaign.id, subscriber_id=subscriber.id,
            email=subscriber.email, status="queued",
        ))
        db.session.commit()
        processed = worker.process_campaign_batch(app, batch_size=1, minimum_interval=0)
        assert processed == 1
        recipient = CampaignRecipient.query.one()
        assert recipient.status == "queued"
        assert recipient.attempts == 1
        assert recipient.error_message == "simulated provider outage"
        assert recipient.next_attempt_at > recipient.last_attempt_at


def test_due_follow_up_creates_one_notification(app):
    from services.worker import queue_due_followup_reminders
    from datetime import datetime, timedelta
    from models import Notification
    with app.app_context():
        enquiry = Enquiry(
            full_name="School Owner", email="owner2@example.com", phone="+2348000000000",
            school_name="Learning Centre", location="Warri", school_category="Primary",
            school_stage="Existing school", enquiry_type="School Growth",
            services="School Website Development", project_description="Website improvement requested.",
        )
        db.session.add(enquiry)
        db.session.flush()
        task = LeadTask(
            enquiry_id=enquiry.id, title="Call school owner", due_at=datetime.utcnow() + timedelta(hours=2),
        )
        db.session.add(task)
        db.session.commit()
        assert queue_due_followup_reminders() == 1
        assert queue_due_followup_reminders() == 0
        assert Notification.query.filter_by(category="follow_up").count() == 1




def test_profile_follow_up_creates_one_notification(app):
    from services.worker import queue_due_followup_reminders
    from datetime import datetime, timedelta
    from models import Notification
    with app.app_context():
        enquiry = Enquiry(
            full_name="Profile Lead", email="profile@example.com", phone="+2348000000000",
            school_name="Profile School", location="Warri", school_category="Primary",
            school_stage="Existing school", enquiry_type="School Growth",
            services="Website", project_description="Lead with a follow-up date.",
        )
        db.session.add(enquiry)
        db.session.flush()
        profile = LeadProfile(enquiry_id=enquiry.id, stage="Contacted", follow_up_at=datetime.utcnow() + timedelta(hours=1))
        db.session.add(profile)
        db.session.commit()
        assert queue_due_followup_reminders() == 1
        assert queue_due_followup_reminders() == 0
        assert Notification.query.filter_by(category="follow_up").count() == 1

def test_session_version_revokes_existing_admin_sessions(app, client):
    assert login_admin(client, app, username="session-admin", role="manager").status_code == 200
    with app.app_context():
        access = AdminAccess.query.join(AdminUser).filter(AdminUser.username == "session-admin").one()
        access.session_version += 1
        db.session.commit()
    response = client.get("/admin/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/login?next=%2Fadmin%2F")



def test_existing_records_survive_additive_table_creation(app):
    with app.app_context():
        admin = AdminUser(username="legacy-admin")
        admin.set_password("legacy-password-long-123")
        enquiry = Enquiry(
            full_name="Legacy Contact", email="legacy@example.com", phone="+2348000000000",
            school_name="Legacy School", location="Warri", school_category="Primary",
            school_stage="Existing school", enquiry_type="School Growth",
            services="Website", project_description="Legacy enquiry record.",
        )
        subscriber = NewsletterSubscriber(email="legacy-subscriber@example.com", active=True)
        project = PortfolioProject(
            title="Legacy concept", slug="legacy-concept", category="Concept",
            description="Existing demonstration entry.", image_path="images/library-reading.jpg",
            label="Concept project",
        )
        db.session.add_all([admin, enquiry, subscriber, project])
        db.session.commit()
        db.create_all()  # The additive operation must not remove existing rows.
        assert AdminUser.query.filter_by(username="legacy-admin").one()
        assert Enquiry.query.filter_by(email="legacy@example.com").one()
        assert NewsletterSubscriber.query.filter_by(email="legacy-subscriber@example.com").one()
        assert PortfolioProject.query.filter_by(slug="legacy-concept").one()

def test_legacy_enquiry_status_is_mapped_to_pipeline_once(app):
    with app.app_context():
        enquiry = Enquiry(
            full_name="Pending Lead", email="pending@example.com", phone="+2348000000000",
            school_name="Pending School", location="Warri", school_category="Primary",
            school_stage="Existing school", enquiry_type="School Growth",
            services="Website", project_description="Legacy pending enquiry.", status="Pending",
        )
        db.session.add(enquiry)
        db.session.commit()
        seed_legacy_lead_profiles()
        profile = LeadProfile.query.filter_by(enquiry_id=enquiry.id).one()
        assert profile.stage == "Contacted"
        seed_legacy_lead_profiles()
        assert LeadProfile.query.filter_by(enquiry_id=enquiry.id).count() == 1

def test_seed_portfolio_is_explicitly_labelled(app):
    with app.app_context():
        projects = PortfolioProject.query.all()
        assert len(projects) >= 3
        assert all(project.label in {"Concept project", "Demonstration"} for project in projects)


def _popup_image_upload():
    output = BytesIO()
    Image.new("RGB", (160, 120), (190, 220, 130)).save(output, format="PNG")
    output.seek(0)
    return output


def _popup_form_data(**overrides):
    data = {
        "headline": "Admissions are now open",
        "description": "Discover how EduRise can help your school prepare for a stronger year.",
        "additional_info": "Speak with our team to plan the next steps.",
        "button_text": "Book a consultation",
        "button_url": "/contact",
        "frequency": "once_session",
        "is_enabled": "yes",
        "submit_action": "publish",
    }
    data.update(overrides)
    return data


def test_popup_admin_requires_authentication_and_is_available_to_editor(app, client):
    assert client.get("/admin/popups", follow_redirects=False).status_code in (302, 401)
    assert login_admin(client, app, username="popup-editor", role="editor").status_code == 200
    response = client.get("/admin/popups")
    assert response.status_code == 200
    assert b"Website Popups" in response.data
    assert b"Create New Popup" in response.data


def test_popup_create_upload_publish_edit_and_unpublish(app, client):
    assert login_admin(client, app, username="popup-manager", role="manager").status_code == 200
    data = _popup_form_data(popup_image=(_popup_image_upload(), "campaign-banner.png"))
    created = client.post("/admin/popups/new", data=data, content_type="multipart/form-data")
    assert created.status_code == 302

    with app.app_context():
        popup = WebsitePopup.query.one()
        popup_id = popup.id
        image_path = popup.image_path
        assert popup.is_published is True
        assert popup.is_enabled is True
        assert popup.frequency == "once_session"
        assert image_path.startswith("uploads/popups/popup-")
        uploaded_path = app.static_folder + "/" + image_path
        assert __import__("os").path.isfile(uploaded_path)

    public = client.get("/")
    assert public.status_code == 200
    assert b"Admissions are now open" in public.data
    assert b"Book a consultation" in public.data
    assert b'data-frequency="once_session"' in public.data
    assert b"uploads/popups/popup-" in public.data
    with app.test_client() as asset_client:
        image_response = asset_client.get("/static/" + image_path)
        assert image_response.status_code == 200
        assert image_response.mimetype == "image/png"

    edited = client.post(f"/admin/popups/{popup_id}/edit", data=_popup_form_data(
        headline="New EduRise announcement", description="Updated message", button_text="Get started",
        button_url="https://example.test/start", submit_action="publish",
    ), follow_redirects=False)
    assert edited.status_code == 302
    assert b"New EduRise announcement" in client.get("/").data

    unpublished = client.post(f"/admin/popups/{popup_id}/publication", data={"action": "unpublish"})
    assert unpublished.status_code == 302
    assert b"New EduRise announcement" not in client.get("/").data
    republished = client.post(f"/admin/popups/{popup_id}/publication", data={"action": "publish"})
    assert republished.status_code == 302
    assert b"New EduRise announcement" in client.get("/").data

    deleted = client.post(f"/admin/popups/{popup_id}/delete", data={})
    assert deleted.status_code == 302
    with app.app_context():
        assert WebsitePopup.query.count() == 0
        assert not __import__("os").path.exists(uploaded_path)


def test_popup_draft_scheduled_and_expired_items_are_not_public(app, client):
    now = datetime.utcnow()
    with app.app_context():
        db.session.add_all([
            WebsitePopup(headline="A draft only", is_enabled=True, is_published=False),
            WebsitePopup(headline="A future announcement", is_enabled=True, is_published=True,
                         starts_at=now + timedelta(days=2)),
            WebsitePopup(headline="An expired announcement", is_enabled=True, is_published=True,
                         expires_at=now - timedelta(days=1)),
            WebsitePopup(headline="A disabled announcement", is_enabled=False, is_published=True),
        ])
        db.session.commit()

    response = client.get("/")
    assert response.status_code == 200
    assert b"A draft only" not in response.data
    assert b"A future announcement" not in response.data
    assert b"An expired announcement" not in response.data
    assert b"A disabled announcement" not in response.data


def test_only_one_eligible_popup_is_rendered_and_selected_public_ctas_are_premium(app, client):
    with app.app_context():
        db.session.add_all([
            WebsitePopup(headline="Earlier announcement", is_enabled=True, is_published=True),
            WebsitePopup(headline="Latest announcement", is_enabled=True, is_published=True),
        ])
        db.session.commit()
    response = client.get("/")
    assert response.status_code == 200
    assert response.data.count(b'class="site-popup"') == 1
    assert b"Launch Your School" in response.data
    assert b"button-lime button-premium" in response.data
