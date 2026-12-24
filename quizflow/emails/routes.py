"""Runs the queue, receives delivery reports from Resend, and lists emails for the admin."""
import hmac
import os

from flask import Blueprint, current_app, request

from ..core import ApiError, admin_required, iso, ok
from ..models import EmailLog, db
from ..student import forget_old_photos
from . import service

bp = Blueprint("emails", __name__, url_prefix="/api")

WEBHOOK_PATH = "/api/webhooks/resend"


@bp.post("/emails/run")
def run():
    """Pages call this once their own work is done, so nobody waits for an email.

    Open to anyone: it takes no input and can only send what is already due.
    """
    return ok(more=service.run())


@bp.get("/emails/cron")
def cron():
    """The daily clean-up and safety net, called by Vercel with CRON_SECRET."""
    secret, given = os.getenv("CRON_SECRET", ""), request.headers.get("Authorization", "")
    if not secret or not hmac.compare_digest(given.encode(), f"Bearer {secret}".encode()):
        raise ApiError("Not allowed.", 401)
    forget_old_photos()
    db.session.commit()
    more = True
    for _ in range(5):
        more = service.run()
        if not more:
            break
    return ok(more=more)


@bp.post("/webhooks/resend")
def webhook():
    from resend import Webhooks
    try:
        event = Webhooks.verify({
            "payload": request.get_data(as_text=True), "webhook_secret": os.getenv("RESEND_WEBHOOK_SECRET", "").strip(),
            "headers": {name: request.headers.get(f"svix-{name}", "") for name in ("id", "timestamp", "signature")}})
    except ValueError as error:
        current_app.logger.warning("Refused a webhook: %s", error)
        raise ApiError("This webhook is not signed by Resend.", 401)
    known = service.record_event(event) if isinstance(event, dict) else False
    return ok(recorded=known)


@bp.get("/studio/emails")
@admin_required
def list_emails():
    rows = EmailLog.query.order_by(EmailLog.id.desc()).limit(200)
    return ok(emails=[{"id": e.id, "type": e.email_type, "recipient": e.recipient, "status": e.status,
                       "error": e.error_message, "createdAt": iso(e.created_at)} for e in rows])


@bp.post("/studio/emails/<int:email_id>/retry")
@admin_required
def retry(email_id):
    if not service.retry_failed(email_id):
        raise ApiError("Only a failed email can be sent again.", 409)
    service.run()
    db.session.expire_all()
    return ok(status=db.session.get(EmailLog, email_id).status)
