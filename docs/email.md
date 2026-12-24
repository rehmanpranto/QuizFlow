# Email

QuizFlow sends four kinds of email through [Resend](https://resend.com).

| Email | Sent when | Goes to | From | Template ID variable |
| --- | --- | --- | --- | --- |
| Student result | a quiz result is saved | the student | `results@mail.quizflow.buzz` | `RESEND_RESULTS_TEMPLATE_ID` |
| Teacher report | a quiz result is saved | the teacher who owns the quiz | `reports@mail.quizflow.buzz` | `RESEND_REPORTS_TEMPLATE_ID` |
| Payment confirmation | the admin, or the wallet's own SMS, confirms the payment | the teacher | `accounts@mail.quizflow.buzz` | `RESEND_ACCOUNTS_TEMPLATE_ID` |
| Free trial password | someone asks for a free trial | that address | `accounts@mail.quizflow.buzz` | `RESEND_TRIALS_TEMPLATE_ID`, or nothing: the template's alias `quizflow-free-trial` is used |

A quiz has one owner, so a report has one recipient. Quizzes made by the admin have no owner; their reports go to `ADMIN_EMAIL_RECIPIENT`, or nowhere if it is empty.

## How it works

```
quiz submitted ─┐ same transaction   ┌─ email_logs ─┐   after the page has its answer
payment approved┴────────────────────┤ (the queue)  ├──────────────► Resend ──► inbox
                                     └──────▲───────┘                  │
                                            └── signed webhook ◄───────┘ sent, delivered, bounced, failed
```

1. The email is saved in the same transaction as the result or payment. It holds only the address and the record's number, never marks or payment details.
2. The page calls `POST /api/emails/run` once it has shown its own result, so nobody waits for an email. Payment confirmations are sent straight after approval.
3. Emails that fail are tried again after 1, 5, 30, 120 and 360 minutes. Students' pages, staff sign-ins and a daily job at about 00:10 UTC all move the queue along. With no visitors at all, a retry can therefore wait for the daily job.
4. When Resend's daily limit is reached, the queue waits until midnight UTC.

Nothing is sent twice: the table allows one row per event, a row is claimed before it is sent, and Resend gets the same idempotency key on every try.

**Statuses:** Waiting → Accepted by Resend → Sent → Delivered, or Bounced, or Failed. Only *Delivered* means the recipient's provider took it. The admin sees them under **Emails** in the studio and can send a failed one again.

**The first password:** when a payment opens a new account, the confirmation includes a temporary password. It works until the teacher changes it under **Account**, which is optional. Because the email shows a password, people with access to the Resend account can read it too. A password reset by the admin must still be changed at the next sign-in.

**Free trials:** the password is never shown on the site, only emailed, so an account belongs to whoever owns the inbox. Each inbox gets one trial, and there are at most 40 a day, because Resend's free plan sends 100 emails a day.

## Set it up

1. In Resend, open **Domains** and check that `mail.quizflow.buzz` is *Verified*. An inbox on its own does not allow sending.
2. Deploy first: the emails load their logo from `https://www.quizflow.buzz/static/email/quizflow-logo.png`.
3. Create an API key with **Full access**, put it in your local `.env` as `RESEND_API_KEY`, then run:

   ```bash
   python -m quizflow.emails publish          # creates and publishes the templates that are missing, prints their IDs
   python -m quizflow.emails test you@example.com
   ```
4. Create a second key with **Sending access**, limited to `mail.quizflow.buzz`, for the live site.
5. In Resend, open **Webhooks** and add `https://www.quizflow.buzz/api/webhooks/resend` with the events `email.sent`, `email.delivered`, `email.delivery_delayed`, `email.bounced`, `email.failed`, `email.suppressed` and `email.complained`. Copy its signing secret.
6. In Vercel, set the variables below and redeploy.

| Variable | Value |
| --- | --- |
| `RESEND_API_KEY` | the sending key |
| `RESEND_RESULTS_TEMPLATE_ID`, `RESEND_REPORTS_TEMPLATE_ID`, `RESEND_ACCOUNTS_TEMPLATE_ID` | printed by `publish`. Leave one empty to switch that email off |
| `RESEND_WEBHOOK_SECRET` | from step 5, starts with `whsec_` |
| `FREE_TRIAL` | optional. `false` closes free trials; otherwise they are open whenever `RESEND_API_KEY` is set |
| `CRON_SECRET` | any long random text; lets Vercel run the daily job |
| `SITE_URL` | optional, default `https://www.quizflow.buzz` |

`python -m quizflow.emails check` (full access key) says whether the domain and templates are ready.

## Change an email

Open **Templates** in Resend, edit, then press **Publish**. Live emails use the new version at once; no deploy is needed. The subject, sender's reply address, text, colours and layout can all be changed there. The sender is set in `quizflow/emails/config.py`.

- Keep variables exactly as they are, like `{{{STUDENT_NAME}}}`. You may move, repeat or remove them.
- A new variable must also be added to `VARIABLES` and `build()` in `results.py`, `reports.py` or `accounts.py`. A template that uses a variable the code does not send, with no fallback, is refused by Resend.
- `quizflow/emails/source/` is only the starting design. `publish --replace accounts` (or `results`, `reports`) overwrites what was changed in Resend.

## Limits

Each submission is two emails. Resend's free plan allows 100 emails a day and 3,000 a month, including received ones, so about 50 submissions a day.
