// Unit tests with a scripted fetch. They check how this client builds requests and
// reads errors; they are NOT evidence that the real API works (see the browser check
// recorded in docs/DEVELOPMENT_STATE.md).
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, createClient, errorMessage } from "./api";

function scripted(status: number, body: unknown) {
  return vi.fn(async (_url: string, _init?: RequestInit) =>
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    }),
  );
}

afterEach(() => vi.restoreAllMocks());

describe("request building", () => {
  it("sends the key in a header and never in the URL", async () => {
    const fetcher = scripted(200, []);
    await createClient(() => "k-123", fetcher).get("/projects");
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe("/sis/api/v1/projects");
    expect(new Headers(init?.headers).get("x-api-key")).toBe("k-123");
    expect(url).not.toContain("k-123");
  });

  it("encodes query parameters", async () => {
    const fetcher = scripted(200, {});
    await createClient(() => "k", fetcher).get("/projects/p1/search", { q: "a&b c", limit: 5 });
    expect(fetcher.mock.calls[0]![0]).toBe("/sis/api/v1/projects/p1/search?q=a%26b+c&limit=5");
  });

  it("posts JSON bodies", async () => {
    const fetcher = scripted(201, { id: "p" });
    await createClient(() => "k", fetcher).post("/projects", { name: "n" });
    const init = fetcher.mock.calls[0]![1]!;
    expect(init.method).toBe("POST");
    expect(init.body).toBe('{"name":"n"}');
  });

  it("returns undefined for 204", async () => {
    const fetcher = vi.fn(async () => new Response(null, { status: 204 }));
    expect(await createClient(() => "k", fetcher).delete("/projects/p/documents/d")).toBeUndefined();
  });

  it("refuses to call the API without a key", async () => {
    const fetcher = scripted(200, []);
    await expect(createClient(() => null, fetcher).get("/projects")).rejects.toMatchObject({
      status: 401,
    });
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("error reading", () => {
  it("uses a plain-text detail", () => {
    expect(errorMessage(404, { detail: "Project not found." })).toBe("Project not found.");
  });

  it("uses the message of a structured detail", () => {
    const detail = { reason: "licence_not_open", message: "Not Creative Commons." };
    expect(errorMessage(409, { detail })).toBe("Not Creative Commons.");
  });

  it("lists validation problems with their field", () => {
    const detail = [{ loc: ["body", "name"], msg: "String should have at least 1 character" }];
    expect(errorMessage(422, { detail })).toBe("name: String should have at least 1 character");
  });

  it("falls back to the status when the body says nothing", () => {
    expect(errorMessage(502, null)).toBe("The request failed (HTTP 502).");
  });

  it("explains a proxy failure as the backend being unreachable", () => {
    expect(errorMessage(500, "Internal Server Error")).toMatch(/backend/i);
  });

  it("raises ApiError carrying status and the safety flag", async () => {
    const detail = { message: "Request stopped by the safety policy.", assessment: {} };
    const client = createClient(() => "k", scripted(403, { detail }));
    const error = await client.post("/projects", { name: "x" }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(403);
    expect((error as ApiError).blockedBySafety).toBe(true);
    expect((error as ApiError).message).toBe("Request stopped by the safety policy.");
  });

  it("turns a network failure into an ApiError with status 0", async () => {
    const fetcher = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });
    const error = await createClient(() => "k", fetcher).get("/projects").catch((e: unknown) => e);
    expect((error as ApiError).status).toBe(0);
  });
});
