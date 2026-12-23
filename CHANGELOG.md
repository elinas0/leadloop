# Changelog

All notable changes to leadloop are in this file.

## [Unreleased]

### Added

- Docker Compose stack (`docker compose up --build`): the API, the dashboard
  behind nginx on port 8080, and the SQLite database in a named volume.
- Docker Compose smoke test in GitHub Actions.
- Three dashboard screenshots in the README: summary, lead history and demo
  call result.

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
- Not built yet: real SMS driver, rate limits, calling hours, Docker Compose,
  screenshots and the demo video.

[v0.1.0]: https://github.com/elinas0/leadloop/releases/tag/v0.1.0
