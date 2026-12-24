"""The confirmation a teacher gets once their payment is confirmed. Sent from accounts@."""
from ..core import sign_link
from ..models import PaymentRequest, Teacher, db
from . import text
from .config import site_url

VARIABLES = {
    "TEACHER_NAME": ("Farhana Akter", "Teacher"),
    "PAYMENT_AMOUNT": ("1,000 BDT", None),
    "PAYMENT_STATUS": ("Confirmed", "Confirmed"),
    "TRANSACTION_ID": ("9AB3CD45EF", None),
    "PAYMENT_METHOD": ("bKash", "Mobile wallet"),
    "PAYMENT_DATE": ("24 December 2026, 1:46 PM (Bangladesh time)", "Not recorded"),
    "SUBSCRIPTION_NAME": ("Standard plan", None),
    "QUIZ_LIMIT": ("15", None),
    "SUBSCRIPTION_EXPIRY": ("23 January 2027", None),
    "ACCOUNT_EMAIL": ("farhana@example.com", "the address you paid with"),
    "NEXT_STEP": ("Your plan is active. Sign in with the password you already have.", "Your plan is active."),
    "DASHBOARD_URL": ("https://www.quizflow.buzz/admin", "https://www.quizflow.buzz/admin"),
}


def build(payment_id, recipient):
    from ..billing import WALLETS
    p = db.session.get(PaymentRequest, payment_id)
    if not p or p.status != "approved" or p.email.lower() != recipient:
        return None
    teacher = Teacher.query.filter_by(email=p.email).first()
    if not teacher:
        return None
    if p.created_account:
        # The first password is shown on the payment page, so it never travels by email.
        step = "Your account is ready. Open it to see your first password, then sign in and choose your own."
        link = site_url("/pay/status#" + sign_link("payment", p.id))
    else:
        step, link = "Your plan is active. Sign in with the password you already have.", site_url("/admin")
    return {
        "TEACHER_NAME": text.clean_name(teacher.name, "Teacher"),
        "PAYMENT_AMOUNT": f"{p.amount:,} BDT", "PAYMENT_STATUS": "Confirmed", "TRANSACTION_ID": p.trx_id,
        "PAYMENT_METHOD": WALLETS.get(p.method, "Mobile wallet"), "PAYMENT_DATE": text.when(p.reviewed_at),
        "SUBSCRIPTION_NAME": f"{p.plan} plan", "QUIZ_LIMIT": str(teacher.quiz_limit),
        "SUBSCRIPTION_EXPIRY": text.day(teacher.expires_at), "ACCOUNT_EMAIL": text.clean(teacher.email, "your address"),
        "NEXT_STEP": step, "DASHBOARD_URL": link,
    }
