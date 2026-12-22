"""Reads the "money received" SMS from bKash, Nagad and Upay.

Anything that does not fit exactly is ignored, so an unusual message is left
for the admin to check by hand and never approves a payment.
"""
import re

# The sender names the wallets use. An ordinary phone cannot send from these.
SENDERS = {"bkash": "BKASH", "nagad": "NAGAD", "upay": "UPAY"}

_AMOUNT = r"Tk\.? ?(?P<amount>\d[\d,]*(?:\.\d+)?)"
_PAYER = r"(?:\+?88)?(?P<payer>01[\d*xX]{9})(?![\d*xX])"
# Both start at the first word: the payer writes the "Ref" part, so nothing after it can be trusted.
_RECEIVED = (
    re.compile(rf"You have received (?:payment )?{_AMOUNT} from {_PAYER}", re.I | re.A),
    re.compile(rf"Money Received\.? Amount: ?{_AMOUNT}\.? Sender: ?{_PAYER}", re.I | re.A),
)
_TRX_ID = re.compile(r"\b(?:TrxID|TxnID)\b:? ?([A-Z0-9]{6,20})\b", re.I | re.A)


def parse(sender, text):
    """Returns method, amount (whole taka, rounded down), payer and trx_id, or None."""
    method = SENDERS.get(sender.strip().lower())
    text = " ".join(text.split())
    match = next((m for m in (p.match(text) for p in _RECEIVED) if m), None)
    ids = {i.upper() for i in _TRX_ID.findall(text)}
    if not method or not match or len(ids) != 1:  # a second ID may have been typed in as the reference
        return None
    return {"method": method, "amount": int(float(match["amount"].replace(",", ""))),
            "payer": match["payer"], "trx_id": ids.pop()}


def same_number(shown, number):
    """Compares phone numbers, allowing for digits the wallet hides, like 01712****78."""
    return len(shown) == len(number or "") and all(a == b or a in "*xX" for a, b in zip(shown, number))
