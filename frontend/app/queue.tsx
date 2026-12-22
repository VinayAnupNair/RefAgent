import { useState } from "react";
import {
  capitalize, describeRules, dollars, isOpen, progress, shortDate, timeAgo, type EmailState, type Records,
} from "./api";
import Prose from "./prose";
import Status from "./status";
import Steps from "./steps";
import { getVerdict } from "./verdict";

type Props = {
  items: EmailState[];
  records: Records;
  selectedId: number | null;
  onSelect: (id: number) => void;
  busy: boolean;
  canRun: boolean;
  act: (path: string, method: string) => void;
};

/** Three columns: the emails, the one selected, and what the agent decided about it. */
export default function Queue({ items, records, selectedId, onSelect, busy, canRun, act }: Props) {
  const item = items.find((i) => i.email.id === selectedId) ?? items[0];
  if (!item) return <div className="panel empty">No emails here right now.</div>;

  return (
    <div className="queue-view">
      <section className="panel" aria-label="Emails">
        <ul className="list">
          {items.map((i) => {
            const [label, tone] = progress(i);
            return (
              <li key={i.email.id}>
                <button aria-pressed={i === item} onClick={() => onSelect(i.email.id)}>
                  <span className="line">
                    <strong>{i.email.subject}</strong>
                    <span className="num muted">
                      {i.proposal && i.proposal.refund_cents > 0 ? dollars(i.proposal.refund_cents) : timeAgo(i.email.received_at)}
                    </span>
                  </span>
                  <span className="line muted">
                    <span>{i.email.from_name || i.email.from_email}</span>
                    <Status label={label} tone={tone} />
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </section>
      <Message key={`email-${item.email.id}`} item={item} records={records} />
      <Decision key={item.email.id} item={item} records={records} busy={busy} canRun={canRun} act={act} />
    </div>
  );
}

function Message({ item: { email, thread }, records }: { item: EmailState; records: Records }) {
  const orders = records.orders.filter((o) => o.customer_email === email.from_email);
  const earlier = thread.filter((m) => m.id < email.id);
  const later = thread.filter((m) => m.id > email.id);
  return (
    <section className="panel" aria-label="Email">
      <div className="scroll">
        <h2 className="subject">{email.subject}</h2>
        <p className="muted small">{email.from_name && `${email.from_name} · `}{email.from_email} · {timeAgo(email.received_at)}</p>
        <Thread title="Earlier in this conversation" messages={earlier} />
        <p className="letter">{email.body}</p>
        <Thread title="Later in this conversation" messages={later} />
        <h3>This customer&apos;s orders</h3>
        {orders.length === 0 && <p className="muted">No orders belong to this address.</p>}
        {orders.map((o) => (
          <div className="order" key={o.id}>
            <p><span className="mono">Order #{o.id}</span> <span className="muted">·</span> {o.item}</p>
            <dl>
              <div><dt>Paid</dt><dd className="num">{dollars(o.price_cents)}</dd></div>
              <div><dt>Delivered</dt><dd className="num">{shortDate(o.delivered_on)}</dd></div>
              <div><dt>Status</dt><dd>{capitalize(o.status)}</dd></div>
            </dl>
          </div>
        ))}
      </div>
    </section>
  );
}

function Thread({ title, messages }: { title: string; messages: EmailState["thread"] }) {
  if (messages.length === 0) return null;
  return (
    <>
      <h3>{title}</h3>
      {messages.map((m) => (
        <details className="earlier" key={m.id}>
          <summary>{m.direction === "out" ? "Support Team" : m.from_name || m.from_email} <span className="muted">· {timeAgo(m.received_at)}</span></summary>
          <p className="letter">{m.body}</p>
        </details>
      ))}
    </>
  );
}

function Decision({ item, records, busy, canRun, act }: Omit<Props, "items" | "selectedId" | "onSelect"> & { item: EmailState }) {
  const [showFull, setShowFull] = useState(false);
  const { email, run, proposal } = item;
  const [label, tone] = progress(item);
  const calls = records.runs.find((r) => r.id === run?.id)?.tool_calls ?? [];
  const verdict = getVerdict(item, calls);
  const declined = !proposal && run?.status === "completed" && run.summary;

  return (
    <section className="panel" aria-label="Agent decision">
      <div className="panel-head">
        <h2>Agent decision</h2>
        <Status label={label} tone={tone} />
      </div>
      <div className="scroll">
        <p className="verdict num">{verdict.title}</p>
        <p className="muted">{verdict.reason}</p>

        {verdict.details.length > 0 && (
          <dl className="details">
            {verdict.details.map(({ label, value }) => (
              <div key={label}><dt>{label}</dt><dd className={proposal ? undefined : "clamp"}>{value}</dd></div>
            ))}
          </dl>
        )}
        {declined && (
          <>
            <button className="link" aria-expanded={showFull} onClick={() => setShowFull(!showFull)}>
              {showFull ? "Hide full reasoning" : "Show full reasoning"}
            </button>
            {showFull && <Prose text={run.summary!} />}
          </>
        )}

        {verdict.next && <div className="callout"><h3>Next step</h3><p>{verdict.next}</p></div>}

        {proposal && <><h3>Reply to customer</h3><p className="reply">{proposal.reply}</p></>}

        {run && run.status !== "queued" && (
          <>
            <h3>Steps taken</h3>
            <Steps calls={calls} />
            <p className="faint">Rules used: {describeRules(run)}</p>
          </>
        )}
      </div>

      {proposal?.status === "pending" && (
        <footer>
          <button className="primary" disabled={busy} onClick={() => act(`/proposals/${proposal.id}/approve`, "POST")}>
            {proposal.refund_cents > 0 ? `Approve refund ${dollars(proposal.refund_cents)}` : "Approve reply"}
          </button>
          {/* The backend has no edit or reject endpoint yet. */}
          <button className="ghost-button" disabled title="Not available yet">Edit</button>
          <button className="ghost-button" disabled title="Not available yet">Reject</button>
        </footer>
      )}
      {proposal?.reply_status === "failed" && (
        <footer>
          <button disabled={busy} onClick={() => act(`/proposals/${proposal.id}/resend`, "POST")}>Send reply again</button>
        </footer>
      )}
      {!proposal && !isOpen(item) && (
        <footer>
          <button className="ghost-button" disabled={busy || !canRun} onClick={() => act(`/emails/${email.id}/run`, "POST")}>
            {run ? "Run again" : "Run this email"}
          </button>
        </footer>
      )}
    </section>
  );
}
