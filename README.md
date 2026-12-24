# QuizFlow

Timed quizzes for classrooms. A teacher writes a quiz and shares its code; students join with the code, their name and an email address; multiple choice is marked on submission.

Python (Flask) and PostgreSQL, with plain HTML, CSS and JavaScript. No build step.

## What it does

- **Students** join with a code. Answers save as they work, the clock runs on the server, and each email address gets one attempt per quiz. Results can be printed or saved as a PDF.
- **Teachers** write multiple-choice and written questions, open and close quizzes, mark written answers and download results as a CSV. They can paste questions from Word in English or Bangla, make questions from a PDF (typed or scanned), copy a quiz, take marks off for wrong answers, and shuffle the order for each student. They can ask for a selfie before a quiz starts, and see it next to the result, along with how often the student left the page. Each quiz has a merit list and a report on every question. They see only their own quizzes, and their plan limits how many they can create.
- **Anyone** can try one quiz free, with up to 30 students, for 30 days. `TRIAL` in `quizflow/billing.py` sets the limits.
- **Questions from a PDF** need `ANTHROPIC_API_KEY`; without it the button is hidden. The browser turns up to 10 pages into pictures, Claude reads them, and the teacher checks the result in the editor. Anthropic bills the site owner for each PDF, so every plan has a limit, and so does the whole site for one day. Both are at the top of `quizflow/pdf.py`.
- **Promo codes** are made by the admin, one at a time or up to 100 at once. A 100% code starts a plan without a payment; with a smaller discount the admin checks the payment by hand, even when automatic checking is on.
- **The admin** sees every quiz and result, checks bKash, Nagad and Upay payments, and manages teacher accounts. Approving a payment creates or renews the teacher's account and shows them their login details straight away.

## Run it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env      # then fill in the values
python app.py             # http://localhost:5001, admin at /admin
```

For a quick look without PostgreSQL, set `DATABASE_URL=sqlite:////tmp/quizflow.db`.

## Deploy to Vercel

1. Import the repository.
2. Under **Settings → Environment Variables**, set `DATABASE_URL` and `ADMIN_PASSWORD`. If you do not set `SECRET_KEY`, a random one is created and kept in the database. `.env.example` lists the optional ones, including email.
3. Redeploy, then open `/api/health`. It should say `ok`. `not configured` comes with the names of the variables to fix; `ADMIN_PASSWORD` is also listed if it is too common.

Tables are created on the first API request. An older QuizFlow database is upgraded in place: missing columns are added and nothing is removed.

On any other host, run `gunicorn app:app` and set `TRUST_PROXY=true` if it sits behind a reverse proxy.

Set the function region in `vercel.json` to the one nearest the database (`sin1` for a database in Singapore). Every request makes several queries, so a distant database makes the whole site slow.

## Check payments automatically

An Android phone that receives the wallet's SMS can forward it to `POST /api/sms`. Open **Payments → Automatic checking** in the studio and follow the steps there. A payment is approved only when the wallet, TrxID, sender number and exact amount all agree; everything else waits for the admin. Only the parsed payment is stored, never the text of a message.

The Upay format has not been checked against a real message. If one is not recognised, its payment simply waits for the admin.

## Email

Students get their result, teachers get a report for each submission, and a confirmed payment gets a receipt, all through Resend with templates that are edited in its dashboard. Setup, statuses and limits are in [docs/email.md](docs/email.md). Without the Resend settings, none of these are sent.

## Tests

```bash
pytest
TEST_DATABASE_URL=postgresql://localhost/quizflow_test pytest   # wipes that database
```

## Layout

| Path | Contents |
| --- | --- |
| `app.py` | Entry point |
| `quizflow/student.py` | Joining, taking and submitting a quiz |
| `quizflow/studio.py` | Staff sign-in, quiz editing, results |
| `quizflow/billing.py` | Plans, payments, teacher accounts |
| `quizflow/wallet_sms.py` | Reads "money received" SMS |
| `quizflow/emails/` | Email queue, the three emails, Resend webhook and template setup |
| `quizflow/schema.py` | Table creation and upgrades |
| `templates/`, `static/` | Pages, styles, scripts, fonts |

## Known limits

- Leaving the page is reported by the student's own browser. It shows another tab, another app or a locked phone, but not a second device or a split screen.
- Student email addresses are not verified, so someone who knows the code can sit a quiz under another person's address. Selfies help a teacher notice this, but nothing compares faces: the teacher has to look. A result opens only in the browser that took the quiz, or through the private link emailed to that address, which works for 90 days.
- Selfies are stored in the database (about 30 KB each), only for quizzes that ask for them. They stop being shown after 30 days and are deleted by the daily `/api/emails/cron` job, which needs `CRON_SECRET`, or when the next selfie is taken.
- There is no bKash, Nagad or Upay API integration. Payments are checked by hand, or from the SMS on the admin's phone (below).

## License

MIT. See `LICENSE`. The Montserrat, Poppins and Anek Bangla fonts are under the SIL Open Font License.
