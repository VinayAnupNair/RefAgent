import { useState, type FormEvent } from "react";
import { daysSince, dollars, type Limits, type Order } from "./api";

export type RulesForm = { auto: string; max: string; days: string };

export const toForm = (l: Limits): RulesForm => ({
  auto: (l.auto_approve_cents / 100).toFixed(2),
  max: (l.max_refund_cents / 100).toFixed(2),
  days: String(l.refund_window_days),
});

const toLimits = (f: RulesForm, full_autonomy: boolean): Limits => ({
  auto_approve_cents: Math.round(Number(f.auto) * 100),
  max_refund_cents: Math.round(Number(f.max) * 100),
  refund_window_days: Number(f.days),
  full_autonomy,
});

type Props = {
  stored: Limits; // what the backend has now
  form: RulesForm;
  onEdit: (form: RulesForm) => void;
  dirty: boolean;
  orders: Order[];
  busy: boolean;
  save: (limits: Limits, resetForm: boolean) => Promise<void>;
};

export default function Rules({ stored, form, onEdit, dirty, orders, busy, save }: Props) {
  const [confirming, setConfirming] = useState(false);
  const autonomous = stored.full_autonomy;
  const limits = toLimits(form, autonomous);
  const crossed = limits.auto_approve_cents > limits.max_refund_cents;

  function submit(event: FormEvent) {
    event.preventDefault();
    save(limits, true);
  }

  // Applies at once and leaves any unsaved edits to the limits alone.
  async function setAutonomy(on: boolean) {
    await save({ ...stored, full_autonomy: on }, false);
    setConfirming(false);
  }

  const field = (key: keyof RulesForm, label: string, max: string, step: string, off = false) => (
    <label>
      {label}
      <input type="number" min="0" max={max} step={step} required disabled={busy || off}
        value={form[key]} onChange={(e) => onEdit({ ...form, [key]: e.target.value })} />
    </label>
  );

  return (
    <div className="rules-view">
      <section className="panel">
        <form className="scroll" onSubmit={submit}>
          <h2>Refund rules</h2>
          <p className="muted">Changes apply to every email the agent hasn&apos;t started, including queued ones.</p>
          {field("auto", "Approve automatically up to ($)", "1000000", "0.01", autonomous)}
          {field("max", "Reject above ($)", "1000000", "0.01")}
          {field("days", "Days since delivery allowed", "3650", "1")}
          {crossed && <p className="error" role="alert">The automatic limit can&apos;t be higher than the rejection limit.</p>}
          <button className="primary" disabled={busy || !dirty || crossed}>{dirty ? "Save rules" : "Rules saved"}</button>
        </form>
      </section>

      <Preview limits={limits} orders={orders} />

      <section className="panel autonomy">
        <div className="scroll">
          {autonomous ? (
            <>
              <h2><i className="dot red" />Full autonomy is on</h2>
              <p>The agent refunds up to {dollars(stored.max_refund_cents)} and replies to customers without asking you.</p>
              <button className="danger" disabled={busy} onClick={() => setAutonomy(false)}>Turn off full autonomy</button>
            </>
          ) : confirming ? (
            <div role="alert">
              <h2><i className="dot red" />Let the agent act without you?</h2>
              <p>
                Every refund up to {dollars(stored.max_refund_cents)} will be approved, and its reply sent, before you
                see it. The agent can be wrong, or be misled by what a customer writes. Your rejection limit and
                delivery window still apply. This is a demo, so refunds and replies are simulated.
              </p>
              <div className="actions">
                <button className="danger" disabled={busy} onClick={() => setAutonomy(true)}>Turn on full autonomy</button>
                <button disabled={busy} onClick={() => setConfirming(false)}>Cancel</button>
              </div>
            </div>
          ) : (
            <>
              <h2>Full autonomy</h2>
              <p className="muted">Let the agent refund and reply without waiting for you, up to your rejection limit.</p>
              <button className="danger-outline" disabled={busy} onClick={() => setConfirming(true)}>Full autonomy…</button>
            </>
          )}
        </div>
      </section>
    </div>
  );
}

/** Where each sample order would land under the rules on screen, updated while typing. */
function Preview({ limits, orders }: { limits: Limits; orders: Order[] }) {
  const { auto_approve_cents: auto, max_refund_cents: max, refund_window_days: days, full_autonomy } = limits;
  const lane = (o: Order) => {
    if (o.price_cents > max || daysSince(o.delivered_on) > days) return "reject";
    return full_autonomy || o.price_cents <= auto ? "auto" : "ask";
  };
  const lanes = [
    { key: "auto", tone: "green", title: "Automatic", range: `Up to ${dollars(full_autonomy ? max : auto)}` },
    { key: "ask", tone: "amber", title: "Needs approval",
      range: full_autonomy || auto >= max ? "Nothing waits for you" : `Over ${dollars(auto)}, up to ${dollars(max)}` },
    { key: "reject", tone: "gray", title: "Rejected", range: `Over ${dollars(max)}, or after ${days} days` },
  ];
  const open = orders.filter((o) => o.status === "delivered");

  return (
    <section className="panel preview">
      <div className="scroll">
        <h2>What these rules would do</h2>
        <p className="muted">
          Each order not yet refunded, if its customer asked for the full price back. The agent also checks that
          the item is defective.
        </p>
        <div className="lanes">
          {lanes.map(({ key, tone, title, range }) => (
            <div key={key} className="lane">
              <h4><i className={`dot ${tone}`} />{title}</h4>
              <p className="muted small">{range}</p>
              {open.filter((o) => lane(o) === key).map((o) => (
                <div className="chip" key={o.id}>
                  <span className="line"><span>{o.item}</span><span className="num">{dollars(o.price_cents)}</span></span>
                  <span className="muted small">{daysSince(o.delivered_on)} days ago</span>
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
