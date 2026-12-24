import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "./App.jsx";
import * as api from "./api.js";

vi.mock("./api", () => ({
  fetchSummary: vi.fn(),
  fetchLeads: vi.fn(),
  fetchLead: vi.fn(),
  importCsv: vi.fn(),
  importOpenleadsCsv: vi.fn(),
  sendFirstEmail: vi.fn(),
  startCalls: vi.fn(),
}));

const SUMMARY = {
  total: 3,
  new: 1,
  bad_data: 0,
  contacted: 1,
  called: 0,
  interested: 1,
  not_interested: 1,
  do_not_call: 0,
};

function makeLead(id, name, status, extra = {}) {
  return {
    id,
    name,
    email: `${name.split(" ")[0].toLowerCase()}@example.com`,
    phone: `+1555010100${id}`,
    company: "Northwind Dental",
    role: "Owner",
    source: "example_list_a",
    status,
    clean_note: "",
    created_at: "2026-12-22T10:00:00+00:00",
    updated_at: "2026-12-22T10:00:00+00:00",
    ...extra,
  };
}

const LEADS = [
  makeLead(1, "Ada Okafor", "new"),
  makeLead(2, "Ben Carter", "contacted"),
  makeLead(3, "Chidi Nwosu", "called"),
];

const DETAIL = {
  ...LEADS[0],
  events: [
    {
      id: 1,
      lead_id: 1,
      type: "imported",
      channel: "",
      message: "Imported from example_list_a",
      created_at: "2026-12-22T10:00:00+00:00",
    },
    {
      id: 2,
      lead_id: 1,
      type: "email_sent",
      channel: "email",
      message: "first_touch: Quick question for Northwind Dental",
      created_at: "2026-12-22T10:05:00+00:00",
    },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchSummary.mockResolvedValue(SUMMARY);
  api.fetchLeads.mockResolvedValue(LEADS);
  api.fetchLead.mockResolvedValue(DETAIL);
  api.sendFirstEmail.mockResolvedValue({
    channel: "email",
    template: "first_touch",
    sent: 1,
    skipped_no_address: 0,
    failed: 0,
    lead_ids: [1],
  });
  api.startCalls.mockResolvedValue({
    called: 1,
    answered: 1,
    interested: 1,
    not_interested: 0,
    lead_ids: [3],
  });
  api.importCsv.mockResolvedValue({
    rows_read: 10,
    added: 10,
    duplicates: 0,
    skipped_no_contact: 0,
    skipped_empty: 0,
  });
  api.importOpenleadsCsv.mockResolvedValue({
    rows_read: 4,
    added: 4,
    duplicates: 0,
    skipped_no_phone: 0,
    skipped_empty: 0,
    phones_not_converted: 0,
  });
});

async function renderApp() {
  render(<App />);
  await screen.findByTestId("lead-row-1");
}

describe("leadloop dashboard", () => {
  it("shows the summary cards and the leads table", async () => {
    await renderApp();

    expect(await within(screen.getByTestId("summary-total")).findByText("3")).toBeInTheDocument();
    expect(within(screen.getByTestId("summary-new")).getByText("1")).toBeInTheDocument();
    expect(within(screen.getByTestId("summary-contacted")).getByText("1")).toBeInTheDocument();
    expect(within(screen.getByTestId("summary-interested")).getByText("1")).toBeInTheDocument();
    expect(within(screen.getByTestId("summary-not-interested")).getByText("1")).toBeInTheDocument();
    // Leads move to interested or not_interested after calls, so there is no Called card.
    expect(screen.queryByTestId("summary-called")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("summary-interested")).getByText("Interested")).toBeInTheDocument();
    expect(within(screen.getByTestId("summary-not-interested")).getByText("Not interested")).toBeInTheDocument();

    expect(screen.getByTestId("lead-row-1")).toHaveTextContent("Ada Okafor");
    expect(screen.getByTestId("lead-row-2")).toHaveTextContent("Ben Carter");
    expect(screen.getByTestId("lead-row-3")).toHaveTextContent("Chidi Nwosu");
    expect(screen.getByText("demo mode")).toBeInTheDocument();
  });

  it("shows an empty state when there are no leads", async () => {
    api.fetchSummary.mockResolvedValue({ ...SUMMARY, total: 0, new: 0, contacted: 0, called: 0, interested: 0, not_interested: 0 });
    api.fetchLeads.mockResolvedValue([]);
    render(<App />);

    expect(await screen.findByText(/No leads yet/i)).toBeInTheDocument();
  });

  it("filters the table by status", async () => {
    const user = userEvent.setup();
    await renderApp();

    await user.selectOptions(screen.getByLabelText("Filter by status"), "called");
    expect(screen.queryByTestId("lead-row-1")).not.toBeInTheDocument();
    expect(screen.queryByTestId("lead-row-2")).not.toBeInTheDocument();
    expect(screen.getByTestId("lead-row-3")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Filter by status"), "interested");
    expect(screen.getByText("No leads with this status.")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Filter by status"), "all");
    expect(screen.getByTestId("lead-row-1")).toBeInTheDocument();
    expect(screen.getByTestId("lead-row-2")).toBeInTheDocument();
    expect(screen.getByTestId("lead-row-3")).toBeInTheDocument();
  });

  it("opens a lead panel with its history when a row is clicked", async () => {
    const user = userEvent.setup();
    await renderApp();

    await user.click(screen.getByTestId("lead-row-1"));

    const panel = await screen.findByTestId("lead-panel");
    expect(api.fetchLead).toHaveBeenCalledWith(1);
    expect(await within(panel).findByText("Ada Okafor")).toBeInTheDocument();
    expect(within(panel).getByText("ada@example.com")).toBeInTheDocument();

    const events = await within(panel).findAllByTestId("event-item");
    expect(events).toHaveLength(2);
    expect(events[0]).toHaveTextContent("imported");
    expect(events[0]).toHaveTextContent("Imported from example_list_a");
    expect(events[1]).toHaveTextContent("email_sent");
    expect(events[1]).toHaveTextContent("first_touch: Quick question for Northwind Dental");

    await user.click(within(panel).getByRole("button", { name: "Close" }));
    expect(screen.queryByTestId("lead-panel")).not.toBeInTheDocument();
  });

  it("asks for confirmation before sending and does nothing on cancel", async () => {
    const user = userEvent.setup();
    await renderApp();

    await user.click(screen.getByRole("button", { name: "Send first email" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Send the first email to all new leads (1) in demo mode?");
    expect(api.sendFirstEmail).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(api.sendFirstEmail).not.toHaveBeenCalled();
  });

  it("sends the first email after confirmation and shows the result", async () => {
    const user = userEvent.setup();
    await renderApp();

    await user.click(screen.getByRole("button", { name: "Send first email" }));
    await user.click(screen.getByRole("button", { name: "Confirm send" }));

    await waitFor(() => expect(api.sendFirstEmail).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Sent 1 email. Skipped without an email address: 0."
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // The summary and the list are loaded again after the action.
    await waitFor(() => expect(api.fetchSummary).toHaveBeenCalledTimes(2));
    expect(api.fetchLeads).toHaveBeenCalledTimes(2);
  });

  it("starts calls after confirmation and shows the result", async () => {
    const user = userEvent.setup();
    await renderApp();

    await user.click(screen.getByRole("button", { name: "Start calls" }));
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "Start calls to all contacted leads with a phone (1) in demo mode?"
    );
    await user.click(screen.getByRole("button", { name: "Confirm calls" }));

    await waitFor(() => expect(api.startCalls).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Calls started: 1. Answered: 1. Interested: 1. Not interested: 0."
    );
  });

  it("reloads the open lead panel after an action", async () => {
    const user = userEvent.setup();
    await renderApp();

    await user.click(screen.getByTestId("lead-row-1"));
    await screen.findByTestId("lead-panel");
    expect(api.fetchLead).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Send first email" }));
    await user.click(screen.getByRole("button", { name: "Confirm send" }));

    await waitFor(() => expect(api.fetchLead).toHaveBeenCalledTimes(2));
  });

  it("imports a CSV file and shows the counts", async () => {
    await renderApp();

    const file = new File(["name,email\nAda,ada@example.com\n"], "leads.csv", {
      type: "text/csv",
    });
    fireEvent.change(screen.getByTestId("import-input"), {
      target: { files: [file] },
    });

    await waitFor(() => expect(api.importCsv).toHaveBeenCalledTimes(1));
    expect(api.importCsv.mock.calls[0][0]).toBe(file);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Imported leads.csv: added 10, duplicates skipped 0."
    );
    await waitFor(() => expect(api.fetchLeads).toHaveBeenCalledTimes(2));
  });

  it("imports an openleads leads.csv file and shows the counts", async () => {
    await renderApp();

    const file = new File(
      ["name,phone,business_key\nBlue Ridge Roofing LLC,(540) 555-0101,key1\n"],
      "leads.csv",
      { type: "text/csv" }
    );
    fireEvent.change(screen.getByTestId("import-openleads-input"), {
      target: { files: [file] },
    });

    await waitFor(() => expect(api.importOpenleadsCsv).toHaveBeenCalledTimes(1));
    expect(api.importOpenleadsCsv.mock.calls[0][0]).toBe(file);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Imported openleads file leads.csv: added 4, duplicates skipped 0, skipped (no phone) 0."
    );
    await waitFor(() => expect(api.fetchLeads).toHaveBeenCalledTimes(2));
  });

  it("reports openleads phones that were not converted to E.164", async () => {
    api.importOpenleadsCsv.mockResolvedValue({
      rows_read: 4,
      added: 4,
      duplicates: 0,
      skipped_no_phone: 1,
      skipped_empty: 0,
      phones_not_converted: 4,
    });
    await renderApp();

    const file = new File(
      ["name,phone,business_key\nBlue Ridge Roofing LLC,(540) 555-0101,key1\n"],
      "leads.csv",
      { type: "text/csv" }
    );
    fireEvent.change(screen.getByTestId("import-openleads-input"), {
      target: { files: [file] },
    });

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Imported openleads file leads.csv: added 4, duplicates skipped 0, skipped (no phone) 1. Phones not converted to E.164: 4."
    );
  });

  it("shows the API error when an openleads file is not valid", async () => {
    api.importOpenleadsCsv.mockRejectedValue(
      new Error("This is not an openleads leads.csv file: missing column(s) phone, business_key. For a plain lead list use: leadloop import <file>.")
    );
    await renderApp();

    const file = new File(["name,email\nAda,ada@example.com\n"], "leads.csv", {
      type: "text/csv",
    });
    fireEvent.change(screen.getByTestId("import-openleads-input"), {
      target: { files: [file] },
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "not an openleads leads.csv file"
    );
  });

  it("shows an error when the list fails to load", async () => {
    api.fetchLeads.mockRejectedValue(new Error("Request failed (500)"));
    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Request failed (500)");
  });

  it("shows an error from the API when an action fails", async () => {
    const user = userEvent.setup();
    api.sendFirstEmail.mockRejectedValue(new Error("Unknown template: 'nope'"));
    await renderApp();

    await user.click(screen.getByRole("button", { name: "Send first email" }));
    await user.click(screen.getByRole("button", { name: "Confirm send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown template: 'nope'");
    // The dialog stays open so the user can try again or cancel.
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
