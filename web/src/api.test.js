import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "./api.js";

function jsonResponse(body, ok = true, status = 200) {
  return { ok, status, json: async () => body };
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("api helpers", () => {
  it("fetches the summary", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ total: 2 }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await api.fetchSummary();

    expect(result).toEqual({ total: 2 });
    expect(fetchMock).toHaveBeenCalledWith("/summary", undefined);
  });

  it("fetches leads with a limit", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse([]));
    vi.stubGlobal("fetch", fetchMock);

    await api.fetchLeads();

    expect(fetchMock).toHaveBeenCalledWith("/leads?limit=1000", undefined);
  });

  it("fetches one lead by id", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ id: 7, events: [] }));
    vi.stubGlobal("fetch", fetchMock);

    await api.fetchLead(7);

    expect(fetchMock).toHaveBeenCalledWith("/leads/7", undefined);
  });

  it("sends the first email as JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ sent: 3 }));
    vi.stubGlobal("fetch", fetchMock);

    await api.sendFirstEmail();

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe("/send");
    expect(options.method).toBe("POST");
    expect(options.headers).toEqual({ "Content-Type": "application/json" });
    expect(JSON.parse(options.body)).toEqual({
      channel: "email",
      template: "first_touch",
    });
  });

  it("starts calls with an empty JSON body", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ called: 2 }));
    vi.stubGlobal("fetch", fetchMock);

    await api.startCalls();

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe("/calls");
    expect(options.method).toBe("POST");
    expect(JSON.parse(options.body)).toEqual({});
  });

  it("uploads a CSV file as form data", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ added: 10 }));
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(["name,email\nAda,ada@example.com\n"], "leads.csv", {
      type: "text/csv",
    });

    await api.importCsv(file);

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe("/leads/import");
    expect(options.method).toBe("POST");
    expect(options.body).toBeInstanceOf(FormData);
    expect(options.body.get("file")).toBe(file);
  });

  it("uploads an openleads CSV file as form data", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ added: 4 }));
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(
      ["name,phone,business_key\nBlue Ridge Roofing LLC,(540) 555-0101,key1\n"],
      "leads.csv",
      { type: "text/csv" }
    );

    await api.importOpenleadsCsv(file);

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe("/leads/import-openleads");
    expect(options.method).toBe("POST");
    expect(options.body).toBeInstanceOf(FormData);
    expect(options.body.get("file")).toBe(file);
  });

  it("throws the detail message from an error response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(jsonResponse({ detail: "Unknown template: 'nope'" }, false, 400))
    );

    await expect(api.sendFirstEmail()).rejects.toThrow("Unknown template: 'nope'");
  });

  it("throws a clear message when there is no JSON body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 500,
        json: async () => {
          throw new Error("not json");
        },
      })
    );

    await expect(api.fetchLeads()).rejects.toThrow("Request failed (500)");
  });
});
