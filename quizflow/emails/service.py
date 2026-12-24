"""The email queue.

A row is saved in the same transaction as the quiz result or payment it is
about, then sent afterwards. So an email problem can never undo either one, and
nothing is lost if Resend is down.

Nothing is sent twice, because:
- the table allows one row per kind of email and submission (or payment);
- a row is claimed before it is sent, so two servers cannot both send it;
- Resend gets the same idempotency key on every try, and forgets keys after
  24 hours, so a try whose outcome is unknown is never repeated after 23.
"""
import re
import time
from datetime import timedelta

from flask import current_app
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..core import EMAIL_RE
from ..models import EmailLog, Setting, db, utcnow
from . import accounts, config, reports, results, trials

BUILDERS = {"results": results.build, "reports": reports.build, "accounts": accounts.build,
            "trials": trials.build}

RETRY_MINUTES = (1, 5, 30, 120, 360)  # then it is marked as failed
GIVE_UP = timedelta(days=3)
KEY_LIFETIME = timedelta(hours=23)
TIMEOUT = 8  # seconds for one call to Resend
RUN_SECONDS = 8  # how long one request may keep sending
LEASE_SECONDS = 60


def enqueue(kind, reference_id, recipient):
    """Adds an email to the caller's transaction. Never raises, so it cannot stop a submission or payment."""
    if not config.enabled(kind):
        return False
    recipient = (recipient or "").strip().lower()
    if not EMAIL_RE.match(recipient):
        current_app.logger.error("No valid address for %s email %s", kind, reference_id)
        return False
    now = utcnow()
    try:
        with db.session.begin_nested():  # a failure here undoes only this row
            db.session.add(EmailLog(
                email_type=kind, reference_id=reference_id, recipient=recipient, sender=config.KINDS[kind].sender,
                template_id=config.template_id(kind), status="pending", next_attempt_at=now, queued_at=now))
    except IntegrityError:
        return False  # already queued
    except SQLAlchemyError:
        current_app.logger.exception("Could not queue %s email %s", kind, reference_id)
        return False
    return True


def send_now(kind, reference_id):
    """Sends one queued email straight away. True if Resend took it; otherwise the queue tries again later."""
    try:
        row = EmailLog.query.filter_by(email_type=kind, reference_id=reference_id).first()
        if not row:
            return False
        _deliver(row)
        db.session.refresh(row)
        return row.status not in ("pending", "failed", "bounced")
    except Exception:  # the caller's own work is already saved and must still succeed
        db.session.rollback()
        current_app.logger.exception("Could not send %s email %s", kind, reference_id)
        return False


def _next_due(within=0):
    return EmailLog.query.filter(EmailLog.status == "pending",
                                 EmailLog.next_attempt_at <= utcnow() + timedelta(seconds=within)).order_by(
        EmailLog.next_attempt_at, EmailLog.id).first()


def run():
    """Sends what is due, for a few seconds at most. Returns True if more is due within seconds."""
    if not config.api_key():
        return False
    if not _next_due():
        return _next_due(10) is not None
    # One sender at a time: a whole class submits together, and Resend allows 10 requests a second.
    lease = _take_lease()
    if not lease:
        return True
    try:
        stop = time.monotonic() + RUN_SECONDS
        while time.monotonic() < stop:
            row = _next_due()
            if not row:
                break
            _deliver(row)
        return _next_due(10) is not None
    finally:
        db.session.rollback()
        db.session.execute(update(Setting).where(Setting.key == "email_lease", Setting.value == lease).values(value=""))
        db.session.commit()


def _take_lease():
    now = utcnow()
    if not db.session.get(Setting, "email_lease"):
        db.session.add(Setting(key="email_lease", value=""))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
    lease = (now + timedelta(seconds=LEASE_SECONDS)).isoformat(timespec="seconds")
    taken = db.session.execute(update(Setting).where(
        Setting.key == "email_lease", Setting.value < now.isoformat(timespec="seconds")).values(value=lease)).rowcount
    db.session.commit()
    return lease if taken else None


def _change(row_id, **values):
    """Only while pending: a webhook may already have reported something newer."""
    changed = db.session.execute(update(EmailLog).where(EmailLog.id == row_id, EmailLog.status == "pending").values(
        updated_at=utcnow(), **values)).rowcount
    db.session.commit()
    return changed


def _fail(row_id, why):
    current_app.logger.error("Email %s failed: %s", row_id, why)
    _change(row_id, status="failed", error_message=why)


def _deliver(row):
    now, row_id, kind, reference_id, recipient = utcnow(), row.id, row.email_type, row.reference_id, row.recipient
    unsure_since, attempts = row.maybe_sent_at, row.attempts + 1
    if unsure_since and now - unsure_since > KEY_LIFETIME:
        return _fail(row_id, "Resend never confirmed this email. Not tried again, because it may have been sent.")
    if now - row.queued_at > GIVE_UP:
        return _fail(row_id, row.error_message or "Could not be sent within 3 days.")
    # Claim it. If the server dies while sending, the row becomes due again in five minutes.
    claimed = db.session.execute(update(EmailLog).where(
        EmailLog.id == row_id, EmailLog.status == "pending", EmailLog.next_attempt_at <= now).values(
        next_attempt_at=now + timedelta(minutes=5), attempts=attempts, updated_at=now,
        maybe_sent_at=unsure_since or now)).rowcount
    db.session.commit()
    if not claimed:
        return None

    try:
        variables = BUILDERS[kind](reference_id, recipient)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not write %s email %s", kind, reference_id)
        return _retry(row_id, attempts, "Could not prepare this email. See the server log.", unsure_since)
    if variables is None:
        return _fail(row_id, "Not sent: the record is gone, or this person may no longer see it.")

    template, tag = config.template_id(kind) or row.template_id, _tag(row)
    db.session.commit()  # do not hold a database connection while waiting for Resend
    error = None
    try:
        email_id = _call_resend(kind, recipient, template, variables, tag)
    except Exception as raised:
        error, email_id = raised, None
    if error is None:
        if not _change(row_id, status="accepted", resend_email_id=email_id, sent_at=utcnow(), error_message=None,
                       template_id=template):
            db.session.execute(update(EmailLog).where(EmailLog.id == row_id, EmailLog.resend_email_id.is_(None)).values(
                resend_email_id=email_id, sent_at=utcnow()))
            db.session.commit()
        return None

    code, name = _status(error), getattr(error, "error_type", "")
    why = _describe(error)
    current_app.logger.warning("Resend refused email %s: %s", row_id, why)
    if name == "invalid_idempotent_request":  # an earlier try got through, and the result was re-marked since
        _change(row_id, status="accepted", sent_at=now, error_message="Sent on an earlier try.")
    elif code in (401, 403, 429):
        _pause(row_id, attempts, name, why, unsure_since)
    elif code in (400, 422):
        _fail(row_id, why)
    elif 400 <= code < 500:
        _retry(row_id, attempts, why, unsure_since)
    else:  # no answer, or a server error: it may have been sent
        _retry(row_id, attempts, why, unsure_since or now)
    return None


def _tag(row):
    """Names one email in one round of tries. A retry by the admin starts a new round."""
    return f"{row.id}-{row.queued_at:%Y%m%d%H%M%S}"


def _call_resend(kind, recipient, template, variables, tag):
    import resend  # here, so that pages do not wait for it to load
    from resend.http_client_requests import RequestsClient
    resend.api_key = config.api_key()
    resend.default_http_client = RequestsClient(timeout=TIMEOUT)
    sender = config.KINDS[kind].sender
    # No subject: the template's own is used, so it can be changed in Resend.
    sent = resend.Emails.send({
        "from": sender, "to": [recipient], "reply_to": sender,
        "template": {"id": template, "variables": variables},
        "tags": [{"name": "email_log", "value": tag}, {"name": "type", "value": kind}],
    }, {"idempotency_key": f"quizflow-{kind}/{tag}"})
    return sent["id"]


def _status(error):
    try:
        return int(getattr(error, "code", 500))
    except (TypeError, ValueError):
        return 500


def _private(message):
    """Error text is kept in the log, so without anybody's address."""
    return re.sub(r"\S+@\S+", "[address]", " ".join(str(message).split()))[:300]


def _describe(error):
    return _private(f"{getattr(error, 'error_type', type(error).__name__)}: {error}")


def _retry(row_id, attempts, why, unsure_since):
    if attempts > len(RETRY_MINUTES):
        return _fail(row_id, why)
    _change(row_id, error_message=why, maybe_sent_at=unsure_since,
            next_attempt_at=utcnow() + timedelta(minutes=RETRY_MINUTES[attempts - 1]))


def _pause(row_id, attempts, name, why, unsure_since):
    """The account cannot send right now, so every waiting email waits and none uses up a try."""
    now = utcnow()
    if name == "daily_quota_exceeded":  # resets at midnight UTC
        until = now.replace(hour=0, minute=5, second=0, microsecond=0) + timedelta(days=1)
    elif name == "monthly_quota_exceeded":
        until = now + timedelta(hours=12)
    elif name == "rate_limit_exceeded":
        until = now + timedelta(seconds=3)
    else:  # wrong key or unverified domain
        until = now + timedelta(minutes=15)
    if name != "rate_limit_exceeded":
        current_app.logger.error("Email is paused until %s UTC: %s", until, why)
    _change(row_id, attempts=attempts - 1, error_message=why, maybe_sent_at=unsure_since, next_attempt_at=until)
    db.session.execute(update(EmailLog).where(EmailLog.status == "pending", EmailLog.next_attempt_at < until).values(
        next_attempt_at=until))
    db.session.commit()


# --- What Resend reports afterwards

# Which states each report may replace. Reports can arrive twice or out of order.
REPORTS = {
    "email.sent": ("sent", ("pending", "accepted")),
    "email.delivered": ("delivered", ("pending", "accepted", "sent")),
    "email.bounced": ("bounced", ("pending", "accepted", "sent", "delivered")),
    "email.failed": ("failed", ("pending", "accepted", "sent")),
    "email.suppressed": ("failed", ("pending", "accepted", "sent")),
}
NOTES = {"email.delivery_delayed": "Delivery is delayed. Resend keeps trying.",
         "email.complained": "The recipient marked this email as spam."}


def record_event(event):
    """Applies one verified webhook event. Events about other emails are ignored."""
    kind, data = event.get("type"), event.get("data")
    if not isinstance(data, dict) or (kind not in REPORTS and kind not in NOTES):
        return False
    row = _find(data)
    if not row:
        return False
    values = {"resend_email_id": data["email_id"], "updated_at": utcnow()}
    query = update(EmailLog).where(EmailLog.id == row.id)
    if kind in NOTES:
        values["error_message"] = NOTES[kind]
        if kind == "email.delivery_delayed":
            query = query.where(EmailLog.status.in_(("pending", "accepted", "sent")))
    else:
        status, replaces = REPORTS[kind]
        detail = data.get({"email.bounced": "bounce"}.get(kind, kind.split(".")[1]))
        detail = detail if isinstance(detail, dict) else {}
        why = detail.get("message") or detail.get("reason")
        values.update(status=status, error_message=_private(why) if why else None,
                      sent_at=func.coalesce(EmailLog.sent_at, utcnow()))
        query = query.where(EmailLog.status.in_(replaces))
    changed = db.session.execute(query.values(**values)).rowcount
    db.session.commit()
    return bool(changed)


def _find(data):
    email_id, tags, to = data.get("email_id"), data.get("tags"), data.get("to")
    if not isinstance(email_id, str) or not email_id:
        return None
    row = EmailLog.query.filter_by(resend_email_id=email_id).first()
    if row:
        return row
    # The report can beat our own note of the ID, or that note may have been lost to a timeout.
    log_id = tags.get("email_log") if isinstance(tags, dict) else None
    if not isinstance(log_id, str) or not re.fullmatch(r"\d{1,9}-\d{14}", log_id) or not isinstance(to, list):
        return None
    row = db.session.get(EmailLog, int(log_id.split("-")[0]))
    same = (row and row.resend_email_id is None and _tag(row) == log_id
            and row.recipient in [str(a).lower() for a in to])
    return row if same else None


def retry_failed(row_id):
    """An admin asks for another try. A new key, or Resend would only repeat its first answer."""
    now = utcnow()
    changed = db.session.execute(update(EmailLog).where(EmailLog.id == row_id, EmailLog.status == "failed").values(
        status="pending", attempts=0, next_attempt_at=now, queued_at=now, maybe_sent_at=None, resend_email_id=None,
        sent_at=None, error_message=None, updated_at=now)).rowcount
    db.session.commit()
    return bool(changed)
