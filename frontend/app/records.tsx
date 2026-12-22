"use client";

import { useEffect, useState } from "react";
import { describeRules, dollars, request, type Limits } from "./api";

type Records = {
  orders: {
    id: string; customer_name: string; customer_email: string; item: string;
    price_cents: number; delivered_on: string; status: string; refunded_cents: number;
  }[];
  emails: { id: number; from_email: string; subject: string; body: string }[];
  runs: (Limits & {
    id: number; email_id: number; status: string; summary: string | null; created_at: string;
    tool_calls: {
      id: number; tool_name: string; reason: string; input: unknown; result: unknown; is_error: number;
    }[];
  })[];
};

/** Read-only view of the database, to check the agent's decision against the stored facts. */
export default function Records() {
  const [records, setRecords] = useState<Records | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    request<Records>("/records").then(setRecords).catch((e: Error) => setError(e.message));
  }, []);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!records) return <p className="muted">Loading…</p>;

  return (
    <>
      <section>
        <h2>Orders</h2>
        <p className="muted">Sample data, read straight from the database.</p>
        <div className="scroll">
          <table>
            <thead>
              <tr><th>Order</th><th>Customer</th><th>Item</th><th>Paid</th><th>Delivered</th><th>Status</th><th>Refunded</th></tr>
            </thead>
            <tbody>
              {records.orders.map((o) => (
                <tr key={o.id}>
                  <td>#{o.id}</td>
                  <td>{o.customer_name}<br /><span className="muted">{o.customer_email}</span></td>
                  <td>{o.item}</td>
                  <td>{dollars(o.price_cents)}</td>
                  <td>{o.delivered_on}</td>
                  <td>{o.status}</td>
                  <td>{dollars(o.refunded_cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <h2>Emails</h2>
        {records.emails.map((e) => (
          <details key={e.id}>
            <summary>#{e.id} {e.subject} <span className="muted">from {e.from_email}</span></summary>
            <p className="text spaced">{e.body}</p>
          </details>
        ))}
      </section>

      <section>
        <h2>Agent runs</h2>
        <p className="muted">Every step the agent took, with the data it was given.</p>
        {records.runs.length === 0 && <p className="spaced">No runs yet.</p>}
        {records.runs.map((run) => (
          <div key={run.id}>
            <h3>Run {run.id}, email #{run.email_id}, {run.status}, {run.created_at} UTC</h3>
            {run.status !== "queued" && <p>Rules used: {describeRules(run)}</p>}
            {run.tool_calls.map((call) => (
              <details key={call.id}>
                <summary><code>{call.tool_name}</code>{call.is_error ? " (failed)" : ""}: {call.reason}</summary>
                <h3>Agent sent</h3>
                <pre>{JSON.stringify(call.input, null, 2)}</pre>
                <h3>Agent got back</h3>
                <pre>{JSON.stringify(call.result, null, 2)}</pre>
              </details>
            ))}
            {run.summary && <p className="text spaced">Outcome: {run.summary}</p>}
          </div>
        ))}
      </section>
    </>
  );
}
