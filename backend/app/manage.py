"""Operator commands for a RayHR deployment.

Run inside the backend image, with the same environment as the API::

    python -m app.manage check
    python -m app.manage migrate
    python -m app.manage create-organisation --name "Acme Ltd" --slug acme \\
        --admin-email ada@acme.example --admin-name "Ada Lovelace"
    python -m app.manage issue-link --email ada@acme.example

``check`` is a preflight: it reports every unsafe production setting, whether the database
is reachable, migrated and enforces row-level security, and whether Redis answers. It exits
non-zero if anything would stop RayHR running safely.

``migrate`` upgrades the database schema, and leaves alone one that a newer release has
already migrated, so rolling back a release works.

``create-organisation`` is how a new deployment gets its first organisation: it creates the
organisation with its standard roles and invites its first administrator. ``issue-link``
gives an existing account a fresh invitation or password link, for when an administrator
is locked out. Both are recorded in the audit trail as the command line, and print the link
so it can be passed on when email isn't set up yet. Treat a printed link like a password:
it signs in whoever opens it first.
"""

import argparse
import re
import sys
from dataclasses import dataclass, field
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import Settings

OPERATOR = "RayHR operator (command line)"
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$")
COUNTRY = re.compile(r"^[A-Z]{2}$")

Level = Literal["ok", "info", "warn", "FAIL"]


@dataclass
class Report:
    lines: list[tuple[Level, str]] = field(default_factory=list)

    def add(self, level: Level, message: str) -> None:
        self.lines.append((level, message))

    @property
    def failed(self) -> bool:
        return any(level == "FAIL" for level, _ in self.lines)


# --- check --------------------------------------------------------------------------------

def _check_database(settings: Settings, report: Report) -> None:
    # An engine of our own: the app's session module refuses to load while production
    # settings are unsafe, and this check should still say what else is wrong.
    from sqlalchemy import create_engine, text

    from app.database.migrations import CURRENT_REVISIONS, schema_state

    engine = create_engine(settings.database_url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as conn:
            version = conn.scalar(text("SHOW server_version"))
            user, superuser, bypass = conn.execute(text(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user")).one()
            try:
                current = set(conn.scalars(CURRENT_REVISIONS).all())
            except Exception:  # noqa: BLE001 - no alembic_version table: never migrated
                conn.rollback()
                current = set()
    except Exception as exc:  # noqa: BLE001
        report.add("FAIL", f"Database unreachable: {type(exc).__name__}: "
                           f"{str(exc).splitlines()[0] if str(exc) else ''}".rstrip(": "))
        return
    finally:
        engine.dispose()

    report.add("ok", f"Database reachable (PostgreSQL {version.split()[0]}) as {user}")
    if superuser or bypass:
        report.add("FAIL" if settings.is_production else "warn",
                   f"Database role {user} is a superuser or has BYPASSRLS, so row-level "
                   "security doesn't apply to it. Connect as an ordinary role that owns "
                   "the schema.")
    else:
        report.add("ok", "Row-level security applies to the database role")

    state = schema_state(current)
    if not current:
        report.add("FAIL", "Database has not been migrated: run alembic upgrade head")
    elif state == "current":
        report.add("ok", f"Schema is current ({', '.join(sorted(current))})")
    elif state == "behind":
        report.add("FAIL", f"Schema is behind this release ({', '.join(sorted(current))}): "
                           "run alembic upgrade head")
    elif state == "ahead":
        report.add("warn", "Schema is ahead of this release: a newer release has migrated "
                           "it. Fine during a rolling upgrade; otherwise upgrade this one.")
    else:
        report.add("warn", "Schema version not checked: this build has no migrations")


def _check_redis(settings: Settings, report: Report) -> None:
    if settings.rate_limit_store != "redis" or settings.redis_url is None:
        report.add("info", "Rate limits are kept per API process (no Redis)")
        return
    import redis

    client = redis.Redis.from_url(settings.redis_url.get_secret_value(),
                                  socket_timeout=3, socket_connect_timeout=3)
    try:
        client.ping()
    except Exception as exc:  # noqa: BLE001
        report.add("FAIL", f"Redis unreachable: {type(exc).__name__}")
    else:
        report.add("ok", "Redis reachable")
    finally:
        client.close()


def _check_features(settings: Settings, report: Report) -> None:
    mode = settings.email_mode
    if mode == "smtp":
        report.add("ok", f"Email goes out through {settings.smtp_host}:{settings.smtp_port}")
    elif mode == "not_configured":
        report.add("warn", "Email isn't configured (RAYHR_SMTP_HOST and RAYHR_EMAIL_FROM): "
                           "invitations and password links can't be emailed")

    if settings.secrets_key is None:
        report.add("warn", "RAYHR_SECRETS_KEY isn't set, so single sign-on can't be "
                           "configured")
    else:
        from cryptography.fernet import Fernet

        try:
            Fernet(settings.secrets_key.get_secret_value())
        except ValueError:
            report.add("FAIL", "RAYHR_SECRETS_KEY isn't a valid Fernet key")
        else:
            report.add("ok", "Secrets key is valid")

    if settings.is_production and settings.metrics_enabled and not settings.metrics_token:
        report.add("info", "Metrics are off: set RAYHR_METRICS_TOKEN to scrape /metrics")

    if settings.ai_api_key is None:
        report.add("info", "AI assistance is off: RayHR works without it")
    elif settings.ai_base_url and not settings.ai_model:
        report.add("FAIL", "RAYHR_AI_BASE_URL is set without RAYHR_AI_MODEL; other "
                           "providers have no default model")
    else:
        report.add("ok", f"AI assistance is on ({settings.ai_model or 'default model'})")

    from app.knowledge import ocr

    works, message = ocr.self_test(settings.ocr_enabled, settings.ocr_languages)
    if works:
        report.add("ok", message)
    elif not settings.ocr_enabled:
        report.add("info", "Text recognition is off: scanned PDFs and images in the policy "
                           "library can't be searched")
    else:
        report.add("warn", f"{message} Scanned PDFs and images in the policy library can't "
                           "be searched until it works")


def check(settings: Settings | None = None) -> Report:
    settings = settings or Settings()
    report = Report()
    from app import __version__

    report.add("info", f"RayHR {__version__}, environment: {settings.environment}")
    problems = settings.production_problems()
    for problem in problems:
        report.add("FAIL", problem)
    if settings.is_production and not problems:
        report.add("ok", "Settings are safe for production")
    _check_database(settings, report)
    _check_redis(settings, report)
    _check_features(settings, report)
    return report


def _run_check(_: argparse.Namespace) -> int:
    report = check()
    for level, message in report.lines:
        print(f"  {level:<5} {message}")
    print("\nPreflight failed." if report.failed else "\nPreflight passed.")
    return 1 if report.failed else 0


# --- migrate ------------------------------------------------------------------------------

def migrate(settings: Settings | None = None) -> str:
    """Upgrade the database to this release's schema. Returns the state found first.

    A database a newer release has already migrated is left alone, so rolling back to the
    previous release works: migrations are written to keep it working. Plain ``alembic
    upgrade head`` would stop there, on revisions it doesn't know."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    from app.database.migrations import CURRENT_REVISIONS, MIGRATIONS, schema_state

    settings = settings or Settings()
    engine = create_engine(settings.database_url)
    try:
        with engine.connect() as conn:
            try:
                current = set(conn.scalars(CURRENT_REVISIONS).all())
            except Exception:  # noqa: BLE001 - a new database: no alembic_version yet
                current = set()
    finally:
        engine.dispose()
    state = schema_state(current) if current else "behind"
    if state == "ahead":
        print(f"The database is at a newer release's schema ({', '.join(sorted(current))}); "
              "leaving it as it is. This release still runs on it.")
        return state
    cfg = Config(str(MIGRATIONS.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(MIGRATIONS))
    command.upgrade(cfg, "head")  # takes a database lock, so parallel runs take turns
    return state


def _run_migrate(_: argparse.Namespace) -> int:
    migrate()
    return 0


# --- accounts -----------------------------------------------------------------------------

def _operator(organisation_id):  # noqa: ANN001, ANN202
    from app.core.permissions import PERMISSIONS
    from app.services.audit import Actor
    from app.services.users import Caller

    # The person at the server's command line can already do anything; the actor records
    # that the change came from there, not from someone signed in.
    return Caller(actor=Actor.system(organisation_id, label=OPERATOR),
                  permissions=frozenset(PERMISSIONS))


def _print_link(email: str, url: str, purpose: str, emailed: bool) -> None:
    print(f"{purpose} link for {email}:\n\n  {url}\n")
    print("It works once. Treat it like a password: whoever opens it first sets the "
          "password.")
    if emailed:
        print(f"It has also been queued for email to {email}.")
    else:
        print("Email isn't configured, so pass it on yourself, over a channel you trust.")


def create_organisation(*, name: str, slug: str, admin_email: str, admin_name: str,
                        country_code: str | None = None, timezone: str = "UTC"):  # noqa: ANN201
    """Create an organisation and invite its first administrator. Returns (org, user, link)."""
    from sqlalchemy import select

    from app.core.errors import BusinessRuleError, ConflictError
    from app.database.session import system_session
    from app.models import Organisation, Role
    from app.services import audit, users
    from app.services.organisations import provision_organisation

    name, slug = name.strip(), slug.strip().lower()
    if not name:
        raise BusinessRuleError("Give the organisation a name")
    if not SLUG.match(slug):
        raise BusinessRuleError("The slug may use lowercase letters, digits and hyphens, "
                                "and can't start or end with a hyphen")
    if country_code is not None:
        country_code = country_code.strip().upper()
        if not COUNTRY.match(country_code):
            raise BusinessRuleError("The country code is two letters, such as GB or NG")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise BusinessRuleError(f"Unknown time zone {timezone!r}; use a name such as "
                                "Europe/London") from None

    with system_session() as db:
        if db.scalar(select(Organisation.id).where(Organisation.slug == slug)):
            raise ConflictError(f"An organisation with the slug {slug!r} already exists")
        org = provision_organisation(db, name=name, slug=slug, country_code=country_code,
                                     timezone=timezone)
        caller = _operator(org.id)
        audit.record(db, caller.actor, action="organisation.created", category="admin",
                     entity_type="organisation", entity_id=org.id,
                     summary=f"Created the organisation {name} from the command line",
                     details={"slug": slug, "country_code": country_code,
                              "timezone": timezone})
        admin = db.scalar(select(Role).where(Role.organisation_id == org.id,
                                             Role.key == "org_admin"))
        # Commits the organisation, roles, account and audit entries together; nothing is
        # kept if the invitation fails (an email already in use, say).
        user, link = users.invite(db, caller, email=admin_email, full_name=admin_name,
                                  role_ids=[admin.id], employee_id=None)
        return org, user, link


def issue_link(*, email: str):  # noqa: ANN201
    """A fresh invitation (never signed in) or password reset link. Returns (user, link)."""
    from sqlalchemy import select

    from app.core.errors import NotFoundError
    from app.database.session import system_session
    from app.models import User
    from app.services import users
    from app.services.auth import normalise_email

    with system_session() as db:
        user = db.scalar(select(User).where(User.email == normalise_email(email)))
        if user is None:
            raise NotFoundError(f"No RayHR account uses {email}")
        return users.send_link(db, _operator(user.organisation_id), user.id)


def _run_create_organisation(args: argparse.Namespace) -> int:
    org, user, link = create_organisation(
        name=args.name, slug=args.slug, admin_email=args.admin_email,
        admin_name=args.admin_name, country_code=args.country, timezone=args.timezone)
    print(f"Created {org.name} ({org.slug}) and invited {user.full_name} as its "
          "Organisation Administrator.\n")
    _print_link(user.email, link.url, "Invitation", link.email.status.value == "queued")
    return 0


def _run_issue_link(args: argparse.Namespace) -> int:
    user, link = issue_link(email=args.email)
    purpose = "Invitation" if link.token and link.token.purpose.value == "invite" \
        else "Password reset"
    _print_link(user.email, link.url, purpose, link.email.status.value == "queued")
    return 0


# --- entry point --------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.manage",
                                     description="Operator commands for RayHR.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="Preflight: settings, database, migrations, Redis"
                   ).set_defaults(run=_run_check)

    sub.add_parser("migrate", help="Upgrade the database schema (a newer one is left alone)"
                   ).set_defaults(run=_run_migrate)

    org = sub.add_parser("create-organisation",
                         help="Create an organisation and invite its first administrator")
    org.add_argument("--name", required=True, help="Display name, such as 'Acme Ltd'")
    org.add_argument("--slug", required=True, help="Short unique id, such as 'acme'")
    org.add_argument("--admin-email", required=True)
    org.add_argument("--admin-name", required=True)
    org.add_argument("--country", help="Two-letter country code, such as GB")
    org.add_argument("--timezone", default="UTC", help="Such as Europe/London (default UTC)")
    org.set_defaults(run=_run_create_organisation)

    link = sub.add_parser("issue-link",
                          help="A new invitation or password reset link for an account")
    link.add_argument("--email", required=True)
    link.set_defaults(run=_run_issue_link)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command != "check":
        problems = Settings().production_problems()
        if problems:
            print("Fix these settings first (python -m app.manage check lists everything):",
                  *(f"  {p}" for p in problems), sep="\n", file=sys.stderr)
            return 1
    from app.core.errors import DomainError

    try:
        return args.run(args)
    except DomainError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
