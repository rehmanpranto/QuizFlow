"""Promo codes. The admin makes them; one that takes off 100% opens a plan without a payment."""
import re
import secrets
from datetime import date, datetime, timedelta

from flask import Blueprint
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError

from .core import CODE_ALPHABET, ApiError, admin_required, body, int_field, iso, ok, text_field
from .models import PromoCode, PromoUse, db, utcnow

bp = Blueprint("promos", __name__, url_prefix="/api/studio/promos")

BANGLADESH = timedelta(hours=6)
MOST_AT_ONCE = 100
ENDED, USED_UP, REPEATED = ("This promo code has ended.", "This promo code has been used up.",
                            "This promo code has already been used with this email address.")


def _clean(code):
    return re.sub(r"\s", "", code).upper()


def find(code):
    promo = PromoCode.query.filter_by(code=_clean(code)).first()
    if not promo:
        raise ApiError("This promo code is not valid. Check the spelling.", 404)
    return promo


def problem(promo):
    if not promo.is_active or (promo.ends_at and promo.ends_at <= utcnow()):
        return ENDED
    if promo.max_uses is not None and promo.used >= promo.max_uses:
        return USED_UP
    return None


def price(promo, full):
    return (full * (100 - promo.percent) + 50) // 100


def claim(promo, inbox):
    """Counts one use, or says why it cannot. The caller commits.

    The update locks the code's row, so two people cannot both take the last use.
    """
    taken = db.session.execute(update(PromoCode).where(
        PromoCode.id == promo.id, PromoCode.is_active, or_(PromoCode.ends_at.is_(None), PromoCode.ends_at > utcnow()),
        or_(PromoCode.max_uses.is_(None), PromoCode.used < PromoCode.max_uses),
    ).values(used=PromoCode.used + 1).execution_options(synchronize_session=False)).rowcount
    if not taken:
        db.session.refresh(promo)
        return problem(promo) or USED_UP
    if PromoUse.query.filter_by(promo_id=promo.id, inbox=inbox).first():
        _give_back(promo.id)
        return REPEATED
    db.session.add(PromoUse(promo_id=promo.id, inbox=inbox))
    return None


def _give_back(promo_id):
    db.session.execute(update(PromoCode).where(PromoCode.id == promo_id, PromoCode.used > 0)
                       .values(used=PromoCode.used - 1).execution_options(synchronize_session=False))


def release(payment, inbox):
    """A payment that never arrived does not use up its code."""
    if payment.promo_id and not payment.promo_note:
        if PromoUse.query.filter_by(promo_id=payment.promo_id, inbox=inbox).delete():
            _give_back(payment.promo_id)


# --- Admin

def _row(p):
    return {"id": p.id, "code": p.code, "percent": p.percent, "plan": p.plan, "used": p.used, "maxUses": p.max_uses,
            "lastDay": (p.ends_at + BANGLADESH - timedelta(seconds=1)).date().isoformat() if p.ends_at else None,
            "active": p.is_active, "problem": problem(p), "createdAt": iso(p.created_at)}


@bp.get("")
@admin_required
def list_promos():
    return ok(promos=[_row(p) for p in PromoCode.query.order_by(PromoCode.id.desc()).limit(1000)])


def _terms(data):
    """The discount and its limits, which one code or a whole set can share."""
    from .billing import PLANS
    percent = int_field(data, "percent", "The discount", 1, 100, None)
    max_uses = None if data.get("maxUses") is None else int_field(data, "maxUses", "The number of people", 1, 100000, None)
    plan = data.get("plan") or None
    if plan is not None and (not isinstance(plan, str) or plan not in PLANS):
        raise ApiError("Choose a plan from the list.")
    ends_at = None
    if data.get("lastDay"):
        try:
            last = date.fromisoformat(data["lastDay"])
            ends_at = datetime(last.year, last.month, last.day) + timedelta(days=1) - BANGLADESH
        except (TypeError, ValueError, OverflowError):
            raise ApiError("Enter the last day as a date.")
        if ends_at <= utcnow():
            raise ApiError("The last day has already passed.")
    return {"percent": percent, "max_uses": max_uses, "plan": plan, "ends_at": ends_at}


def _random_code(prefix):
    """Eight random characters: far too many possibilities to guess at 15 tries an hour."""
    return f"{prefix}-{''.join(secrets.choice(CODE_ALPHABET) for _ in range(8))}"


@bp.post("/generate")
@admin_required
def generate():
    """Makes a set of different codes that share the same terms."""
    data = body()
    terms = _terms(data)
    count = int_field(data, "count", "The number of codes", 1, MOST_AT_ONCE, None)
    prefix = _clean(text_field(data, "prefix", "The start of the code", 30, required=False)).strip("-") or "QF"
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,9}", prefix):
        raise ApiError("Start the codes with up to 10 English letters or numbers.")
    for _ in range(3):
        codes = set()
        while len(codes) < count:
            codes.add(_random_code(prefix))
        made = [PromoCode(code=code, **terms) for code in sorted(codes)]
        db.session.add_all(made)
        try:
            db.session.commit()
            return ok(promos=[_row(p) for p in PromoCode.query.filter(PromoCode.code.in_(codes)).order_by(PromoCode.code)])
        except IntegrityError:  # one of them existed already
            db.session.rollback()
    raise ApiError("Could not make the codes. Try again.", 503)


@bp.post("")
@admin_required
def create_promo():
    data = body()
    code = _clean(text_field(data, "code", "The code", 30))
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{3,19}", code):
        raise ApiError("Use 4 to 20 English letters, numbers or hyphens for the code.")
    promo = PromoCode(code=code, **_terms(data))
    db.session.add(promo)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("You already have a promo code with this name.", 409)
    return ok(promo=_row(promo))


@bp.post("/<int:promo_id>/active")
@admin_required
def set_active(promo_id):
    promo = db.session.get(PromoCode, promo_id)
    if not promo:
        raise ApiError("Promo code not found.", 404)
    promo.is_active = body().get("active") is True
    db.session.commit()
    return ok(promo=_row(promo))
