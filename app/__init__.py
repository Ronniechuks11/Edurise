from datetime import datetime
from pathlib import Path
from getpass import getpass
import re
from urllib.parse import urlsplit

from flask import Flask, render_template, session, request
from flask_login import current_user

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from config import Config
from extensions import db, login_manager, csrf, limiter, migrate
from models import AdminUser, AdminAccess, PortfolioProject, EmailTemplate, EmailAutomation, Notification, SiteSetting, Enquiry, LeadProfile, WebsitePopup


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "admin.login"
    login_manager.login_message = "Please sign in to access the admin area."
    login_manager.login_message_category = "info"
    csrf.init_app(app)
    limiter.init_app(app)
    migrate.init_app(app, db)

    from app.public import bp as public_bp
    from app.admin import bp as admin_bp
    app.register_blueprint(public_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")

    @app.route("/googlee3424370c0985eb2.html")
    def google_site_verification():
        return "google-site-verification: googlee3424370c0985eb2.html", 200, {"Content-Type": "text/plain; charset=utf-8"}

    @login_manager.user_loader
    def load_user(user_id):
        try:
            user = db.session.get(AdminUser, int(user_id))
            if user:
                access = AdminAccess.query.filter_by(user_id=user.id).first()
                if access:
                    if not access.is_active:
                        return None
                    if session.get("edurise_admin_session_version") != access.session_version:
                        return None
            return user
        except (TypeError, ValueError):
            return None

    @app.context_processor
    def inject_site_data():
        def safe_social_url(value):
            value = (value or "").strip()
            parsed = urlsplit(value)
            return value if parsed.scheme == "https" and parsed.netloc else ""

        admin_permissions = set()
        admin_role_label = "Administrator"
        unread_notifications = 0
        if current_user.is_authenticated:
            from app.admin.permissions import current_role, ROLE_PERMISSIONS, ROLE_LABELS
            role = current_role(current_user)
            admin_permissions = ROLE_PERMISSIONS.get(role, set())
            admin_role_label = ROLE_LABELS.get(role, "Administrator")
            unread_notifications = Notification.query.filter(
                Notification.read_at.is_(None),
                (Notification.user_id == current_user.id) | (Notification.user_id.is_(None)),
            ).count()
        stored_settings = {row.key: row.value for row in SiteSetting.query.all()}
        active_popup = None
        if request.blueprint == "public":
            now = datetime.utcnow()
            active_popup = WebsitePopup.query.filter(
                WebsitePopup.is_published.is_(True),
                WebsitePopup.is_enabled.is_(True),
                (WebsitePopup.starts_at.is_(None) | (WebsitePopup.starts_at <= now)),
                (WebsitePopup.expires_at.is_(None) | (WebsitePopup.expires_at > now)),
            ).order_by(WebsitePopup.updated_at.desc(), WebsitePopup.id.desc()).first()
        return {
            "active_popup": active_popup,
            "admin_permissions": admin_permissions,
            "admin_role_label": admin_role_label,
            "unread_notifications": unread_notifications,
            "current_year": datetime.utcnow().year,
            "business_name": stored_settings.get("business_name", "EduRise"),
            "contact_email": stored_settings.get("official_email", app.config.get("CONTACT_EMAIL", "")),
            "contact_phone": stored_settings.get("official_phone", app.config.get("CONTACT_PHONE", "")),
            "whatsapp_number": "".join(ch for ch in stored_settings.get("whatsapp_number", app.config.get("WHATSAPP_NUMBER", "")) if ch.isdigit()),
            "contact_location": stored_settings.get("contact_location", app.config.get("CONTACT_LOCATION", "Nigeria")),
            "site_announcement": stored_settings.get("homepage_announcement", ""),
            "newsletter_footer": stored_settings.get("newsletter_footer", "EduRise — Digital Foundations. Stronger Schools."),
            "social_instagram": safe_social_url(app.config.get("SOCIAL_INSTAGRAM", "")),
            "social_facebook": safe_social_url(app.config.get("SOCIAL_FACEBOOK", "")),
            "social_linkedin": safe_social_url(app.config.get("SOCIAL_LINKEDIN", "")),
            "social_tiktok": safe_social_url(app.config.get("SOCIAL_TIKTOK", "")),
        }

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline' https://api.fontshare.com; font-src 'self' data: https://fonts.gstatic.com https://cdn.fontshare.com; script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'self'; frame-ancestors 'none'",
        )
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.cli.command("create-admin")
    def create_admin():
        """Create the first administrator from a secure interactive prompt."""
        username = input("Admin username: ").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", username):
            raise SystemExit("Use 3–80 letters, numbers, dots, underscores or hyphens.")
        if AdminUser.query.filter_by(username=username).first():
            raise SystemExit("That username already exists.")
        password = getpass("Password (at least 12 characters): ")
        confirm = getpass("Confirm password: ")
        if len(password) < 12 or password != confirm:
            raise SystemExit("Passwords must match and contain at least 12 characters.")
        user = AdminUser(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
        db.session.add(AdminAccess(user_id=user.id, role="super_admin", is_active=True))
        db.session.commit()
        print("Administrator created. Keep the password private.")

    @app.cli.command("run-email-worker")
    def run_email_worker():
        """Run the persistent database-backed newsletter worker."""
        from services.worker import run_worker_forever
        run_worker_forever(
            app,
            poll_seconds=app.config.get("EMAIL_WORKER_POLL_SECONDS", 10),
            batch_size=app.config.get("EMAIL_WORKER_BATCH_SIZE", 20),
            minimum_interval=app.config.get("EMAIL_SEND_INTERVAL_SECONDS", 0.25),
        )

    @app.cli.command("process-email-queue")
    def process_email_queue():
        """Process one bounded batch of queued newsletter recipients."""
        from services.worker import process_campaign_batch
        with app.app_context():
            count = process_campaign_batch(app, batch_size=app.config.get("EMAIL_WORKER_BATCH_SIZE", 20), minimum_interval=app.config.get("EMAIL_SEND_INTERVAL_SECONDS", 0.25))
            print(f"Processed {count} recipient(s).")

    @app.cli.command("init-db")
    def init_db():
        """Create missing database tables."""
        db.create_all()
        seed_concept_projects()
        seed_legacy_lead_profiles()
        seed_marketing_defaults()
        print("Database tables and CRM profiles are ready.")

    with app.app_context():
        if app.config.get("AUTO_CREATE_DB", False):
            db.create_all()
            seed_concept_projects()
            seed_legacy_lead_profiles()
            seed_marketing_defaults()

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("public/404.html"), 404

    @app.errorhandler(500)
    def server_error(_error):
        db.session.rollback()
        return render_template("public/500.html"), 500

    return app


def seed_concept_projects():
    """Seed clearly labelled demonstration entries; these are not client claims."""
    if PortfolioProject.query.count():
        return
    projects = [
        PortfolioProject(
            title="A clearer first impression",
            slug="school-identity-concept",
            category="School branding",
            description="A demonstration identity direction exploring how a school's values, colours and visual language can work together across digital and print touchpoints.",
            image_path="images/student-portrait.jpg",
            label="Concept project",
            featured=True,
        ),
        PortfolioProject(
            title="Learning, made visible",
            slug="school-website-concept",
            category="Website concept",
            description="A sample school website direction built around useful information, welcoming photography and a clear path for prospective families.",
            image_path="images/library-reading.jpg",
            label="Demonstration",
            featured=True,
        ),
        PortfolioProject(
            title="The admissions journey",
            slug="admissions-experience-demo",
            category="Admission experience",
            description="A demonstration of a more organised digital admissions journey, from the first enquiry to the next steps families need to understand.",
            image_path="images/science-class.jpg",
            label="Demonstration",
            featured=True,
        ),
        PortfolioProject(
            title="A connected school community",
            slug="school-community-campaign",
            category="Digital campaign",
            description="A sample campaign direction showing how purposeful school photography and clear messaging can help families understand a learning environment.",
            image_path="images/students-together.jpg",
            label="Concept project",
            featured=False,
        ),
    ]
    db.session.add_all(projects)
    db.session.commit()


def seed_legacy_lead_profiles():
    """Idempotently map existing enquiry statuses into CRM pipeline stages."""
    stage_map = {"New": "New Lead", "Pending": "Contacted", "In progress": "Consultation Scheduled",
                 "Completed": "Won", "Archived": "Archived"}
    existing_ids = db.session.query(LeadProfile.enquiry_id)
    missing = Enquiry.query.filter(~Enquiry.id.in_(existing_ids)).yield_per(500)
    now = datetime.utcnow()
    for enquiry in missing:
        db.session.add(LeadProfile(enquiry_id=enquiry.id, stage=stage_map.get(enquiry.status, "New Lead"),
                                   priority="Normal", source="Website enquiry", tags="", created_at=now, updated_at=now))
    db.session.commit()


def seed_marketing_defaults():
    """Create reusable starter emails without enabling any automatic sends."""
    templates = [
        ("EduRise Monthly Newsletter", "The EduRise monthly briefing", "Ideas and updates for building stronger schools.",
         "<h1>Ideas for stronger schools</h1><p>Welcome to the EduRise monthly briefing. Each edition brings practical ideas for school founders, leaders and teams.</p><h2>In this edition</h2><ul><li>A useful school growth insight</li><li>A digital improvement worth considering</li><li>One practical next step for your school</li></ul><p>Thank you for being part of the EduRise community.</p>"),
        ("New School Launch Insights", "Planning a stronger school launch", "A few foundations to think through before opening day.",
         "<h1>Build your school launch on clear foundations</h1><p>A strong school launch is more than an opening date. It takes a clear identity, a useful digital presence and a thoughtful admissions journey.</p><h2>Start with the essentials</h2><p>Make it easy for families to understand your values, programmes, location and next steps.</p>"),
        ("School Digital Growth Updates", "A digital growth note from EduRise", "Practical ways to make your school's digital presence work harder.",
         "<h1>Make your digital presence more useful</h1><p>Your website, admissions information and communication channels should help families take the next step with confidence.</p><p>Review the questions families ask most often, then make the answers easy to find.</p>"),
    ]
    import bleach
    for name, subject, preview, body in templates:
        if not EmailTemplate.query.filter_by(name=name).first():
            db.session.add(EmailTemplate(name=name, subject=subject, preview_text=preview, html_body=body,
                                        text_body=bleach.clean(body, tags=[], strip=True)))
    welcome = EmailAutomation.query.filter_by(name="New subscriber welcome email").first()
    if welcome is None:
        body = "<h1>Welcome to EduRise</h1><p>Thank you for subscribing to EduRise updates. We share practical ideas and useful news for schools building stronger digital foundations.</p><p>We are glad to have you in the community.</p>"
        welcome = EmailAutomation(name="New subscriber welcome email", trigger="subscriber.created", delay_minutes=0,
                                  subject="Welcome to EduRise updates", html_body=body,
                                  text_body="Welcome to EduRise. Thank you for subscribing to our updates.",
                                  enabled=False)
        db.session.add(welcome)
    db.session.commit()
