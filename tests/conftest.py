import os
import sys

import pytest
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from quizflow import billing, create_app, studio  # noqa: E402

QUICK = "pbkdf2:sha256:1000"

PG = os.getenv("TEST_DATABASE_URL")
if PG:
    assert "test" in PG, "TEST_DATABASE_URL is wiped by the tests; its name must contain 'test'"


@pytest.fixture
def db_url(tmp_path):
    if not PG:
        return f"sqlite:///{tmp_path}/t.db"
    engine = create_engine(PG, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    return PG


@pytest.fixture
def app(db_url, monkeypatch):
    # Emptied, not removed: removing them would let the real values in .env back in, and tests would send real email.
    for name in ("MAIL_SERVER", "RESEND_API_KEY", "RESEND_WEBHOOK_SECRET", "RESEND_RESULTS_TEMPLATE_ID",
                 "RESEND_REPORTS_TEMPLATE_ID", "RESEND_ACCOUNTS_TEMPLATE_ID", "RESEND_TRIALS_TEMPLATE_ID", "FREE_TRIAL", "ADMIN_EMAIL_RECIPIENT", "SITE_URL",
                 "CRON_SECRET", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "")
    # The real setting takes half a second per password, by design. Tests hash hundreds of them.
    for module in (billing, studio):
        monkeypatch.setattr(module, "HASH", QUICK)
    monkeypatch.setattr(studio, "DUMMY_HASH", generate_password_hash("nobody", method=QUICK))
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "correct-horse")
    app = create_app({"DATABASE_URL": db_url, "SECRET_KEY": "k" * 32, "ADMIN_PASSWORD": "correct-horse"})
    yield app
    from quizflow.models import db
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


class Browser:
    """A test client with its own cookies that sends the CSRF header."""

    def __init__(self, app):
        self.client = app.test_client()

    def __call__(self, method, path, /, expect=200, **data):
        r = self.client.open("/api" + path, method=method, json=data if method != "GET" else None,
                             headers={"X-QuizFlow": "1"})
        assert r.status_code == expect, (r.status_code, r.get_data(as_text=True))
        return r.get_json()


@pytest.fixture
def browser(app):
    return lambda: Browser(app)


@pytest.fixture
def admin(browser):
    b = browser()
    b("POST", "/staff/login", username="admin", password="correct-horse")
    return b
