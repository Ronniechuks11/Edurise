# EduRise — Digital Foundations. Stronger Schools.

A responsive, multi-page Flask website for an education-focused digital growth agency. This release keeps the existing public website and original database records, and adds a private business workspace for CRM operations, consent-managed newsletter campaigns, a database-backed email queue, role-based access, activity records, media uploads and operational reporting.

## Existing public website preserved

The existing homepage and public routes remain in place: New School Launch, School Growth, Solutions, Our Work, About, Contact, Privacy Policy, Terms, sitemap, robots and health checks. Existing `Enquiry`, `NewsletterSubscriber`, `PortfolioProject` and `AdminUser` records are not dropped or replaced. The original portfolio concept/demo labels remain intact.

## New admin workspace

Sign in at `/admin/login`.

- **Command centre:** live database counts, date filters, enquiry trend chart, status distribution and audit activity.
- **CRM:** searchable and filterable enquiries, pagination, legacy status compatibility, lead pipeline stages, priority, source, tags, assignment, follow-up reminders from lead dates and tasks, interaction history, direct enquiry email and CSV export.
- **Portfolio & media:** existing portfolio CRUD plus an authenticated media-library interface with JPEG/PNG/WebP content verification, a 5 MB image limit and safe file names. Uploaded files live under the public static-assets directory, so upload only images intended for public website use. A referenced portfolio image cannot be deleted from the media library.
- **Website Popups:** an admin-managed announcement editor with verified JPEG/PNG/WebP uploads, immediate visual preview, drafts, publish/unpublish, scheduled start and expiration dates, enabled/disabled controls and once-per-session / once-per-day / every-visit display rules. The public shared layout displays at most one eligible popup across public pages. Uploaded popup images are stored under `app/static/uploads/popups/`.
- **Selective premium buttons:** the existing square-inspired button design remains intact; only selected public conversion CTAs receive refined hover, active, shadow and keyboard-focus styling. Admin buttons and lightweight text links are not globally restyled.
- **Subscriber management:** active/inactive directory, suppression controls, consent event records, eligible-subscriber CSV export and evidence-checked CSV import.
- **Campaign studio:** HTML composer, plain-text alternative, reusable email templates, campaign drafts, test delivery, audience selection, final approval, scheduling, duplicate and cancel actions.
- **Delivery queue:** persistent recipient states, provider acceptance, delivery events, failure details, up to five attempts with exponential delay, and per-recipient suppression rechecks.
- **Automations:** configurable subscriber welcome email with optional delay, pause/resume and execution history. New enquiry records are never automatically treated as newsletter consent.
- **Notifications, reports and access control:** audit-linked alerts, operational reports, password changes, administrator roles, account activation and session-version revocation when an administrator changes a password or access is changed.
- **Site settings:** business contact details, homepage announcement banner, newsletter footer, default audience and double-opt-in preference. Saving a homepage announcement publishes it immediately; other public page content remains in the existing templates.
- **Database backup:** an admin-only one-time SQLite backup download. Production PostgreSQL backups should be configured with the database hosting provider.

### Administrator roles

- **Super Admin:** full workspace and access-management permissions.
- **Manager:** CRM, portfolio, marketing, website popup management and reports.
- **Editor:** portfolio and media workspace plus website popup management, without business identity settings.
- **Marketing Admin:** subscribers, campaigns, templates, automations, reports and website popup management.

Accounts created before the role table existed remain fully privileged for compatibility until a role is explicitly assigned. New accounts created from Team & Access receive an explicit role. Inactive assigned accounts cannot authenticate.

## Local installation

Python 3.10+ is recommended.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env               # On Android/Termux: nano .env
flask --app run.py db upgrade
flask --app run.py init-db
flask --app run.py create-admin
python run.py
```

Open `http://127.0.0.1:5000` on the same device. Normal web startup does not silently create or alter database tables. For a fresh install and an existing deployment, take a backup first, then apply the migration and seed defaults before creating the first administrator. The `create-admin` command prompts for a username and a unique password of at least 12 characters. There is no public administrator sign-up route.

The initial revision creates any missing tables on a fresh database. On an existing database, it leaves the original enquiry, subscriber, portfolio and administrator tables in place, adds the CRM/marketing tables, and maps legacy enquiry statuses into the new pipeline profile table; downgrade removes only those new workspace tables. The `init-db` command seeds concept portfolio examples only when the portfolio is empty and creates missing email templates/automation defaults. Future schema changes should be made as new Flask-Migrate revisions and reviewed before deployment. The website popup table is introduced by the additive `20261206_01` revision; the existing baseline revision is also compatible with fresh databases. Set `AUTO_CREATE_DB=true` only for disposable local development; keep it false in production. Popup schedules use `POPUP_TIMEZONE` (default `Africa/Lagos`) in the admin editor and are stored in UTC.

On Android/Termux, run the same `flask` commands from the project directory after activating the virtual environment.

## Email provider setup

The campaign queue will not attempt real delivery until a provider is configured. It never silently falls back to fake or console delivery.

### Resend

1. Verify the sending domain with Resend and complete the provider's DNS requirements.
2. Set the environment variables:

```dotenv
MAIL_PROVIDER=resend
MAIL_DEFAULT_NAME=EduRise
MAIL_DEFAULT_SENDER=news@your-verified-domain.com
RESEND_API_KEY=re_...
SITE_URL=https://your-live-domain.com
```

3. Create a Resend webhook pointing to `https://your-live-domain.com/webhooks/resend` and set `RESEND_WEBHOOK_SECRET` to its signing secret. The webhook validates the Svix signature and timestamp before accepting delivery, bounce, complaint, open and click events.
4. Enable HTTPS and set `SESSION_COOKIE_SECURE=true`.

### SMTP alternative

Set `MAIL_PROVIDER=smtp`, `MAIL_DEFAULT_NAME`, `MAIL_DEFAULT_SENDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` and TLS settings. For common submission servers use `SMTP_USE_TLS=true` with `SMTP_USE_SSL=false`; use SSL only when the host requires an implicit-TLS connection.

API keys and passwords are environment-only. They are never rendered in the admin interface or stored in application settings. Sending a test email from a campaign does not send to subscribers.

## Newsletter consent and suppression

- A visitor must explicitly tick the newsletter consent checkbox.
- Enquiry contact details are stored only for handling that enquiry and are not added to the newsletter audience.
- `NEWSLETTER_DOUBLE_OPT_IN=true` makes new subscriptions inactive until the email confirmation link is used. The admin's Newsletter Settings toggle can override the environment default after the database has been initialised. The confirmation message requires a configured provider.
- Every campaign email has a per-recipient, unguessable unsubscribe token and one-click unsubscribe headers. The database stores only the token digest.
- Unsubscribing immediately marks the subscriber inactive, creates a suppression record and stops queued recipient jobs. The worker checks active consent and suppression again immediately before delivery.
- Bounces and complaints received through the signed Resend webhook suppress that address. CSV imports cannot override any suppression record.
- The subscriber import accepts a UTF-8 CSV with `email`, `consent`, `consent_source` and `consented_at` columns. `consent` must be `yes`, `true` or `1`, and a real ISO timestamp and source are required. Up to 500 rows are processed per upload; unsupported, duplicate, unverified or suppressed contacts are skipped.

## Background email worker

Run the web application and the email worker as separate processes. The worker claims persistent database recipient rows, so closing the browser or admin page does not stop a campaign. Campaign schedules are entered in the browser’s local time, converted to UTC and activated by the worker when their scheduled time arrives.

```bash
flask --app run.py run-email-worker
```

To run one bounded batch for diagnosis:

```bash
flask --app run.py process-email-queue
```

The worker uses database row locking (`FOR UPDATE SKIP LOCKED`) with PostgreSQL to allow multiple worker processes to claim different rows. SQLite is intended for local development and should not be used for a multi-worker production deployment. If a process exits while a row is marked `sending`, inspect that recipient before manually intervening; it is not automatically resent because provider acceptance may have occurred before the process stopped. This avoids blind duplicate delivery.

The current automation trigger is newsletter subscriber creation/confirmation. Delayed welcome messages are supported. Monthly recurring campaigns and engagement-driven re-engagement workflows are not implemented in this release and should not be represented as active features.

## Production deployment

Install production dependencies and serve the Flask app:

```bash
pip install -r requirements-production.txt
flask --app run.py db upgrade
flask --app run.py init-db
flask --app run.py create-admin   # Run once for the first production administrator.
gunicorn --workers 2 --bind 0.0.0.0:$PORT wsgi:application
```

Run the background worker as a separate service/process with:

```bash
flask --app run.py run-email-worker
```

The included `Procfile` declares both `web` and `worker` process types for platforms that support Procfile workers. Set a managed PostgreSQL `DATABASE_URL`, persistent rate-limit storage, a real `SECRET_KEY`, `SITE_URL`, email credentials and HTTPS cookie settings before launch. Use a persistent disk/object store for uploaded media if the hosting filesystem is ephemeral.

## Website popup operations

Open **Admin → Website Popups** to create an announcement. The image is optional; when supplied, the server verifies its real image format, limits uploads to 5 MB and optimizes it before saving a uniquely named file. The public popup is automatically added through the shared public layout. A scheduled popup becomes eligible at its start date and is automatically hidden after its expiration date.

The publication list reports Draft, Scheduled, Published, Expired or Disabled. If multiple records are eligible at once, only the most recently updated eligible popup is rendered. Visitor dismissal is stored in the browser using the selected session/day frequency; selecting Every visit skips persistent dismissal storage.

After updating the application code, back up the database and run the migration from the project root:

```bash
flask --app run.py db current
flask --app run.py db upgrade
flask --app run.py db current
```

The new migration adds only `website_popup`; it does not recreate or delete existing enquiry, subscriber, portfolio or administrator records. On production hosts with ephemeral filesystems, configure persistent storage for `app/static/uploads/` or move the upload directory to a persistent media store before enabling uploads.

## Tests

Install development dependencies and run:

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The test suite covers public routes, enquiry capture and non-subscription, explicit newsletter consent, scanner-safe double opt-in, suppression and one-click unsubscribe, campaign audience filtering, admin authentication and role checks, session-version revocation, queue retry state, follow-up reminders, popup access/creation/image upload/edit/publish/unpublish/delete/scheduling/expiry/public visibility, selective public CTA styling and preservation of existing records when new tables are created. External provider delivery and signed webhook events should also be exercised with a controlled provider account after environment configuration.

## Important operational limits

This is a substantial functional upgrade, but not every item in the original enterprise wish list is included. The current release does not include a full blog/page CMS, a general-purpose condition/action workflow builder, multi-image portfolio galleries or drag-and-drop ordering, automated monthly recurring or engagement-based re-engagement campaigns, a restore UI, or provider event analytics for SMTP (SMTP reports submission acceptance only). Subscriber selection currently supports all active, recent 30/90-day audiences and manually selected recipients from the first 100 eligible contacts. The homepage announcement, business contact settings and newsletter footer are editable; the rest of the public website's content and layout remain in the existing templates. The public site also now uses scanner-safe newsletter confirmation/unsubscribe pages.

The original legal pages remain starter copy and should be reviewed against actual EduRise practices and applicable requirements before public launch.
