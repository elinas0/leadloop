# leadloop

**Open-source lead-to-call automation.** Import a list of leads, clean it, send the first message, run a short AI voice call, and see every result on one dashboard.

`leadloop` is for small sales teams, agencies and automation builders who want a clear, self-hosted path from a lead list to a call result — with no lock-in to one vendor.

> **Status:** version 1.0.0. Import, cleaning, the lead history, the full pipeline in **demo mode** (fake email, SMS and calls), the real email driver (SMTP), the real SMS driver (Twilio), the real voice driver (Twilio), the hourly message limit and calling hours, the HTTP API with its `/docs` page, the React dashboard and the **openleads connector** (`leadloop import-openleads`) work now. There is no demo video; see [Screenshots](#screenshots) for the demo run. See [Roadmap](#roadmap).

---

## What it does

1. **Import** leads from a CSV file, or from the `leads.csv` file made by [openleads](https://github.com/elinas0/openleads). *(works now)*
2. **Clean** the list: check email and phone format, make all phones one standard format (E.164), and flag bad rows. *(works now)*
3. **Contact**: send the first email or SMS from a template. *(works now; real email over SMTP, real SMS over Twilio, or demo mode)*
4. **Call**: run a short 2–3 question script and save the answers. *(works now; Twilio driver for real calls, fake driver in demo mode)*
5. **Track**: every action is saved as an event, so each lead has a full history. *(works now)*
6. **Show**: one dashboard lists all leads, their status and their full history.

```
 CSV / openleads output
          |
          v
   +--------------+     +-----------+     +-------------+
   | Import and   | --> |  Drivers  | --> |   Events    |
   | Clean        |     | email/SMS |     |   and       |
   | (dedupe,     |     | + voice   |     |   Statuses  |
   |  check)      |     | (or fake) |     |             |
   +--------------+     +-----------+     +------+------+
                                                |
                                                v
                                        +---------------+
                                        |   Dashboard   |
                                        | (React + API) |
                                        +---------------+
```

## Quick start (what works today)

Needs Python 3.10 or newer.

```bash
git clone https://github.com/elinas0/leadloop.git
cd leadloop
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
leadloop --version
leadloop import examples/sample_leads.csv
leadloop clean
leadloop send --channel email --template first_touch
leadloop call --limit 10
leadloop history 1
```

Expected output for the import:

```
Imported examples/sample_leads.csv into leadloop.db
  Rows read: 10
  Added: 10
  Duplicates skipped: 0
```

Run the same import again. No lead is added twice:

```
  Rows read: 10
  Added: 0
  Duplicates skipped: 10
```

Expected output for `leadloop clean`:

```
Cleaned leads in leadloop.db
  Checked: 10
  Clean: 10
  Marked bad_data: 0
  Emails fixed: 0
  Emails removed: 0
  Phones fixed: 8
  Phones removed: 0
  Rows updated: 8
```

(In the sample file, 8 leads have a phone number and 2 have email only.)

Expected output for `leadloop send` (demo mode):

```
Sent with template 'first_touch' over email in leadloop.db (demo mode)
  Sent: 10
  Skipped (no email address): 0
  Failed: 0
```

Expected output for `leadloop call --limit 10` (demo mode):

```
Calls started in leadloop.db (demo mode)
  Calls started: 8
  Answered: 8
  Interested: 6
  Not interested: 2
```

To try the HTTP API and its docs page too, install the extra packages and run the server:

```bash
pip install -e ".[api]"
leadloop serve                 # then open http://127.0.0.1:8000/docs
```

Expected output for `leadloop history 1`:

```
Lead 1 — Ada Okafor (ada.okafor@example.com, +15550101001) [called]
2026-12-22T20:30:00+00:00  imported  Imported from example_list_a
2026-12-22T20:31:00+00:00  cleaned  phone: +1 555 010 1001 -> +15550101001
2026-12-22T20:32:00+00:00  email_sent via email  first_touch: Quick question for Northwind Dental
2026-12-22T20:33:00+00:00  call_started via voice  Ringing +15550101001 (demo mode)
2026-12-22T20:33:00+00:00  call_answered via voice  Call answered
2026-12-22T20:33:00+00:00  call_result via voice  Outcome: interested. Answers: Are you still looking for help with this? -> Yes, we are still looking.; ...
```

The times are in UTC and show when each action happened. `leadloop demo` does the send step and the call step in one command.

Use another database file with `--db mydata.db`, or set the `LEADLOOP_DB` setting. For local phone numbers that have no country code, add `--country NG` (or another two-letter code), or set `LEADLOOP_DEFAULT_COUNTRY`. `leadloop import --help`, `leadloop clean --help` and `leadloop history --help` show all options.

You can also run it without installing: `python -m leadloop import examples/sample_leads.csv`.

## CSV format

One lead per row. The header must contain at least one of these columns:

| Column | Meaning | Also accepted as |
|--------|---------|------------------|
| `name` | Person's name | `full_name`, `fullname`, `contact_name` |
| `email` | Email address | `e_mail`, `email_address` |
| `phone` | Phone number | `phone_number`, `phone_no`, `mobile` |
| `company` | Company name | `organization`, `company_name` |
| `role` | Job title | `job_title`, `title`, `position` |
| `source` | Where the lead came from | — |

Header names are not case-sensitive. Extra columns are ignored. Missing columns are stored as empty text.

**Duplicates:** a row is skipped when its email or its phone number is already saved, from an earlier import or from an earlier row in the same file. Email addresses are compared in lower case.
**No contact:** a row with no email and no phone is skipped and counted in the output. Empty rows are skipped too.

## openleads connector (`leadloop import-openleads`)

[openleads](https://github.com/elinas0/openleads) takes open data, removes chains, government, schools and unions, checks websites, scores the rest and writes `leads.csv`. `leadloop import-openleads FILE` reads that file and turns each row into one lead. This is the easiest way to get a list of real, scored local businesses into leadloop.

```bash
leadloop import-openleads out/leads.csv --country US
leadloop clean --country US
leadloop send --channel sms --limit 5     # demo mode by default
leadloop call --limit 5
```

The openleads file has these columns: `name, category, street, city, state, phone, website, owner_first_name, business_key, domain, has_website, domain_resolves, has_mx, score`. The connector maps them like this:

| leadloop field | comes from |
|----------------|------------|
| `name` | `owner_first_name` (empty when the row has no owner name) |
| `company` | `name` (the business name) |
| `phone` | `phone`, made E.164 when you give `--country` |
| `email` | empty: openleads does not collect email addresses |
| `role` | empty |
| `source` | `openleads` (change it with `--source NAME`) |

The `imported` event of each lead keeps the facts from the openleads row, for example: `Imported from openleads (score 80, roofing, no website in the data, key 943ce766df298627)`.

- **Phone country:** give `--country US` (or another two-letter code, or set `LEADLOOP_DEFAULT_COUNTRY`) so local numbers like `(540) 555-0101` become E.164. Without a country, the phone stays as written and the output counts it under `Phones not converted to E.164 (kept as written)`. `leadloop clean` checks those phones later.
- **Duplicates:** a row is skipped when its phone number is already saved, from an earlier import or from an earlier row in the same file. After the first import, the same file adds 0 leads.
- **No phone:** openleads has no email, so a row with no phone is skipped and counted under `Skipped (no phone)`.
- **Wrong file:** a plain CSV lead list gets an error that says to use `leadloop import <file>` instead.

The whole flow works in demo mode: import the example file (`examples/openleads_leads.csv`), clean, send SMS and call. Because openleads leads have no email, use `--channel sms` for first contact; `--channel email` skips them and counts them under `Skipped (no email address)`.

**From the dashboard and the API:** use the **Import openleads CSV** button on the dashboard, or `POST /leads/import-openleads` (see [HTTP API](#http-api)). The dashboard button uses `LEADLOOP_DEFAULT_COUNTRY` for the phone country; set it in `.env` (for example `LEADLOOP_DEFAULT_COUNTRY=US`). If no country is set, the notice says how many phones were not converted to E.164.

## Cleaning rules (`leadloop clean`)

`leadloop clean` checks every lead with status `new` or `bad_data`. It does not touch other leads, for example leads already contacted.

**Email**
- Spaces are trimmed and letters become lower case.
- The format is checked: one `@`, a valid name part, a domain with at least one dot, and a last part of 2 or more letters (for example `.com`).
- An invalid email is cleared from the lead, and the note says `invalid email`.

**Phone**
- Every good phone number becomes **E.164**: a `+`, the country code, and the number with no spaces, dashes or brackets. Example: `0803 123 4567` with `--country NG` becomes `+2348031234567`.
- Numbers that start with `+` or `00` are read as international.
- Local numbers need `--country` (or `LEADLOOP_DEFAULT_COUNTRY`), for example `NG`, `US`, `GB`, `GH`, `KE`, `ZA`, `IN`, `CA`, `AU`, `DE`, `FR`, `IE`, `PH`, `PK`. A leading `0` is removed. A local number with no country setting is not valid.
- A number is valid when it has 8 to 15 digits after the `+`, and the first digit is not `0`.
- An invalid phone is cleared from the lead, and the note says `invalid phone`.

**One contact, one lead**
- If a cleaned email or phone is already used by another lead, it is cleared from the later lead, and the note says `email already used by another lead` or `phone already used by another lead`. The lead with the lower row number keeps it.

**Bad rows**
- A lead with no usable email and no usable phone gets status `bad_data`. The `clean_note` column says why (for example `invalid email; invalid phone`).
- If a later clean finds good contact details, the lead goes back to `new`.

**Changes are counted.** The command prints how many emails and phones were fixed or removed, and how many rows changed. Running `leadloop clean` two times in a row changes nothing the second time.

**Older database files** are updated by themselves: the `clean_note` column is added when it is missing.

## Demo mode and the pipeline

**Demo mode is the default.** It uses fake drivers: nothing leaves your computer, no account is needed, and nothing costs money. The fake drivers return fixed, repeatable results so the whole pipeline can run and be tested.

**Lead flow:**

```
new  --send-->  contacted  --call-->  interested / not_interested
                                      (called when no clear answer)
```

- `leadloop send [--channel email|sms] [--template first_touch] [--limit N]`
  Sends the first message to leads with status `new`. Leads with no email (for email) or no phone (for SMS) are skipped and counted. Each sent lead gets an `email_sent` or `sms_sent` event and moves to `contacted`.
- `leadloop call [--limit N]`
  Calls leads with status `contacted` that have a phone number. Each call writes `call_started`, `call_answered` and `call_result` events. The lead status comes from the answers: `interested` or `not_interested`, or `called` when there is no clear answer. Leads with email only stay `contacted`. A real driver (Twilio) only places the call: the lead becomes `called`, and the answers arrive later at the webhook and set the final status.
- `leadloop demo [--limit N]`
  Runs the first email step and then the call step, in one command.
- `--limit N` is the most leads to try in that run. Without it, the command works on all matching leads. A second run never contacts or calls the same lead again.

**Fake voice answers:** the fake voice driver asks three fixed questions and gives sample answers. It marks every third lead (by id) as not interested and the others as interested, so a demo shows a mix of outcomes. The outcome is written in the `call_result` event, and the lead status becomes `interested` or `not_interested`.

**Templates:** `first_touch` is the only template for now. You can use `{name}`, `{company}` and `{role}` in the subject and body. When a field is empty, the message says `there` (for name) or `your team` (for company).

**Drivers:** every outside service sits behind a small interface in `leadloop/drivers/base.py`. The fake versions are in `leadloop/drivers/fake.py`. The real drivers are in `leadloop/drivers/smtp_email.py` (email), `leadloop/drivers/twilio_sms.py` (SMS) and `leadloop/drivers/twilio_voice.py` (voice). The pipeline code does not know or care which driver it uses, so a real driver can be added later without changing the pipeline.

## Real email (SMTP)

`leadloop send --channel email` uses the fake driver by default (demo mode). To send real email through your own mail server, set the driver to `smtp` and add your server details. Keep the settings in a local `.env` file (it is not in git). Copy `.env.example` to `.env` and fill in the values:

```ini
LEADLOOP_EMAIL_DRIVER=smtp
LEADLOOP_SMTP_HOST=smtp.example.com
LEADLOOP_SMTP_PORT=587
LEADLOOP_SMTP_SECURITY=starttls
LEADLOOP_SMTP_USER=you@example.com
LEADLOOP_SMTP_PASSWORD=your-app-password
LEADLOOP_SMTP_FROM=you@example.com
```

| Setting | Meaning | Default |
|---------|---------|---------|
| `LEADLOOP_EMAIL_DRIVER` | `fake` (demo mode) or `smtp` (real email) | `fake` |
| `LEADLOOP_SMTP_HOST` | Mail server name, for example `smtp.gmail.com` | — (required) |
| `LEADLOOP_SMTP_PORT` | Server port | `587`, or `465` when security is `ssl` |
| `LEADLOOP_SMTP_SECURITY` | `starttls` (port 587), `ssl` (port 465) or `none` | `starttls` |
| `LEADLOOP_SMTP_USER` | Login name | empty (no login) |
| `LEADLOOP_SMTP_PASSWORD` | Login password or app password | empty |
| `LEADLOOP_SMTP_FROM` | Sender address in the `From` header | `LEADLOOP_SMTP_USER` |

A key that is already set in your environment wins over the `.env` file. The settings are read each time you run `leadloop send`.

**What the driver does:** for each new lead it makes one plain-text email from the `first_touch` template and sends it through your SMTP server. It uses STARTTLS or SSL with a checked certificate when you ask for it, then logs in if a user name is set.

**When sending fails:** if the server cannot be reached or refuses the email, the lead stays `new` and the run counts it under `Failed`. The error text starts with `SMTP error:`. The password is never printed.

**Who uses the real driver:** only `leadloop send`. `leadloop demo`, the HTTP API and the dashboard always use the fake driver (demo mode). `leadloop send --channel sms` uses `LEADLOOP_SMS_DRIVER` (see below).

**Notes:**
- Use an app password when your mail provider needs one (Gmail and many others do when 2-step login is on).
- Send a few emails first (`--limit 1`) to your own address, check that it arrives, then raise the number.
- Real sending stops at the hourly limit (30 messages per hour by default; see [Safety limits](#safety-limits-real-drivers-only)). Do not send to people who did not agree to hear from you.

Example:

```bash
leadloop import examples/sample_leads.csv
leadloop clean
leadloop send --channel email --limit 1    # one real email when .env sets smtp
```

The output says which driver ran: `(demo mode)` or `(live, driver: smtp)`.

## Real SMS (Twilio)

`leadloop send --channel sms` uses the fake driver by default (demo mode). To send real text messages, use [Twilio Programmable Messaging](https://www.twilio.com/docs/messaging). It uses the same Twilio account as the real voice calls. Set the SMS driver to `twilio` and add your Twilio details:

```ini
LEADLOOP_SMS_DRIVER=twilio
LEADLOOP_TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
LEADLOOP_TWILIO_AUTH_TOKEN=your-auth-token
LEADLOOP_TWILIO_FROM=+15550109999
```

| Setting | Meaning | Default |
|---------|---------|---------|
| `LEADLOOP_SMS_DRIVER` | `fake` (demo mode) or `twilio` (real SMS) | `fake` |
| `LEADLOOP_TWILIO_ACCOUNT_SID` | Twilio Account SID (starts with `AC`) | — (required) |
| `LEADLOOP_TWILIO_AUTH_TOKEN` | Twilio Auth Token | — (required) |
| `LEADLOOP_TWILIO_FROM` | Your Twilio number in E.164 form | — (required) |
| `LEADLOOP_TWILIO_SMS_FROM` | A different Twilio number for SMS only | `LEADLOOP_TWILIO_FROM` |

**What the driver does:** for each new lead with a phone number it sends one plain-text SMS: the text of the `first_touch` template. The lead gets an `sms_sent` event and moves to `contacted`.

**When sending fails:** if Twilio refuses the message (wrong number, no balance, bad key), the lead stays `new` and the run counts it under `Failed`. The error text starts with `Twilio error:`. The auth token is never printed.

**Who uses the real driver:** only `leadloop send --channel sms`. `leadloop demo`, the HTTP API and the dashboard always use the fake driver (demo mode).

**Notes:**
- Twilio needs a funded account and an SMS-capable number that can text the lead's country.
- The template text is longer than one SMS part; Twilio splits it into 2–3 parts and bills each part. Edit the template in `leadloop/pipeline.py` or shorten it for SMS.
- Real sending stops at the hourly limit (see below). Only text people who agreed to hear from you; include a way to stop in real campaigns.

Example:

```bash
leadloop import examples/sample_leads.csv
leadloop clean --country US
leadloop send --channel sms --limit 1    # one real SMS when .env sets twilio
```

The output says which driver ran: `(demo mode)` or `(live, driver: twilio)`.

## Real voice calls (Twilio)

`leadloop call` uses the fake driver by default (demo mode). To place real phone calls, use [Twilio Programmable Voice](https://www.twilio.com/docs/voice). Set the voice driver to `twilio` and add your Twilio details and a public URL:

```ini
LEADLOOP_VOICE_DRIVER=twilio
LEADLOOP_PUBLIC_URL=https://your-tunnel.example.com
LEADLOOP_TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
LEADLOOP_TWILIO_AUTH_TOKEN=your-auth-token
LEADLOOP_TWILIO_FROM=+15550109999
```

| Setting | Meaning | Default |
|---------|---------|---------|
| `LEADLOOP_VOICE_DRIVER` | `fake` (demo mode) or `twilio` (real calls) | `fake` |
| `LEADLOOP_TWILIO_ACCOUNT_SID` | Twilio Account SID (starts with `AC`) | — (required) |
| `LEADLOOP_TWILIO_AUTH_TOKEN` | Twilio Auth Token | — (required) |
| `LEADLOOP_TWILIO_FROM` | Your Twilio phone number, E.164 form | — (required) |
| `LEADLOOP_PUBLIC_URL` | Public address of your leadloop server (for example an ngrok tunnel) | — (required) |
| `LEADLOOP_CALL_SCRIPT` | Path to the question file | `examples/call_script.json` |

**How a real call works:**

1. `leadloop call` posts to the Twilio Calls API. Twilio rings the lead and the lead becomes `called`.
2. Twilio asks your server for the script at `POST /voice/twilio?lead_id=1&step=0` (so `leadloop serve` must be running and reachable on `LEADLOOP_PUBLIC_URL`).
3. Your server says the greeting and the first question, and collects the spoken answer.
4. Twilio sends each answer back to `/voice/twilio`. Each answer is saved in the `call_answers` table.
5. After the last question, the server writes `call_answered` and `call_result` events with every question and answer, and sets the lead status from the first answer.

**The call script:** edit `examples/call_script.json`, or point `LEADLOOP_CALL_SCRIPT` at your own JSON file:

```json
{
  "greeting": "Hello, this is Elisha from leadloop. I have three quick questions for {company}.",
  "questions": [
    "Are you still looking for help with new leads?",
    "Is tomorrow afternoon a good time for a short call?",
    "Is this phone number the best way to reach you?"
  ],
  "closing": "Thank you for your time. Goodbye.",
  "interested_words": ["yes", "yeah", "yep", "sure"],
  "not_interested_words": ["no", "not interested", "stop", "do not call"]
}
```

`{name}`, `{company}` and `{role}` are filled from the lead. When a field is empty, the script says `there` or `your team`.

**Status from the answers:** the first answer decides:

- it has a word from `not_interested_words` -> status `not_interested`
- it has a word from `interested_words` -> status `interested`
- it is empty or has neither -> status stays `called`

Whole words are matched, so `yesterday` does not count as `yes`. Not-interested words are checked first.

**When a call fails:** if Twilio refuses the call (wrong number, no balance, bad key), a `call_result` event says `Call failed: Twilio error: …`, the lead stays `contacted`, and the run counts it under `Failed`. The auth token is never printed.

**Who uses the real driver:** only `leadloop call`. `leadloop demo`, the HTTP API `/calls` and the dashboard always use the fake driver (demo mode).

**Security:** the webhook is open by default so local tests work. When `LEADLOOP_TWILIO_AUTH_TOKEN` and `LEADLOOP_PUBLIC_URL` are set, every webhook request must carry a valid `X-Twilio-Signature` (same check as the Twilio SDK), and other requests get `403`.

**Notes:**
- Twilio needs a funded account and a phone number that can call the lead's country.
- For a local server, use a tunnel (for example `ngrok http 8000`) and set `LEADLOOP_PUBLIC_URL` to the tunnel address (it starts with `https://`).
- Calls are placed as fast as the loop runs; Twilio allows about one new call per second.
- Real calls only start inside the calling hours (9:00 to 17:59 local time by default; see [Safety limits](#safety-limits-real-drivers-only)). Leads with status `do_not_call` are never called. Only call people who agreed to hear from you.

## Safety limits (real drivers only)

Two simple limits protect your sender name when real drivers run:

| Setting | Meaning | Default |
|---------|---------|---------|
| `LEADLOOP_MAX_MESSAGES_PER_HOUR` | Most emails or SMS messages in the last 60 minutes, per channel. `0` means no limit. | `30` |
| `LEADLOOP_CALL_START_HOUR` | First local hour when real calls may start | `9` (9:00 am) |
| `LEADLOOP_CALL_END_HOUR` | Local hour when real calls must stop (the end hour is not allowed) | `18` (6:00 pm) |

The local time is the clock on the computer where `leadloop` runs.

**Hourly limit (`leadloop send`):** before each real send, leadloop counts the `email_sent` or `sms_sent` events on that channel in the last hour, from its own database. When the limit is reached, the run stops and says `Stopped by the hourly limit`. Leads not sent yet stay `new`, so the next run picks them up. Each channel has its own count. Example: with a limit of 30, a run of 50 new leads sends 30 now and 20 on the next run.

**Calling hours (`leadloop call`):** before the call loop starts, leadloop checks the local time. Outside the calling hours it makes no call and says `Calls skipped: outside calling hours`. The leads stay `contacted`. Run the command again inside the hours.

The database keeps the time of every send and call, so the limits are based on facts, not on memory. Bad setting values (for example `LEADLOOP_MAX_MESSAGES_PER_HOUR=lots`) stop the command with an error.

**Demo mode is never limited.** `leadloop demo`, `--channel` runs with the fake driver, the HTTP API and the dashboard work at any hour and with any number of leads.

## HTTP API

`leadloop serve [--host 127.0.0.1] [--port 8000] [--db PATH]` starts a small web server. Open **http://127.0.0.1:8000/docs** to see every route, try it from the page, and do the whole demo flow: upload a CSV, send, call, and read a lead's history. The server needs the extra packages: `pip install -e ".[api]"` (FastAPI, uvicorn and python-multipart). If they are missing, `leadloop serve` tells you the command to run.

The API uses the same database and the same pipeline functions as the command line. Send and calls through the API always run in demo mode (fake drivers). Real email, real SMS and real calls use the command line with a driver set in `.env`.

| Method and path | What it does |
|-----------------|--------------|
| `GET /health` | Says the API is awake. Returns `{"status": "ok", "version": "1.0.0"}`. |
| `GET /summary` | Dashboard counts: `total`, `new`, `bad_data`, `contacted`, `called`, `interested`, `not_interested`, `do_not_call`. |
| `GET /leads` | Lists leads, oldest first. Options: `status` (for example `new`, `contacted`, `called`), `limit` (1–1000, default 100), `offset` (default 0). |
| `GET /leads/{id}` | One lead, with its full history in `events` (oldest first). Returns 404 when the lead does not exist. |
| `POST /leads/import` | Upload a CSV file as a form field named `file`. Optional `?source=NAME`. Returns the counts: `rows_read`, `added`, `duplicates`, `skipped_no_contact`, `skipped_empty`. |
| `POST /leads/import-openleads` | Upload the `leads.csv` file made by openleads as a form field named `file`. Optional `?source=NAME` (default `openleads`) and `?country=CC` (for example `US`; default `LEADLOOP_DEFAULT_COUNTRY`). Returns the counts: `rows_read`, `added`, `duplicates`, `skipped_no_phone`, `skipped_empty`, `phones_not_converted`. A plain CSV list gets 400. |
| `POST /send` | Body: `{"channel": "email" or "sms", "template": "first_touch", "limit": N}` — all fields are optional. Sends to `new` leads and returns the counts and `lead_ids`. |
| `POST /calls` | Body: `{"limit": N}` (optional; an empty body works). Calls `contacted` leads with a phone (demo mode) and returns the counts and `lead_ids`. |
| `POST /voice/twilio` | Twilio voice webhook. Query: `lead_id`, `step` (0 starts the call; `N` sends the answer to question `N - 1`). Form field: `SpeechResult`. Returns TwiML (XML). Needs `leadloop serve`, and `LEADLOOP_PUBLIC_URL` when the signature check is on. |

**Errors:** a wrong value (unknown status, unknown template, bad file) returns 400 with a short `detail` message. A wrong field type or a limit below 1 returns 422. A missing lead returns 404.

**Try it with curl:**

```bash
curl http://127.0.0.1:8000/health
curl -F "file=@examples/sample_leads.csv" http://127.0.0.1:8000/leads/import
curl -F "file=@examples/openleads_leads.csv" "http://127.0.0.1:8000/leads/import-openleads?country=US"
curl -X POST -H "Content-Type: application/json" -d '{"channel": "email"}' http://127.0.0.1:8000/send
curl -X POST -H "Content-Type: application/json" -d '{}' http://127.0.0.1:8000/calls
curl http://127.0.0.1:8000/leads/1
```

**Notes:** the server listens on 127.0.0.1 only, so other computers cannot reach it. There is no login yet. Each request opens and closes its own database connection.

## Dashboard (React)

The dashboard lives in `web/`. It is one page that uses the API routes above:

- **Summary cards**: total leads, new, contacted, interested, not interested. Leads move to interested or not interested after a call, so the cards show the call outcomes.
- **Import CSV** button: upload a list from the page.
- **Import openleads CSV** button: upload the `leads.csv` file made by openleads from the page. The notice shows rows added, duplicates skipped, rows skipped for no phone, and (when a country is not set) phones not converted to E.164.
- **Leads table** with a status filter. Click a row to open the **lead panel** with the contact details and the full history.
- **Send first email** and **Start calls** buttons. Each one asks you to confirm first, then shows the result.

The page says **demo mode** at the top: messages and calls are simulated.

### Screenshots

These are from the demo run with `examples/sample_leads.csv` in demo mode.

**Dashboard and summary cards** — after the demo: 10 leads, 6 interested, 2 not interested, 2 contacted (email only, so no call).

![Dashboard summary: cards for total leads, new, contacted, interested and not interested, and the leads table](docs/screenshots/dashboard-summary.png)

**Lead history** — click a row to see the contact details and every event for that lead.

![Lead panel for a not-interested lead with its full history: imported, email sent, call started, call answered, call result with the answers](docs/screenshots/lead-history.png)

**Demo call result** — click **Start calls** and confirm; the page shows the counts and the lead history shows the call answers.

![Demo call result: the page says Calls started: 8. Answered: 8. Interested: 6. Not interested: 2. and the panel shows the call result with the answers](docs/screenshots/demo-call-result.png)

There is no demo video. These three screenshots show the same demo run: import the sample file, send the first email, start the calls, then read a lead's history.

**Run it in development (two terminals):**

```bash
# terminal 1: the API on http://127.0.0.1:8000
pip install -e ".[api]"
leadloop serve

# terminal 2: the dashboard on http://localhost:5173
cd web
npm install
npm run dev
```

In development, the page at http://localhost:5173 sends API requests to the server on port 8000 (the Vite proxy in `web/vite.config.js`). To use another API address, set `LEADLOOP_API` for the proxy, or `VITE_API_BASE` for the page.

**Or run everything on one server:** build the page once, then start the API:

```bash
cd web && npm install && npm run build && cd ..
leadloop serve                 # dashboard at http://127.0.0.1:8000/
```

When the built folder `web/dist` exists, the API serves the dashboard at `/` next to the API routes and `/docs`.

## Docker Compose (one command)

Needs Docker with the Compose plugin. From the repo folder:

```bash
docker compose up --build
```

Then open **http://localhost:8080/** for the dashboard. The API docs page is at http://localhost:8080/docs.

The stack has three parts:

| Part | What it does |
|------|--------------|
| `api` | The leadloop API (FastAPI and uvicorn on port 8000, inside the Compose network only). It also serves the built dashboard at `/`. |
| `dashboard` | nginx on port 8080. It serves the built React page and sends the API paths (`/health`, `/summary`, `/leads`, `/send`, `/calls`, `/voice/`, `/docs`) to `api:8000`. |
| database | A SQLite file at `/data/leadloop.db` in the named volume `leadloop-data`. The data stays when the containers stop. |

**Demo mode is the default** in Docker too. To use real email or real calls, put your settings in a local `.env` file (copy `.env.example`); Compose reads that file and passes the driver settings to the `api` service. For real voice calls, set `LEADLOOP_PUBLIC_URL` to a public address that reaches port 8080.

**Commands:**

```bash
docker compose up -d --build     # start in the background
docker compose logs -f api       # watch the API logs
docker compose down              # stop; the database file stays in the volume
docker compose down -v           # stop and delete the database volume too
```

The workflow on GitHub runs this same stack on every push, sends the demo flow through port 8080, and checks the counts (`.github/workflows/tests.yml`, job `docker`).

**Dashboard tests:**

```bash
cd web
npm install
npm test
```

The tests use Vitest and Testing Library with a mocked API. They cover the summary cards, the status filter, the lead panel and history, the confirm step for send and calls, CSV import, and error messages.

## Lead history (events)

Every action on a lead is saved as one row in the `events` table. The rows for one lead, oldest first, are its history. Each event stores: `id`, `lead_id`, `type`, `channel` (empty for now), `message`, `created_at` (UTC).

Event types:

| Type | When it is written | Now |
|------|--------------------|-----|
| `imported` | A lead is added from a CSV file. Message example: `Imported from example_list_a` | yes |
| `cleaned` | `leadloop clean` changes an email, phone or status. Message example: `phone: +1 555 010 1001 -> +15550101001` | yes |
| `email_sent`, `sms_sent` | First contact sent | yes |
| `call_started`, `call_answered`, `call_result` | Voice call steps | yes |
| `note` | A person adds a free-text note | later |

**What makes a `cleaned` event:** one event is written for each lead that `leadloop clean` changes. The message lists every change, for example `email removed (invalid email)` or `email removed; phone removed; status: new -> bad_data (invalid email; invalid phone)`. A clean run that changes nothing writes no events. An import that skips a duplicate or bad row writes no event.

**Show a history:** `leadloop history <lead_id>`. It prints the lead, its contact details and status, and each event with its time. When a lead is deleted, its events are deleted too.


## How the parts fit

| Folder | What it holds |
|--------|---------------|
| `leadloop/` | Python package: lead model (`models.py`), database (`db.py`), import (`importer.py`), cleaning (`cleaning.py`), events/history (`events.py`), pipeline (`pipeline.py`), rate limit and calling hours (`limits.py`), call script and TwiML (`voice.py`), HTTP API (`api.py`), drivers (`drivers/`), command line (`cli.py`) |
| `leadloop/drivers/` | The driver interfaces (`base.py`), the fake drivers for demo mode (`fake.py`), the real SMTP email driver (`smtp_email.py`), the real Twilio SMS driver (`twilio_sms.py`) and the real Twilio voice driver (`twilio_voice.py`) |
| `leadloop/config.py` | Reads a local `.env` file into the environment |
| `leadloop/connectors/` | Connectors that import another tool's output: `openleads.py` reads the openleads `leads.csv` file |
| `web/` | The React dashboard (Vite): page, API helpers and tests. Built files go to `web/dist` (not in git) |
| `examples/` | Sample CSV with fake leads, a sample openleads `leads.csv` file (`openleads_leads.csv`) and the editable call script (`call_script.json`) |
| `Dockerfile`, `docker-compose.yml`, `docker/nginx.conf` | The Docker Compose stack: API, dashboard (nginx) and the database volume |
| `tests/` | pytest tests for the model, import, the openleads connector, cleaning, events, pipeline, limits, API, SMTP email, Twilio SMS, Twilio voice and the Docker files |

**Database:** SQLite, one file (`leadloop.db` by default). The `leads` table has: `id`, `name`, `email`, `phone`, `company`, `role`, `source`, `status`, `clean_note`, `created_at`, `updated_at`. Email and phone are unique where present. `clean_note` holds a short reason when a value was cleared or the row was marked `bad_data`.

**Events table:** `id`, `lead_id`, `type`, `channel`, `message`, `created_at`. Each row belongs to one lead. Deleting a lead deletes its events.

**Lead statuses:** `new`, `bad_data`, `contacted`, `called`, `interested`, `not_interested`, `do_not_call`.

**Drivers:** every outside service sits behind a small file with the same functions. Demo mode uses fake files. You switch to a real service with one setting. To add a provider, copy a driver file and fill in the same functions.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

The dev extra includes pytest, FastAPI, its test client (httpx), python-multipart for the API tests and PyYAML for the Docker file tests.

The tests include `tests/test_openleads.py` for the openleads connector (read the file, map the fields, skip duplicates, clean and run the demo flow) and route tests for `POST /leads/import-openleads` in `tests/test_api.py`.

**On GitHub:** the workflow in `.github/workflows/tests.yml` runs these Python tests (on Python 3.10 and 3.12), the dashboard tests (plus the dashboard build) and a Docker Compose smoke test on every push. The tests cover the real SMTP, Twilio SMS and Twilio voice drivers with fake servers and fake HTTP replies, so no real account is needed.

## Roadmap

- [x] Project skeleton, CLI and lead model
- [x] CSV import with duplicate check
- [x] openleads connector (`leadloop import-openleads`, `POST /leads/import-openleads`, dashboard button)
- [x] SQLite database and sample file
- [x] Cleaning: email and phone format check, bad-row flag, E.164 phone format
- [x] Events table and lead history (`leadloop history`)
- [x] Fake drivers and demo mode (`send`, `call`, `demo`)
- [x] Lead status changes on contact and calls
- [x] CI on GitHub (GitHub Actions runs the tests on every push)
- [x] Real email driver (SMTP) behind a setting (`.env`)
- [x] Real SMS driver (Twilio) behind a setting (`.env`)
- [x] Real voice driver (Twilio) and status from answers
- [x] Rate limits and calling hours
- [x] API routes (FastAPI) with `/docs` page (`leadloop serve`)
- [x] Dashboard (React), using the API routes
- [x] Final README polish with screenshots
- [x] Docker Compose: `docker compose up --build` starts the API, the dashboard and the database
- [x] Screenshots in the README (`docs/screenshots/`)
- No demo video: the screenshots show the demo run.

See `Leadloop-Project-Plan.md` for the full plan, and [CHANGELOG.md](CHANGELOG.md) for what changed in each version (latest tag: `v1.0.0`).

## Safety and limits

- **Demo mode is the default.** Nothing leaves your computer until you set a real driver in `.env`.
- **Never call or message people without consent in live mode.** Leads with status `do_not_call` are never picked for sending or calling. There is no button for that status yet: set it in the database with `UPDATE leads SET status = 'do_not_call' WHERE id = ...`.
- **Real calls only start inside the calling hours:** 9:00 to 17:59 local time by default (`LEADLOOP_CALL_START_HOUR`, `LEADLOOP_CALL_END_HOUR`).
- **Real messages are limited to 30 per hour, per channel, by default** (`LEADLOOP_MAX_MESSAGES_PER_HOUR`). This protects your sender name.
- **No secrets, real phone numbers or personal data in the repo.** Examples use fake data.
- **What is not tested live:** the real SMTP, Twilio SMS and Twilio voice paths are tested with fake servers and fake HTTP replies. A real send needs your own account keys and an internet connection.

## Licence

MIT. See [LICENSE](LICENSE).

---

Built by [Elisha Enaruvbe](https://github.com/elinas0).
