import { useCallback, useEffect, useMemo, useState } from "react";
import * as api from "./api";
import "./App.css";

const STATUS_FILTERS = [
  "all",
  "new",
  "bad_data",
  "contacted",
  "called",
  "interested",
  "not_interested",
  "do_not_call",
];

const STATUS_LABELS = {
  all: "All statuses",
  new: "New",
  bad_data: "Bad data",
  contacted: "Contacted",
  called: "Called",
  interested: "Interested",
  not_interested: "Not interested",
  do_not_call: "Do not call",
};

function formatTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function SummaryCard({ label, value, testId }) {
  return (
    <div className="card" data-testid={testId}>
      <span className="card-value">{value == null ? "—" : value}</span>
      <span className="card-label">{label}</span>
    </div>
  );
}

export default function App() {
  const [leads, setLeads] = useState([]);
  const [summary, setSummary] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [selectedId, setSelectedId] = useState(null);
  const [selectedLead, setSelectedLead] = useState(null);
  const [pending, setPending] = useState(null); // "send" | "calls" | null
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const loadLead = useCallback(async (id) => {
    if (id == null) {
      setSelectedLead(null);
      return;
    }
    try {
      setSelectedLead(await api.fetchLead(id));
    } catch (err) {
      setError(err.message);
    }
  }, []);

  const refresh = useCallback(async () => {
    const [summaryData, leadsData] = await Promise.all([
      api.fetchSummary(),
      api.fetchLeads(),
    ]);
    setSummary(summaryData);
    setLeads(leadsData);
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        await refresh();
      } catch (err) {
        if (active) setError(err.message);
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [refresh]);

  const visibleLeads = useMemo(() => {
    if (statusFilter === "all") return leads;
    return leads.filter((lead) => lead.status === statusFilter);
  }, [leads, statusFilter]);

  const openLead = (id) => {
    setSelectedId(id);
    setSelectedLead(null);
    loadLead(id);
  };

  const closeLead = () => {
    setSelectedId(null);
    setSelectedLead(null);
  };

  const askAction = (action) => {
    setNotice("");
    setError("");
    setPending(action);
  };

  const runAction = async () => {
    if (!pending) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (pending === "send") {
        const result = await api.sendFirstEmail();
        setNotice(
          `Sent ${result.sent} email${result.sent === 1 ? "" : "s"}. ` +
            `Skipped without an email address: ${result.skipped_no_address}.`
        );
      } else {
        const result = await api.startCalls();
        setNotice(
          `Calls started: ${result.called}. Answered: ${result.answered}. ` +
            `Interested: ${result.interested}. Not interested: ${result.not_interested}.`
        );
      }
      setPending(null);
      await refresh();
      if (selectedId != null) await loadLead(selectedId);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const onImport = async (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api.importCsv(file);
      setNotice(
        `Imported ${file.name}: added ${result.added}, ` +
          `duplicates skipped ${result.duplicates}.`
      );
      await refresh();
      if (selectedId != null) await loadLead(selectedId);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  };

  const onImportOpenleads = async (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api.importOpenleadsCsv(file);
      let text =
        `Imported openleads file ${file.name}: added ${result.added}, ` +
        `duplicates skipped ${result.duplicates}, ` +
        `skipped (no phone) ${result.skipped_no_phone}.`;
      if (result.phones_not_converted > 0) {
        text +=
          ` Phones not converted to E.164: ${result.phones_not_converted}.`;
      }
      setNotice(text);
      await refresh();
      if (selectedId != null) await loadLead(selectedId);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  };

  return (
    <div className="app">
      <header className="top">
        <div>
          <h1>
            leadloop <span className="mode">demo mode</span>
          </h1>
          <p className="subtitle">
            Lead-to-call dashboard. Messages and calls are simulated; nothing is
            sent to real people.
          </p>
        </div>
        <div className="actions">
          <label className={`button ${busy ? "disabled" : ""}`}>
            Import CSV
            <input
              type="file"
              accept=".csv,text/csv"
              data-testid="import-input"
              onChange={onImport}
              disabled={busy}
            />
          </label>
          <label className={`button ${busy ? "disabled" : ""}`}>
            Import openleads CSV
            <input
              type="file"
              accept=".csv,text/csv"
              data-testid="import-openleads-input"
              onChange={onImportOpenleads}
              disabled={busy}
            />
          </label>
          <button
            type="button"
            className="button primary"
            onClick={() => askAction("send")}
            disabled={busy}
          >
            Send first email
          </button>
          <button
            type="button"
            className="button"
            onClick={() => askAction("calls")}
            disabled={busy}
          >
            Start calls
          </button>
        </div>
      </header>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}

      {pending && (
        <div className="confirm" role="dialog" aria-label="Confirm action">
          <p data-testid="confirm-text">
            {pending === "send"
              ? `Send the first email to all new leads (${summary?.new ?? 0}) in demo mode?`
              : `Start calls to all contacted leads with a phone (${summary?.contacted ?? 0}) in demo mode?`}
          </p>
          <div className="confirm-buttons">
            <button
              type="button"
              className="button primary"
              onClick={runAction}
              disabled={busy}
            >
              {pending === "send" ? "Confirm send" : "Confirm calls"}
            </button>
            <button
              type="button"
              className="button"
              onClick={() => setPending(null)}
              disabled={busy}
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      <section className="cards" aria-label="Summary">
        <SummaryCard label="Total leads" value={summary?.total} testId="summary-total" />
        <SummaryCard label="New" value={summary?.new} testId="summary-new" />
        <SummaryCard
          label="Contacted"
          value={summary?.contacted}
          testId="summary-contacted"
        />
        <SummaryCard
          label="Interested"
          value={summary?.interested}
          testId="summary-interested"
        />
        <SummaryCard
          label="Not interested"
          value={summary?.not_interested}
          testId="summary-not-interested"
        />
      </section>

      <div className={`content ${selectedId != null ? "with-panel" : ""}`}>
        <main className="list">
          <div className="toolbar">
            <h2>Leads</h2>
            <label className="filter">
              Status{" "}
              <select
                aria-label="Filter by status"
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
              >
                {STATUS_FILTERS.map((status) => (
                  <option key={status} value={status}>
                    {STATUS_LABELS[status]}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {loading ? (
            <p className="muted">Loading…</p>
          ) : leads.length === 0 ? (
            <p className="muted">
              No leads yet. Use <strong>Import CSV</strong> to add the sample
              file, then send and call in demo mode.
            </p>
          ) : visibleLeads.length === 0 ? (
            <p className="muted">No leads with this status.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Name</th>
                    <th>Company</th>
                    <th>Email</th>
                    <th>Phone</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleLeads.map((lead) => (
                    <tr
                      key={lead.id}
                      data-testid={`lead-row-${lead.id}`}
                      className={lead.id === selectedId ? "selected" : ""}
                      onClick={() => openLead(lead.id)}
                    >
                      <td>{lead.id}</td>
                      <td>{lead.name || "—"}</td>
                      <td>{lead.company || "—"}</td>
                      <td>{lead.email || "—"}</td>
                      <td>{lead.phone || "—"}</td>
                      <td>
                        <span className={`badge badge-${lead.status}`}>
                          {lead.status.replaceAll("_", " ")}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </main>

        {selectedId != null && (
          <aside className="panel" data-testid="lead-panel" aria-label="Lead details">
            <div className="panel-head">
              <h2>
                {selectedLead
                  ? selectedLead.name || `Lead ${selectedLead.id}`
                  : `Lead ${selectedId}`}
              </h2>
              <button type="button" className="link-button" onClick={closeLead}>
                Close
              </button>
            </div>

            {!selectedLead ? (
              <p className="muted">Loading…</p>
            ) : (
              <>
                <dl className="details">
                  <dt>Status</dt>
                  <dd>
                    <span className={`badge badge-${selectedLead.status}`}>
                      {selectedLead.status.replaceAll("_", " ")}
                    </span>
                  </dd>
                  <dt>Company</dt>
                  <dd>{selectedLead.company || "—"}</dd>
                  <dt>Role</dt>
                  <dd>{selectedLead.role || "—"}</dd>
                  <dt>Email</dt>
                  <dd>{selectedLead.email || "—"}</dd>
                  <dt>Phone</dt>
                  <dd>{selectedLead.phone || "—"}</dd>
                  <dt>Source</dt>
                  <dd>{selectedLead.source || "—"}</dd>
                  {selectedLead.clean_note && (
                    <>
                      <dt>Note</dt>
                      <dd>{selectedLead.clean_note}</dd>
                    </>
                  )}
                </dl>

                <h3>History</h3>
                {selectedLead.events.length === 0 ? (
                  <p className="muted">No events yet.</p>
                ) : (
                  <ol className="events">
                    {selectedLead.events.map((event) => (
                      <li key={event.id} data-testid="event-item">
                        <span className="event-type">{event.type}</span>
                        {event.channel && (
                          <span className="event-channel">{event.channel}</span>
                        )}
                        <time>{formatTime(event.created_at)}</time>
                        {event.message && <p>{event.message}</p>}
                      </li>
                    ))}
                  </ol>
                )}
              </>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}
