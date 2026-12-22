"use client";

import { useEffect, useState } from "react";
import { describeRules, dollars, request, type Limits } from "./api";
import Records from "./records";
import Rules from "./rules";

const EMAIL_ID = 1; // Milestone 1 has a single seeded email.

type EmailState = {
  email: { from_email: string; subject: string; body: string };
  run: (Limits & { status: "running" | "completed" | "failed"; summary: string | null }) | null;
  proposal: {
    id: number;
    refund_cents: number;
    reply: string;
    reason: string;
    status: "pending" | "approved";
    approved_by: "auto" | "human" | null;
  } | null;
  order: { id: string; item: string; price_cents: number; status: string } | null;
};

export default function Home() {
  const [state, setState] = useState<EmailState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState<"review" | "data">("review");
  const [rulesReady, setRulesReady] = useState(false);

  async function send(path: string, method?: string) {
    setBusy(true);
    setError("");
    try {
      setState(await request<EmailState>(path, method));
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
      <nav>
        <button aria-pressed={view === "review"} onClick={() => setView("review")}>Review</button>
        <button aria-pressed={view === "data"} onClick={() => setView("data")}>Data</button>
      </nav>
      {error && <p className="error" role="alert">{error}</p>}

      {view === "data" && <Records />}

      {/* Hidden rather than removed, so unsaved rule edits survive a look at the data. */}
      <div hidden={view !== "review"}>
      <Rules disabled={busy} onReady={setRulesReady} />

      <section>
        <h2>{email.subject}</h2>
        <p className="muted">From {email.from_email}</p>
        <p className="text spaced">{email.body}</p>
        {!proposal && (
          <button disabled={busy || !rulesReady} onClick={() => send(`/emails/${EMAIL_ID}/run`, "POST")}>
            {busy ? "Agent is working…" : rulesReady ? "Run agent" : "Save the rules to run"}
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
            <h2>{proposal.status === "pending" ? "Proposed refund" : "Refund"}</h2>
            <span className={`badge ${proposal.status}`}>
              {proposal.status === "pending" ? "Waiting for approval"
                : proposal.approved_by === "auto" ? "Approved automatically" : "Approved by you"}
            </span>
          </div>
          <p className="amount">{dollars(proposal.refund_cents)}</p>
          <p className="muted">
            Order #{order.id}, {order.item}, paid {dollars(order.price_cents)}. Order status: {order.status}
          </p>
          {run && (
            <p className="muted">
              Rules for this run: {describeRules(run)}
            </p>
          )}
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
      </div>
    </main>
  );
}
