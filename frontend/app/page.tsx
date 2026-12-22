"use client";

import { useEffect, useState } from "react";
import { describeRules, dollars, request, type Limits } from "./api";
import Records from "./records";
import Rules from "./rules";

type EmailState = {
  email: { id: number; from_email: string; subject: string; body: string };
  run: (Limits & { status: "queued" | "running" | "completed" | "failed"; summary: string | null }) | null;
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

const POLL_MS = 1500;

const isOpen = ({ run }: EmailState) => run?.status === "queued" || run?.status === "running";

/** Label and badge colour for an email's place in the queue. */
function progress({ run, proposal }: EmailState): [string, string] {
  if (proposal?.status === "pending") return ["Needs approval", "pending"];
  if (proposal) return [proposal.approved_by === "auto" ? "Refunded automatically" : "Refunded by you", "approved"];
  if (!run) return ["New", "neutral"];
  return ({
    queued: ["Queued", "neutral"],
    running: ["Agent is working…", "working"],
    completed: ["No refund", "neutral"],
    failed: ["Failed", "failed"],
  } as Record<string, [string, string]>)[run.status];
}

export default function Home() {
  const [items, setItems] = useState<EmailState[] | null>(null);
  const [selectedId, setSelectedId] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState<"review" | "data">("review");
  const [rulesReady, setRulesReady] = useState(false);

  async function send(path: string, method?: string) {
    setBusy(true);
    setError("");
    try {
      setItems(await request<EmailState[]>(path, method));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    send("/emails");
  }, []);

  // Follow the queue while it's moving. Paused during a click's own request, so an
  // older poll can't overwrite its result.
  const active = items?.some(isOpen) ?? false;
  useEffect(() => {
    if (!active || busy) return;
    let current = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await request<EmailState[]>("/emails");
        if (current) {
          setItems(next);
          setError("");
        }
      } catch (e) {
        if (current) setError((e as Error).message);
      }
      if (current) timer = setTimeout(poll, POLL_MS);
    }
    timer = setTimeout(poll, POLL_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [active, busy]);

  if (!items) {
    return (
      <main>
        <h1>Support agent</h1>
        {error ? <p className="error" role="alert">{error}</p> : <p className="muted">Loading…</p>}
      </main>
    );
  }

  const count = (test: (item: EmailState) => boolean) => items.filter(test).length;
  const todo = count(({ run }) => !run || run.status === "failed");
  const queued = count(({ run }) => run?.status === "queued");
  const selected = items.find((item) => item.email.id === selectedId) ?? items[0];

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
          <h2>Queue</h2>
          <p className="muted" role="status">
            {todo} to do, {count(isOpen)} in progress, {count((i) => i.proposal?.status === "pending")} need
            approval, {count((i) => i.proposal?.status === "approved")} refunded
          </p>
          <ul className="queue">
            {items.map((item) => {
              const [label, style] = progress(item);
              return (
                <li key={item.email.id}>
                  <button aria-pressed={item === selected} onClick={() => setSelectedId(item.email.id)}>
                    <span>
                      <strong>{item.email.subject}</strong>
                      <br />
                      <span className="muted">{item.email.from_email}</span>
                    </span>
                    <span className="outcome">
                      {item.proposal && dollars(item.proposal.refund_cents)}
                      <span className={`badge ${style}`}>{label}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="actions">
            {todo > 0 && (
              <button disabled={busy || !rulesReady} onClick={() => send("/queue", "POST")}>
                {rulesReady ? `Run all (${todo})` : "Save the rules to run"}
              </button>
            )}
            {queued > 0 && (
              <button className="outline" disabled={busy} onClick={() => send("/queue", "DELETE")}>
                Stop queue ({queued} waiting)
              </button>
            )}
          </div>
        </section>

        {selected && (
          <Detail item={selected} busy={busy} rulesReady={rulesReady} send={send} />
        )}
      </div>
    </main>
  );
}

function Detail({ item, busy, rulesReady, send }: {
  item: EmailState;
  busy: boolean;
  rulesReady: boolean;
  send: (path: string, method?: string) => void;
}) {
  const { email, run, proposal, order } = item;
  const [label, style] = progress(item);

  return (
    <>
      <section>
        <h2>{email.subject}</h2>
        <p className="muted">From {email.from_email}</p>
        <p className="text spaced">{email.body}</p>
        {!proposal && !isOpen(item) && (
          <button disabled={busy || !rulesReady} onClick={() => send(`/emails/${email.id}/run`, "POST")}>
            {!rulesReady ? "Save the rules to run" : run ? "Run again" : "Run this email"}
          </button>
        )}
      </section>

      {!proposal && (run?.status === "completed" || run?.status === "failed") && (
        <section>
          <h2>{run.status === "failed" ? "Run failed" : "No refund proposed"}</h2>
          <p className="muted">Rules for this run: {describeRules(run)}</p>
          <p className="text spaced">{run.summary}</p>
        </section>
      )}

      {proposal && order && (
        <section>
          <div className="row">
            <h2>{proposal.status === "pending" ? "Proposed refund" : "Refund"}</h2>
            <span className={`badge ${style}`}>{label}</span>
          </div>
          <p className="amount">{dollars(proposal.refund_cents)}</p>
          <p className="muted">
            Order #{order.id}, {order.item}, paid {dollars(order.price_cents)}. Order status: {order.status}
          </p>
          {run && <p className="muted">Rules for this run: {describeRules(run)}</p>}
          <h3>Agent&apos;s reason</h3>
          <p>{proposal.reason}</p>
          <h3>Reply to customer</h3>
          <p className="text">{proposal.reply}</p>
          {proposal.status === "pending" ? (
            <button disabled={busy} onClick={() => send(`/proposals/${proposal.id}/approve`, "POST")}>
              Approve {dollars(proposal.refund_cents)} refund and reply
            </button>
          ) : (
            <p className="muted spaced">Refund and reply simulated. No money moved and no email was sent.</p>
          )}
        </section>
      )}
    </>
  );
}
