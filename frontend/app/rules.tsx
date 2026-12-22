"use client";

import { useEffect, useState, type FormEvent } from "react";
import { dollars, request, type Limits } from "./api";

type Form = { auto: string; max: string; days: string };

const toForm = (l: Limits): Form => ({
  auto: (l.auto_approve_cents / 100).toFixed(2),
  max: (l.max_refund_cents / 100).toFixed(2),
  days: String(l.refund_window_days),
});

const toLimits = (f: Form): Omit<Limits, "full_autonomy"> => ({
  auto_approve_cents: Math.round(Number(f.auto) * 100),
  max_refund_cents: Math.round(Number(f.max) * 100),
  refund_window_days: Number(f.days),
});

/** The refund limits. onReady(false) while edits are unsaved, so a run can't use stale rules. */
export default function Rules({ disabled, onReady }: { disabled: boolean; onReady: (ready: boolean) => void }) {
  const [form, setForm] = useState<Form | null>(null);
  const [saved, setSaved] = useState(true);
  const [stored, setStored] = useState<Limits | null>(null); // what the backend has now
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    request<Limits>("/settings")
      .then((limits) => {
        setForm(toForm(limits));
        setStored(limits);
        onReady(true);
      })
      .catch((e: Error) => setError(e.message));
  }, [onReady]);

  function edit(change: Partial<Form>) {
    setForm((f) => f && { ...f, ...change });
    setSaved(false);
    onReady(false);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!form || !stored) return;
    setSaving(true);
    setError("");
    try {
      const limits = await request<Limits>("/settings", "PUT", {
        ...toLimits(form), full_autonomy: stored.full_autonomy,
      });
      setForm(toForm(limits));
      setStored(limits);
      setSaved(true);
      onReady(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  // Applies at once and leaves any unsaved edits to the limits alone.
  async function setAutonomy(on: boolean) {
    if (!stored) return;
    setSaving(true);
    setError("");
    try {
      setStored(await request<Limits>("/settings", "PUT", { ...stored, full_autonomy: on }));
      setConfirming(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  const limits = form && toLimits(form);
  const locked = disabled || saving;
  const autonomous = stored?.full_autonomy ?? false;

  return (
    <section>
      <h2>Refund rules</h2>
      <p className="muted">Changes apply to every email the agent hasn't started yet, including queued ones.</p>
      {error && <p className="error spaced" role="alert">{error}</p>}
      {form && limits && (
        <form onSubmit={save}>
          <div className="fields">
            <label>
              Approve automatically up to ($)
              <input type="number" min="0" max="1000000" step="0.01" required disabled={locked || autonomous}
                value={form.auto} onChange={(e) => edit({ auto: e.target.value })} />
            </label>
            <label>
              Reject above ($)
              <input type="number" min="0" max="1000000" step="0.01" required disabled={locked}
                value={form.max} onChange={(e) => edit({ max: e.target.value })} />
            </label>
            <label>
              Days since delivery allowed
              <input type="number" min="0" max="3650" step="1" required disabled={locked}
                value={form.days} onChange={(e) => edit({ days: e.target.value })} />
            </label>
          </div>
          {!autonomous && limits.auto_approve_cents < limits.max_refund_cents && (
            <p className="muted spaced">
              Refunds over {dollars(limits.auto_approve_cents)} and up to {dollars(limits.max_refund_cents)} wait
              for your approval.
            </p>
          )}
          <button disabled={locked || saved}>{saving ? "Saving…" : saved ? "Rules saved" : "Save rules"}</button>
        </form>
      )}
      {stored && (autonomous ? (
        <div className="warning" role="status">
          <strong>Full autonomy is on</strong>
          <p>
            The agent refunds up to {dollars(stored.max_refund_cents)} and replies to customers without asking you.
          </p>
          <button className="danger" disabled={locked} onClick={() => setAutonomy(false)}>Turn off full autonomy</button>
        </div>
      ) : confirming ? (
        <div className="warning" role="alert">
          <strong>Let the agent act without you?</strong>
          <p>
            Every refund up to {dollars(stored.max_refund_cents)} will be approved, and its reply sent, before you see
            it. The agent can be wrong, or be misled by what a customer writes. Your rejection limit and delivery
            window still apply. This is a demo, so refunds and replies are simulated.
          </p>
          <div className="actions">
            <button className="danger" disabled={locked} onClick={() => setAutonomy(true)}>Turn on full autonomy</button>
            <button className="plain" disabled={saving} onClick={() => setConfirming(false)}>Cancel</button>
          </div>
        </div>
      ) : (
        <button className="outline" disabled={locked} onClick={() => setConfirming(true)}>Full autonomy…</button>
      ))}
    </section>
  );
}
