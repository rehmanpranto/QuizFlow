"""Teacher plans, paid by bKash, Nagad or Upay. An admin approves them, or an SMS from the admin's phone does."""
import base64
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

from flask import Blueprint, current_app, request
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import generate_password_hash

from . import mailer, promos, wallet_sms
from .core import (ApiError, admin_required, body, check_rate, client_key, email_field, iso, ok, record_rate,
                   text_field)
from .emails import config as email_config, service as emails
from .models import PaymentRequest, Setting, Teacher, Trial, WalletReceipt, db, utcnow
from .studio import HASH

bp = Blueprint("billing", __name__, url_prefix="/api")

PLAN_DAYS = 30
# Lakeview Stay takes money on the same wallets and leaves payments of exactly these prices to its host
# (QUIZFLOW_PRICES in its src/lib/policy.ts), so one SMS never pays on both sites. Change both together.
PLANS = {
    "Basic": {"price": 500, "quizzes": 10},
    "Standard": {"price": 1000, "quizzes": 15},
    "Premium": {"price": 1500, "quizzes": 20},
}
TRIAL = {"name": "Free trial", "quizzes": 1, "students": 30, "days": 30}
TRIALS_PER_DAY = 40  # each one costs an email, and Resend's free plan sends 100 a day
WALLETS = {"BKASH": "bKash", "NAGAD": "Nagad", "UPAY": "Upay"}
METHODS = {**WALLETS, "PROMO": "Promo code"}
DEFAULT_NUMBER = "01759954385"
NOT_FOUND = "We could not find this transaction in our account."
BY_SMS = "Matched to the SMS automatically"


def wallets():
    """Wallets people can pay to. Setting a number to nothing hides that wallet."""
    numbers = ((key, name, os.getenv(f"{key}_NUMBER", DEFAULT_NUMBER).strip()) for key, name in WALLETS.items())
    return [{"id": key, "name": name, "number": number} for key, name, number in numbers if number]


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _derive(text):
    """A password that can be worked out again, so that it never has to be stored."""
    digest = hmac.new(current_app.secret_key.encode(), text.encode(), hashlib.sha256).digest()
    return base64.b32encode(digest).decode()[:14].lower()


def first_password(payment):
    return _derive(f"first-password:{payment.id}:{payment.token_hash}")


def trial_password(trial):
    return _derive(f"trial-password:{trial.id}:{trial.salt}")


def _inbox(email):
    name, domain = email.lower().rsplit("@", 1)
    name = name.split("+")[0] or name
    if domain in ("gmail.com", "googlemail.com"):
        name, domain = name.replace(".", ""), "gmail.com"
    return f"{name}@{domain}"


@bp.post("/trial")
def start_trial():
    """Opens a free account. The password goes only to the inbox, which proves that the address is theirs.

    The answer is always the same, so it does not reveal who already has an account.
    """
    if not email_config.enabled("trials"):
        raise ApiError("Free trials are closed at the moment.", 403)
    data = body()
    email, name = email_field(data), text_field(data, "name", "Your name", 100)
    key = client_key("trial")
    check_rate(key, 8, 60)
    record_rate(key)
    now = utcnow()
    if Trial.query.filter(Trial.created_at > now - timedelta(days=1)).count() >= TRIALS_PER_DAY:
        raise ApiError("Today's free trials have all been taken. Try again tomorrow.", 429)
    trial = Trial(email=email, inbox=_inbox(email), salt=secrets.token_hex(16))
    known = Teacher.query.filter_by(email=email).first() or Trial.query.filter_by(inbox=trial.inbox).first()
    if known:
        generate_password_hash("nobody", method=HASH)  # takes as long as a new account
        return ok()
    try:
        db.session.add(trial)
        db.session.flush()
        db.session.add(Teacher(
            email=email, name=name, password_hash=generate_password_hash(trial_password(trial), method=HASH),
            plan=TRIAL["name"], quiz_limit=TRIAL["quizzes"], student_limit=TRIAL["students"],
            expires_at=now + timedelta(days=TRIAL["days"])))
        db.session.flush()
        emails.enqueue("trials", trial.id, email)
        db.session.commit()
    except IntegrityError:  # sent twice at the same moment
        db.session.rollback()
    return ok()


@bp.post("/payments/promo")
def check_promo():
    """What a promo code is worth, before anyone pays."""
    key = client_key("promo")
    check_rate(key, 15, 60)
    try:
        promo = promos.find(text_field(body(), "code", "The promo code", 30))
        if promos.problem(promo):
            raise ApiError(promos.problem(promo), 409)
    except ApiError:
        record_rate(key)  # only wrong codes count, so that nobody can guess their way to a free plan
        raise
    return ok(code=promo.code, percent=promo.percent, plan=promo.plan,
              prices={name: promos.price(promo, plan["price"]) for name, plan in PLANS.items()
                      if promo.plan in (None, name)})


def _activate_free(promo, email, name, plan):
    """A code that takes off everything opens the plan at once. Nothing is left for the admin to check."""
    teacher = Teacher.query.filter_by(email=email).first()
    if teacher and not teacher.is_active:
        raise ApiError("This promo code cannot be used with this email address.", 409)
    refused = promos.claim(promo, _inbox(email))
    if refused:
        db.session.rollback()
        raise ApiError(refused, 409)
    token = secrets.token_urlsafe(24)
    payment = PaymentRequest(trx_id=f"PROMO-{secrets.token_hex(6).upper()}", email=email, name=name, plan=plan, amount=0,
                             method="PROMO", token_hash=_hash(token), promo_id=promo.id, promo_code=promo.code)
    db.session.add(payment)
    try:
        db.session.commit()
    except IntegrityError:  # sent twice at the same moment
        db.session.rollback()
        raise ApiError(promos.REPEATED, 409)
    code = payment.promo_code
    _activate(payment.id)
    mailer.notify_admin(f"QuizFlow promo code used: {code}", f"{email} opened the {plan} plan for free with {code}.")
    return ok(token=token)


@bp.post("/payments")
def submit_payment():
    key = client_key("payment")
    check_rate(key, 10, 60)
    record_rate(key)
    data = body()
    plan = PLANS.get(str(data.get("plan")))
    if not plan:
        raise ApiError("Choose a plan.")
    email = email_field(data)
    name = text_field(data, "name", "Your name", 100, required=False) or None
    code = text_field(data, "promo", "The promo code", 30, required=False)
    promo, price = promos.find(code) if code else None, plan["price"]
    if promo:
        if promo.plan not in (None, data["plan"]):
            raise ApiError(f"This promo code is only for the {promo.plan} plan.", 409)
        price = promos.price(promo, price)
        if not price:
            return _activate_free(promo, email, name, data["plan"])
    method = str(data.get("method") or "")
    if method not in {w["id"] for w in wallets()}:
        raise ApiError("Choose how you paid.")
    sender = re.sub(r"[\s-]", "", text_field(data, "sender", "The number you sent from", 20))
    match = re.fullmatch(r"(?:\+?88)?(01[3-9]\d{8})", sender, re.ASCII)
    if not match:
        raise ApiError("Enter the number you sent from, like 01712345678.")
    trx_id = re.sub(r"\s", "", text_field(data, "trxId", "The transaction ID", 40)).upper()
    if not re.fullmatch(r"[A-Z0-9]{6,20}", trx_id):
        raise ApiError("Enter the transaction ID from your confirmation SMS. It has only letters and numbers.")

    token = secrets.token_urlsafe(24)
    # The money has already been sent, so a code that ran out a moment ago is left for the admin to judge.
    note = promos.claim(promo, _inbox(email)) if promo else None
    values = {"email": email, "name": name, "plan": data["plan"], "amount": price, "method": method,
              "promo_id": promo.id if promo else None, "promo_code": promo.code if promo else None, "promo_note": note,
              "sender": match.group(1), "token_hash": _hash(token), "status": "pending", "reason": None,
              "reviewed_at": None, "created_at": utcnow()}
    # A transaction that was turned down can be sent again, for example after a mix-up.
    resent = db.session.execute(update(PaymentRequest).where(
        PaymentRequest.trx_id == trx_id, PaymentRequest.status == "rejected").values(**values)).rowcount
    if not resent:
        db.session.add(PaymentRequest(trx_id=trx_id, **values))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("This transaction ID has already been used. Check it and try again.", 409)

    if _approve_by_sms(trx_id):  # the SMS usually arrives before the form is filled in
        return ok(token=token)
    link = f"{request.url_root}pay/status#{token}"
    mailer.notify_admin(f"QuizFlow payment to check: {trx_id}",
                        f"{email} says they sent {price} BDT by {WALLETS[method]} from {match.group(1)} "
                        f"for {data['plan']}.\nTransaction ID: {trx_id}\n\nCheck it: {request.url_root}admin#payments")
    mailer.send(email, "We are checking your QuizFlow payment",
                f"Thank you. We are checking transaction {trx_id} for the {data['plan']} plan.\n\n"
                f"Your login details will appear here as soon as it is confirmed:\n{link}\n\n"
                "Keep this link private: anyone who has it can see your first password.")
    return ok(token=token)


@bp.post("/payments/status")
def payment_status():
    """What the applicant's status page shows. POST keeps the token out of server logs."""
    token = text_field(body(), "token", "The link", 100)
    payment = PaymentRequest.query.filter_by(token_hash=_hash(token)).first()
    if not payment:
        raise ApiError("This payment link is not valid.", 404)
    data = {"status": payment.status, "email": payment.email, "plan": payment.plan, "amount": payment.amount,
            "trxId": payment.trx_id, "reason": payment.reason, "promo": payment.promo_code}
    if payment.status == "approved":
        teacher = Teacher.query.filter_by(email=payment.email).first()
        # Only until the teacher picks a password, and never for an account that already existed.
        if payment.created_account and teacher and teacher.has_first_password:
            # Nobody paid for a free plan, so the password goes to the inbox, which proves that the address is theirs.
            if payment.method == "PROMO" and email_config.enabled("accounts"):
                data["emailed"] = True
            else:
                data["password"] = first_password(payment)
    return ok(**data)


@bp.get("/studio/payments")
@admin_required
def list_payments():
    rows = PaymentRequest.query.order_by(
        PaymentRequest.status != "pending", PaymentRequest.created_at.desc()).limit(300).all()
    pending = [p.trx_id for p in rows if p.status == "pending"]
    seen = {r.trx_id: f"The {WALLETS[r.method]} SMS says {r.amount} BDT from {r.payer}." for r in
            WalletReceipt.query.filter(WalletReceipt.trx_id.in_(pending))} if pending else {}
    return ok(payments=[{"id": p.id, "email": p.email, "trxId": p.trx_id, "plan": p.plan, "amount": p.amount,
                         "method": METHODS.get(p.method, "bKash"), "promo": p.promo_code,
                         "promoNote": p.promo_note, "sender": p.sender, "status": p.status,
                         "reason": p.reason, "sms": seen.get(p.trx_id), "createdAt": iso(p.created_at)} for p in rows])


def _claim(payment_id, status, reason=None):
    """Moves a pending payment on exactly once, even if two admins click together."""
    changed = db.session.execute(update(PaymentRequest).where(
        PaymentRequest.id == payment_id, PaymentRequest.status == "pending"
    ).values(status=status, reason=reason, reviewed_at=utcnow())).rowcount
    if not changed:
        db.session.rollback()
        raise ApiError("This payment has already been reviewed.", 409)
    return db.session.get(PaymentRequest, payment_id)


def _activate(payment_id, reason=None):
    """Approves a payment, then creates or renews the teacher's account and emails them."""
    payment = _claim(payment_id, "approved", reason)
    teacher = Teacher.query.filter_by(email=payment.email).first()
    password = None
    now = utcnow()
    if teacher:  # renewal: keep unused days, start a fresh quiz allowance
        unused = now if teacher.student_limit else max(teacher.expires_at, now)  # free days are not carried over
        teacher.expires_at = unused + timedelta(days=PLAN_DAYS)
        teacher.is_active, teacher.student_limit = True, None
    else:
        password = first_password(payment)
        teacher = Teacher(email=payment.email, password_hash=generate_password_hash(password, method=HASH),
                          name=payment.name, expires_at=now + timedelta(days=PLAN_DAYS))
        db.session.add(teacher)
    payment.created_account = password is not None
    teacher.plan, teacher.quiz_limit, teacher.quizzes_used = payment.plan, PLANS[payment.plan]["quizzes"], 0
    emails.enqueue("accounts", payment.id, teacher.email)
    db.session.commit()
    if email_config.enabled("accounts"):
        emailed = emails.send_now("accounts", payment_id)
        return {"email": teacher.email, "password": password, "emailed": emailed}
    until = teacher.expires_at.strftime("%d %B %Y")
    text = f"{'Your payment is confirmed.' if payment.amount else 'Your promo code worked.'} Your {payment.plan} plan runs until {until}.\n\n"
    text += f"Sign in: {request.url_root}admin\nEmail: {teacher.email}\n"
    text += (f"First password: {password}\n\nYou can change it under Account."
             if password else "Use the password you already have.")
    emailed = mailer.send(teacher.email, "Your QuizFlow account is ready", text)
    return {"email": teacher.email, "password": password, "emailed": emailed}


@bp.post("/studio/payments/<int:payment_id>/approve")
@admin_required
def approve(payment_id):
    return ok(**_activate(payment_id))


# --- Automatic approval: the admin's phone passes on the wallet's SMS

def _approve_by_sms(trx_id):
    """Approves a waiting payment if the wallet's own SMS agrees with every detail.

    Runs after the SMS is stored and after the form is stored, so either can come first.
    """
    receipt = WalletReceipt.query.filter_by(trx_id=trx_id).first()
    payment = PaymentRequest.query.filter_by(trx_id=trx_id, status="pending").first()
    if (not receipt or not payment or receipt.method != payment.method or receipt.amount != payment.amount
            or not wallet_sms.same_number(receipt.payer, payment.sender)
            or payment.promo_id):  # Lakeview Stay only knows the full prices, so a person checks the others
        return False  # stays in the list for the admin
    payment_id, email, plan, amount = payment.id, payment.email, payment.plan, receipt.amount
    try:
        _activate(payment_id, BY_SMS)
    except ApiError:  # someone else reviewed it a moment ago
        return False
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Could not approve payment %s automatically", payment_id)
        return False
    mailer.notify_admin(f"QuizFlow payment approved: {trx_id}",
                        f"{amount} BDT arrived from {email} for {plan}. Their account is ready.")
    return True


def _set(key, value):
    row = db.session.get(Setting, key)
    if row:
        row.value = value
    else:
        db.session.add(Setting(key=key, value=value))


@bp.post("/sms")
def receive_sms():
    """Called by the SMS forwarding app. The key travels in the body, which is never logged."""
    data = body()
    key, given = db.session.get(Setting, "sms_key"), data.get("key")
    if not key or not isinstance(given, str) or not hmac.compare_digest(given.encode(), key.value.encode()):
        raise ApiError("This key is not valid. Copy the settings from the Payments page again.", 403)
    sender, text = (data.get(name) if isinstance(data.get(name), str) else "" for name in ("from", "text"))
    receipt = wallet_sms.parse(sender, text)
    _set("sms_seen", f"{iso(utcnow())} {'payment' if receipt else 'other'}")
    db.session.commit()
    # Other messages still get a 200, or the phone would keep sending them. Their text is not kept.
    if not receipt:
        return ok(payment=False)
    db.session.add(WalletReceipt(**receipt))
    try:
        db.session.commit()
    except IntegrityError:  # the phone sent it twice
        db.session.rollback()
    return ok(payment=True, approved=_approve_by_sms(receipt["trx_id"]))


@bp.get("/studio/phone")
@admin_required
def phone():
    key, seen = db.session.get(Setting, "sms_key"), db.session.get(Setting, "sms_seen")
    at, _, kind = seen.value.partition(" ") if seen else (None, "", "")
    return ok(url=f"{request.url_root}api/sms", key=key.value if key else None, seenAt=at, seenPayment=kind == "payment")


def _forget_phone():
    """Also drops what the old key sent, so a leaked key cannot approve anything later."""
    Setting.query.filter(Setting.key.in_(["sms_key", "sms_seen"])).delete()
    WalletReceipt.query.delete()


@bp.post("/studio/phone")
@admin_required
def connect_phone():
    """Makes a new key, which also cuts off a phone that used the old one."""
    _forget_phone()
    _set("sms_key", secrets.token_urlsafe(24))
    db.session.commit()
    return phone()


@bp.delete("/studio/phone")
@admin_required
def disconnect_phone():
    _forget_phone()
    db.session.commit()
    return phone()


@bp.post("/studio/payments/<int:payment_id>/reject")
@admin_required
def reject(payment_id):
    reason = text_field(body(), "reason", "The reason", 500, required=False) or NOT_FOUND
    payment = _claim(payment_id, "rejected", reason)
    promos.release(payment, _inbox(payment.email))
    db.session.commit()
    emailed = mailer.send(payment.email, "We could not confirm your QuizFlow payment",
                          f"Transaction {payment.trx_id} was not confirmed.\n{reason}\n\n"
                          f"Check the details and send them again: {request.url_root}pay?plan={payment.plan}")
    return ok(emailed=emailed)


@bp.get("/studio/teachers")
@admin_required
def list_teachers():
    return ok(teachers=[{"id": t.id, "email": t.email, "name": t.name or "", "plan": t.plan, "used": t.quizzes_used,
                         "limit": t.quiz_limit, "expiresAt": iso(t.expires_at), "active": t.is_active}
                        for t in Teacher.query.order_by(Teacher.id.desc())])


def _teacher(teacher_id):
    teacher = db.session.get(Teacher, teacher_id)
    if not teacher:
        raise ApiError("Teacher not found.", 404)
    return teacher


@bp.post("/studio/teachers/<int:teacher_id>/active")
@admin_required
def set_active(teacher_id):
    teacher = _teacher(teacher_id)
    teacher.is_active = body().get("active") is True
    db.session.commit()
    return ok(active=teacher.is_active)


@bp.post("/studio/teachers/<int:teacher_id>/reset-password")
@admin_required
def reset_password(teacher_id):
    teacher = _teacher(teacher_id)
    password = secrets.token_urlsafe(12)
    teacher.password_hash = generate_password_hash(password, method=HASH)
    teacher.must_change_password = True
    teacher.session_version += 1
    db.session.commit()
    return ok(email=teacher.email, password=password)
