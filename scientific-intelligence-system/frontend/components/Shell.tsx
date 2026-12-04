"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";

import { ApiError, api, session } from "@/lib/api";

/** Frame of every page. Until an API key has been accepted, it shows only the key form:
 *  the backend refuses unauthenticated requests, so nothing else could load anyway. */
export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [state, setState] = useState<"checking" | "locked" | "open">("checking");
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setState(session.get() ? "open" : "locked");
  }, []);

  async function unlock(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    session.set(draft.trim());
    try {
      await api.get("/system/capabilities");
      setDraft("");
      setState("open");
    } catch (caught) {
      session.clear();
      const failure = caught as ApiError;
      setError(failure.status === 401 ? "The API did not accept this key." : failure.message);
    } finally {
      setBusy(false);
    }
  }

  function lock() {
    session.clear();
    setState("locked");
  }

  const links = [
    { href: "/", label: "Projects", current: pathname === "/" || pathname.startsWith("/projects") },
    { href: "/rheology", label: "Rheology", current: pathname === "/rheology" },
    { href: "/prediction", label: "Prediction", current: pathname === "/prediction" },
    { href: "/simulation", label: "Simulation", current: pathname === "/simulation" },
    { href: "/system", label: "What works", current: pathname === "/system" },
  ];

  return (
    <>
      <header className="topbar">
        <Link href="/" className="brand">
          Scientific Intelligence System
        </Link>
        <nav aria-label="Main">
          {state === "open" &&
            links.map((link) => (
              <Link key={link.href} href={link.href} aria-current={link.current ? "page" : undefined}>
                {link.label}
              </Link>
            ))}
        </nav>
        {state === "open" && (
          <button type="button" className="linkish" onClick={lock}>
            Forget API key
          </button>
        )}
      </header>
      <main>
        {state === "open" && children}
        {state === "locked" && (
          <form onSubmit={unlock} className="stack measure">
            <h1>Enter your API key</h1>
            <p className="muted">
              The key is kept in this browser tab only and is forgotten when you close it. Keys are
              issued by whoever runs the SIS server (the SIS_API_KEYS setting).
            </p>
            <div>
              <label htmlFor="api-key">API key</label>
              <input
                id="api-key"
                type="password"
                autoComplete="off"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                required
              />
            </div>
            {error && (
              <p className="notice stop" role="alert">
                {error}
              </p>
            )}
            <button className="button" disabled={busy || !draft.trim()}>
              {busy ? "Checking…" : "Open my projects"}
            </button>
          </form>
        )}
      </main>
    </>
  );
}
