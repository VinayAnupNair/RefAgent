import { useState, type FormEvent } from "react";
import {
  daysSince, dollars, shortDollars, timeAgo, type DemoStatus, type GmailStatus, type Mailbox, type Order,
  type ScoreEvent, type Trust,
} from "./api";

type Props = {
  days: string; // the refund window as typed
  onEdit: (days: string) => void;
  dirty: boolean;
  save: () => Promise<void>;
  orders: Order[];
  trust: Record<Mailbox, Trust>;
  demo: DemoStatus;
  gmail: GmailStatus;
  busy: boolean;
  act: (path: string, method: string, body?: unknown) => void;
  openEmail: (id: number) => void;
};

/** What the agent may do alone and why, and where its mail comes from. */
export default function Rules({ days, onEdit, dirty, save, orders, trust, demo, gmail, busy, act, openEmail }: Props) {
  const [picked, setPicked] = useState<Mailbox>(gmail.enabled ? "gmail" : "demo");
  const mailbox = gmail.enabled ? picked : "demo";

  function submit(event: FormEvent) {
    event.preventDefault();
    save();
  }

  return (
    <div className="rules-view">
      <section className="panel">
        <div className="scroll">
          <form onSubmit={submit}>
            <h2>Refund rules</h2>
            <p className="muted">
              No refund can be more than the price paid, and each order is refunded once. Changes apply to every email
              the agent hasn&apos;t started.
            </p>
            <label>
              Days since delivery allowed
              <input type="number" min="0" max="3650" step="1" required disabled={busy} value={days}
                onChange={(e) => onEdit(e.target.value)} />
            </label>
            <button className="primary" disabled={busy || !dirty}>{dirty ? "Save rules" : "Rules saved"}</button>
          </form>
          <Demo demo={demo} busy={busy} act={act} />
          <div className="block">
            <h2><i className={`dot ${!gmail.enabled ? "gray" : gmail.connected ? "green" : "red"}`} />Gmail</h2>
            <p className="muted">
              {!gmail.enabled ? "Off. Nothing is read from or sent to Gmail. Your sign-in is kept."
                : gmail.connected ? `Connected to ${gmail.support_email}. Replies there are real emails.`
                : gmail.problem}
            </p>
            <div className="actions">
              <button disabled={busy} onClick={() => act("/gmail", "PUT", { enabled: !gmail.enabled })}>
                {gmail.enabled ? "Turn off Gmail" : "Turn on Gmail"}
              </button>
            </div>
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="scroll">
          {gmail.enabled && (
            <div className="tabs" role="group" aria-label="Mailbox">
              {(["gmail", "demo"] as const).map((m) => (
                <button key={m} aria-pressed={mailbox === m} onClick={() => setPicked(m)}>{m === "gmail" ? "Gmail" : "Demo"}</button>
              ))}
            </div>
          )}
          <TrustScore key={mailbox} mailbox={mailbox} trust={trust[mailbox]} demo={demo} busy={busy} act={act} openEmail={openEmail} />
          <Preview limit={trust[mailbox].limit_cents} days={Number(days)} orders={orders.filter((o) => o.source === mailbox)} />
        </div>
      </section>
    </div>
  );
}

function Demo({ demo, busy, act }: Pick<Props, "demo" | "busy" | "act">) {
  const [confirming, setConfirming] = useState(false);
  const left = demo.total - demo.sent;
  const send = (count: number | null) => act("/demo/send", "POST", { count });

  return (
    <div className="block">
      <h2>Demo mailbox</h2>
      <p className="muted">
        <span className="num">{demo.sent} of {demo.total}</span> emails sent. The emails are made up, but the agent answers
        them for real, so each one uses your Claude API credit.
      </p>
      {confirming ? (
        <>
          <p>Delete all demo emails, runs and decisions, and set the demo score back to 50?</p>
          <div className="actions">
            <button className="danger" disabled={busy} onClick={() => { act("/demo/reset", "POST"); setConfirming(false); }}>Reset demo</button>
            <button className="ghost-button" disabled={busy} onClick={() => setConfirming(false)}>Cancel</button>
          </div>
        </>
      ) : (
        <div className="actions">
          <button disabled={busy || left === 0} onClick={() => send(10)}>Send 10</button>
          <button disabled={busy || left === 0} onClick={() => send(null)}>Send all{left > 0 && ` (${left})`}</button>
          <button className="danger-outline" disabled={busy} onClick={() => setConfirming(true)}>Reset demo…</button>
        </div>
      )}
    </div>
  );
}

const KINDS: Record<string, string> = {
  approved: "Approved", edited_wording: "You edited the wording", edited_amount: "You changed the amount",
  mistake: "Agent mistake", business: "Rejected for a business reason", earlier_right: "Earlier reply was right",
  reset: "Score reset",
};
const describeEvent = (e: ScoreEvent) =>
  e.kind === "mistake" && e.basis === "follow_up" ? "Earlier automatic reply was a mistake" : KINDS[e.kind] ?? e.kind;
const signed = (points: number) => (points > 0 ? `+${points}` : points < 0 ? `−${-points}` : "0");

/** The score, what it allows, and the decisions behind it. */
function TrustScore({ mailbox, trust, demo, busy, act, openEmail }: {
  mailbox: Mailbox; trust: Trust; demo: DemoStatus; busy: boolean; act: Props["act"]; openEmail: Props["openEmail"];
}) {
  const { score, limit_cents, replies_automatic, reply_score, events, agent_version } = trust;
  return (
    <>
      <div className="line">
        <h2>Trust score{mailbox === "demo" && <span className="muted"> · Demo</span>}</h2>
        <button className="ghost-button" disabled={busy || score === 50}
          onClick={() => act("/trust/reset", "POST", { source: mailbox })}>Reset to 50</button>
      </div>
      <p className="muted">
        One point lets the agent refund one dollar without asking. Your decisions move it, and there is no upper limit.
        A changed model or prompt starts again at 50.
      </p>
      <dl className="stats">
        <div><dt>Score</dt><dd className="num">{score}</dd></div>
        <div><dt>Refunds automatically</dt><dd className="num">up to {shortDollars(limit_cents)}</dd></div>
        <div><dt>Other replies</dt><dd>{replies_automatic ? "Automatic" : `Reviewed until ${reply_score}`}</dd></div>
        {mailbox === "demo" && (
          <div>
            <dt>First answer as expected</dt>
            <dd className="num">{demo.judged > 0 ? `${demo.matched} of ${demo.judged}` : "No answers yet"}</dd>
          </div>
        )}
      </dl>
      <h3>Recent changes</h3>
      {events.length === 0 && <p className="muted">None yet. Approve, edit or reject a proposal to move the score.</p>}
      {events.length > 0 && (
        <ul className="events">
          {events.map((e) => (
            <li key={e.id} className="line">
              <span className={`num points ${e.points < 0 ? "error" : "muted"}`}>{signed(e.points)}</span>
              <span className="what">
                {describeEvent(e)}
                {e.email_id !== null && <>: <button className="link" onClick={() => openEmail(e.email_id!)}>{e.subject}</button></>}
              </span>
              <span className="num muted small">{timeAgo(e.created_at)}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="faint">Agent version <span className="mono">{agent_version}</span></p>
    </>
  );
}

/** Where each order would land at the current score, updated while the window is typed. */
function Preview({ limit, days, orders }: { limit: number; days: number; orders: Order[] }) {
  const lane = (o: Order) =>
    daysSince(o.delivered_on) > days ? "reject" : o.price_cents <= limit ? "auto" : "ask";
  const lanes = [
    { key: "auto", tone: "green", title: "Automatic", range: `Up to ${shortDollars(limit)}` },
    { key: "ask", tone: "amber", title: "Needs approval", range: `Over ${shortDollars(limit)}` },
    { key: "reject", tone: "gray", title: "Declined", range: `More than ${days} days after delivery` },
  ];
  const open = orders.filter((o) => o.status === "delivered");

  return (
    <details className="preview">
      <summary>
        What this means for the {open.length} orders not yet refunded
      </summary>
      <p className="muted">
        If each customer reported a defect and asked for the full price back. An automatic refund also has to pass the
        second check.
      </p>
      <div className="lanes">
        {lanes.map(({ key, tone, title, range }) => {
          const inLane = open.filter((o) => lane(o) === key);
          return (
            <div key={key} className="lane">
              <h4><i className={`dot ${tone}`} />{title} <span className="num muted">{inLane.length}</span></h4>
              <p className="muted small">{range}</p>
              {inLane.map((o) => (
                <div className="chip" key={o.id}>
                  <span className="line"><span>{o.item}</span><span className="num">{dollars(o.price_cents)}</span></span>
                  <span className="muted small">{daysSince(o.delivered_on)} days ago</span>
                </div>
              ))}
            </div>
          );
        })}
      </div>
    </details>
  );
}
