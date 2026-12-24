"""The confirmation a teacher gets once their payment is confirmed. Sent from accounts@."""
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
    "SIGN_IN_PASSWORD": ("kq7m2xw4tzb3na", "The one you already use"),
    "NEXT_STEP": ("Your account is ready. Sign in with the temporary password below. You can change it at any time under Account.",
                  "Your plan is active."),
    "DASHBOARD_URL": ("https://www.quizflow.buzz/admin", "https://www.quizflow.buzz/admin"),
}


def build(payment_id, recipient):
    from ..billing import WALLETS, first_password
    p = db.session.get(PaymentRequest, payment_id)
    if not p or p.status != "approved" or p.email.lower() != recipient:
        return None
    teacher = Teacher.query.filter_by(email=p.email).first()
    if not teacher:
        return None
    # Only to the person whose payment opened the account, and only while that password still works.
    if p.created_account and teacher.has_first_password:
        password = first_password(p)
        step = "Your account is ready. Sign in with the temporary password below. You can change it at any time under Account."
    else:
        password, step = "The one you already use", "Your plan is active. Sign in with the password you already have."
    return {
        "TEACHER_NAME": text.clean_name(teacher.name, "Teacher"),
        "PAYMENT_AMOUNT": f"{p.amount:,} BDT", "PAYMENT_STATUS": "Confirmed", "TRANSACTION_ID": p.trx_id,
        "PAYMENT_METHOD": WALLETS.get(p.method, "Mobile wallet"), "PAYMENT_DATE": text.when(p.reviewed_at),
        "SUBSCRIPTION_NAME": f"{p.plan} plan", "QUIZ_LIMIT": str(teacher.quiz_limit),
        "SUBSCRIPTION_EXPIRY": text.day(teacher.expires_at), "ACCOUNT_EMAIL": text.clean(teacher.email, "your address"),
        "SIGN_IN_PASSWORD": password, "NEXT_STEP": step, "DASHBOARD_URL": site_url("/admin"),
    }
