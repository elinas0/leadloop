# Changelog

All notable changes to leadloop are in this file.

## [Unreleased]

### Added

- openleads connector: `leadloop import-openleads FILE [--country CC] [--source NAME]`
  imports the `leads.csv` file made by
  [openleads](https://github.com/elinas0/openleads).
  - Maps the business `name` to `company` and `owner_first_name` to `name`.
  - Converts local phones to E.164 when `--country` (or
    `LEADLOOP_DEFAULT_COUNTRY`) is given; keeps the number as written otherwise.
  - Skips duplicates by phone, rows with no phone and empty rows, and counts
    each case in the output.
  - Writes the openleads score, category, website and business key into the
    `imported` event of each lead.
  - Rejects a plain CSV lead list with a message that points to
    `leadloop import`.
- `leadloop/connectors/openleads.py`, the sample file
  `examples/openleads_leads.csv` and tests in `tests/test_openleads.py`.
- `POST /leads/import-openleads` API route: upload an openleads `leads.csv`
  file as the form field `file`. Optional `?source=NAME` and `?country=CC`
  (default `LEADLOOP_DEFAULT_COUNTRY`). Returns `rows_read`, `added`,
  `duplicates`, `skipped_no_phone`, `skipped_empty`, `phones_not_converted`.
- Dashboard button **Import openleads CSV**: uploads an openleads file from
  the page and shows the counts in the notice.
- README section: openleads connector, API route and dashboard button.

## [v1.0.0] — 2026-12-23

Version 1.0.0. The full lead-to-call pipeline works in demo mode and with
real email, SMS and voice providers behind settings.

### Added

- Real SMS driver with Twilio Programmable Messaging, switched on with
  `LEADLOOP_SMS_DRIVER=twilio`. Uses the same Twilio account as the voice
  driver; an optional `LEADLOOP_TWILIO_SMS_FROM` sets a separate number.
- Hourly message limit for real sends (`LEADLOOP_MAX_MESSAGES_PER_HOUR`,
  default 30 per channel, 0 = no limit). The run stops when the limit is
  reached and says `Stopped by the hourly limit`. Unsent leads stay `new`.
- Calling hours for real calls (`LEADLOOP_CALL_START_HOUR`,
  `LEADLOOP_CALL_END_HOUR`, default 9 to 18 local time). Outside the hours
  the call run makes no call and says `Calls skipped: outside calling hours`.
- Demo mode is never limited: the fake drivers, the HTTP API and the
  dashboard work at any hour and with any number of leads.
- Docker Compose stack (`docker compose up --build`): the API, the dashboard
  behind nginx on port 8080, and the SQLite database in a named volume.
- Docker Compose smoke test in GitHub Actions.
- Three dashboard screenshots in the README: summary, lead history and demo
  call result.
- Tests for the hourly limit, calling hours and the Twilio SMS driver.

### Changed

- Version number is now 1.0.0 (`leadloop --version`, `/health`, package
  files).
- README: real SMS section, safety limits section, final polish of the file
  table and the driver notes.
- `leadloop send --channel sms` now uses `make_sms_driver()` (the
  `LEADLOOP_SMS_DRIVER` setting) instead of always using the fake driver.

### Notes

- No demo video: the README screenshots show the demo run.
- The real SMTP, Twilio SMS and Twilio voice drivers are tested with fake
  servers and fake HTTP replies. A real send needs your own account keys.

## [v0.1.0] — 2026-12-23

First working version. The full lead-to-call pipeline runs in demo mode with
no keys and no cost.

### Added

- Lead model with statuses: `new`, `bad_data`, `contacted`, `called`,
  `interested`, `not_interested`, `do_not_call`.
- CSV import with header aliases and a duplicate check by email and phone
  (`leadloop import`).
- Cleaning: email and phone format check, phones made E.164, bad rows marked
  `bad_data` with a reason (`leadloop clean`).
- Events table and lead history (`leadloop history <id>`).
- Fake email, SMS and voice drivers, and the demo pipeline
  (`leadloop send`, `leadloop call`, `leadloop demo`).
- Real email driver over SMTP, switched on with `LEADLOOP_EMAIL_DRIVER=smtp`.
- Real voice driver with Twilio Programmable Voice: call script in
  `examples/call_script.json`, TwiML questions, answers saved at the
  `/voice/twilio` webhook, lead status set from the first answer.
- Local `.env` settings file and `.env.example`.
- HTTP API with a `/docs` page (`leadloop serve`): `/health`, `/summary`,
  `/leads`, `/leads/{id}`, `/leads/import`, `/send`, `/calls`, `/voice/twilio`.
- React dashboard served at `/` when `web/dist` is built: summary cards for
  total, new, contacted, interested and not interested; CSV import; status
  filter; lead panel with history; confirm step for send and calls.
- Tests for the model, import, cleaning, events, pipeline, API, SMTP email,
  Twilio voice and the dashboard.
- GitHub Actions workflow that runs the Python and dashboard tests on every
  push.
- MIT licence and README with setup steps.

### Notes

- Demo mode is always the default. Real email and real calls only run when
  you set the matching driver in `.env`.
- Not built in this version: real SMS driver, rate limits, calling hours,
  Docker Compose, screenshots and the demo video.

[v1.0.0]: https://github.com/elinas0/leadloop/releases/tag/v1.0.0
[v0.1.0]: https://github.com/elinas0/leadloop/releases/tag/v0.1.0
