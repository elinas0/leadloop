// Small functions that talk to the leadloop HTTP API.
// The API base is empty by default: in development, Vite sends the API
// paths to the FastAPI server. Set VITE_API_BASE to use another address.

const BASE = (import.meta.env.VITE_API_BASE ?? "").replace(/\/$/, "");

async function request(path, options) {
  const response = await fetch(`${BASE}${path}`, options);

  let body = null;
  try {
    body = await response.json();
  } catch {
    // Some error responses have no JSON body.
  }

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    if (body && body.detail) {
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    }
    throw new Error(detail);
  }
  return body;
}

function postJson(path, payload) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
}

export function fetchSummary() {
  return request("/summary");
}

export function fetchLeads() {
  return request("/leads?limit=1000");
}

export function fetchLead(id) {
  return request(`/leads/${id}`);
}

export function importCsv(file) {
  const form = new FormData();
  form.append("file", file);
  return request("/leads/import", { method: "POST", body: form });
}

export function importOpenleadsCsv(file) {
  const form = new FormData();
  form.append("file", file);
  return request("/leads/import-openleads", { method: "POST", body: form });
}

export function sendFirstEmail() {
  return postJson("/send", { channel: "email", template: "first_touch" });
}

export function startCalls() {
  return postJson("/calls", {});
}
