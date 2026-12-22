"use client";

import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const EMAIL_ID = 1; // Milestone 1 has a single seeded email.

type EmailState = {
  email: { from_email: string; subject: string; body: string };
  run: { status: "running" | "completed" | "failed"; summary: string | null } | null;
  proposal: {
    id: number;
    refund_cents: number;
    reply: string;
    reason: string;
    status: "pending" | "approved";
  } | null;
  order: { id: string; item: string; price_cents: number; status: string } | null;
};

const dollars = (cents: number) => `$${(cents / 100).toFixed(2)}`;

async function request(path: string, method = "GET"): Promise<EmailState> {
  let response: Response;
  try {
    response = await fetch(API + path, { method });
  } catch {
    throw new Error(`Can't reach the backend at ${API}. Is it running?`);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.detail ?? `Request failed (${response.status})`);
  return data;
}

export default function Home() {
  const [state, setState] = useState<EmailState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(path: string, method?: string) {
    setBusy(true);
    setError("");
    try {
      setState(await request(path, method));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    send(`/emails/${EMAIL_ID}`);
  }, []);

  if (!state) {
    return (
      <main>
        <h1>Support agent</h1>
        {error ? <p className="error" role="alert">{error}</p> : <p className="muted">Loading…</p>}
      </main>
    );
  }

  const { email, run, proposal, order } = state;

  return (
    <main>
      <h1>Support agent</h1>
      {error && <p className="error" role="alert">{error}</p>}

      <section>
        <h2>{email.subject}</h2>
        <p className="muted">From {email.from_email}</p>
        <p className="text spaced">{email.body}</p>
        {!proposal && (
          <button disabled={busy} onClick={() => send(`/emails/${EMAIL_ID}/run`, "POST")}>
            {busy ? "Agent is working…" : "Run agent"}
          </button>
        )}
      </section>

      {!proposal && run?.status === "completed" && (
        <section>
          <h2>No refund proposed</h2>
          <p className="text spaced">{run.summary}</p>
        </section>
      )}

      {proposal && order && (
        <section>
          <div className="row">
            <h2>Proposed refund</h2>
            <span className={`badge ${proposal.status}`}>
              {proposal.status === "pending" ? "Waiting for approval" : "Approved"}
            </span>
          </div>
          <p className="amount">{dollars(proposal.refund_cents)}</p>
          <p className="muted">
            Order #{order.id}, {order.item}, paid {dollars(order.price_cents)}. Order status: {order.status}
          </p>
          <h3>Agent&apos;s reason</h3>
          <p>{proposal.reason}</p>
          <h3>Reply to customer</h3>
          <p className="text">{proposal.reply}</p>
          {proposal.status === "pending" ? (
            <button disabled={busy} onClick={() => send(`/proposals/${proposal.id}/approve`, "POST")}>
              {busy ? "Approving…" : `Approve ${dollars(proposal.refund_cents)} refund and reply`}
            </button>
          ) : (
            <p className="muted spaced">Refund and reply simulated. No money moved and no email was sent.</p>
          )}
        </section>
      )}
    </main>
  );
}
