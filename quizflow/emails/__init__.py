"""Email through Resend.

config.py    senders, template IDs and switches
service.py   the queue: saving, sending, retrying, never sending twice
results.py   what a student's result email says      (results@)
reports.py   what a teacher's report says            (reports@)
accounts.py  what a payment confirmation says        (accounts@)
routes.py    queue runner, Resend webhook, admin's list of emails
source/      starting design of the templates; the live copies are edited in Resend
"""
