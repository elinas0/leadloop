# leadloop

**Open-source lead-to-call automation.** Import a list of leads, clean it, send the first message, run a short AI voice call, and see every result on one dashboard.

`leadloop` is for small sales teams, agencies and automation builders who want a clear, self-hosted path from a lead list to a call result — with no lock-in to one vendor.

> **Status:** in early development. The project skeleton, lead model, database, CSV import, list cleaning and the lead history work now. Drivers, calls, API and dashboard come next. See [Roadmap](#roadmap).

---

## What it does

1. **Import** leads from a CSV file. *(works now)*
2. **Clean** the list: check email and phone format, make all phones one standard format (E.164), and flag bad rows. *(works now)*
3. **Contact**: send the first email or SMS from a template.
4. **Call**: run an AI voice agent with a short 2–3 question script and save the answers.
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

Expected output for `leadloop history 1`:

```
Lead 1 — Ada Okafor (ada.okafor@example.com, +15550101001) [new]
2026-12-22T20:30:00+00:00  imported  Imported from example_list_a
2026-12-22T20:31:00+00:00  cleaned  phone: +1 555 010 1001 -> +15550101001
```

The times are in UTC and show when each action happened.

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

## Lead history (events)

Every action on a lead is saved as one row in the `events` table. The rows for one lead, oldest first, are its history. Each event stores: `id`, `lead_id`, `type`, `channel` (empty for now), `message`, `created_at` (UTC).

Event types:

| Type | When it is written | Now |
|------|--------------------|-----|
| `imported` | A lead is added from a CSV file. Message example: `Imported from example_list_a` | yes |
| `cleaned` | `leadloop clean` changes an email, phone or status. Message example: `phone: +1 555 010 1001 -> +15550101001` | yes |
| `email_sent`, `sms_sent` | First contact sent | later |
| `call_started`, `call_answered`, `call_result` | Voice call steps | later |
| `note` | A person adds a free-text note | later |

**What makes a `cleaned` event:** one event is written for each lead that `leadloop clean` changes. The message lists every change, for example `email removed (invalid email)` or `email removed; phone removed; status: new -> bad_data (invalid email; invalid phone)`. A clean run that changes nothing writes no events. An import that skips a duplicate or bad row writes no event.

**Show a history:** `leadloop history <lead_id>`. It prints the lead, its contact details and status, and each event with its time. When a lead is deleted, its events are deleted too.


## How the parts fit

| Folder | What it holds |
|--------|---------------|
| `leadloop/` | Python package: lead model (`models.py`), database (`db.py`), import (`importer.py`), cleaning (`cleaning.py`), events/history (`events.py`), command line (`cli.py`) |
| `examples/` | Sample CSV with fake leads |
| `tests/` | pytest tests for the model, database and import |
| `web/` | React dashboard (planned) |

**Database:** SQLite, one file (`leadloop.db` by default). The `leads` table has: `id`, `name`, `email`, `phone`, `company`, `role`, `source`, `status`, `clean_note`, `created_at`, `updated_at`. Email and phone are unique where present. `clean_note` holds a short reason when a value was cleared or the row was marked `bad_data`.

**Events table:** `id`, `lead_id`, `type`, `channel`, `message`, `created_at`. Each row belongs to one lead. Deleting a lead deletes its events.

**Lead statuses:** `new`, `bad_data`, `contacted`, `called`, `interested`, `not_interested`, `do_not_call`.

**Drivers (planned):** every outside service sits behind a small file with the same functions. Demo mode uses fake files. You switch to a real service with one setting. To add a provider, copy a driver file and fill in the same functions.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

## Roadmap

- [x] Project skeleton, CLI and lead model
- [x] CSV import with duplicate check
- [x] SQLite database and sample file
- [x] Cleaning: email and phone format check, bad-row flag, E.164 phone format
- [x] Events table and lead history (`leadloop history`)
- [ ] Fake drivers and demo mode
- [ ] Lead status changes on contact and calls
- [ ] CI on GitHub
- [ ] Real email (SMTP) and one SMS provider
- [ ] One real AI voice provider
- [ ] API routes (FastAPI)
- [ ] Dashboard (React)
- [ ] Docker Compose, screenshots and demo video

See `Leadloop-Project-Plan.md` for the full plan.

## Safety and limits

- Never call people without consent in live mode. Use the do-not-call list.
- Calls only start inside the allowed local hours.
- Message rates are limited to protect your sender name.
- No secrets, real phone numbers or personal data in the repo. Examples use fake data.

## Licence

MIT. See [LICENSE](LICENSE).

---

Built by [Elisha Enaruvbe](https://github.com/elinas0).
