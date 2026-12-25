import { useState } from "react";
import {
  capitalize, describeRules, dollars, isOpen, isPending, progress, shortDate, timeAgo, type EmailState, type Records,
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
  act: (path: string, method: string, body?: unknown) => void;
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
                    <span>{i.email.source === "demo" && "Demo · "}{i.email.from_name || i.email.from_email}</span>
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
  const orders = records.orders.filter((o) => o.customer_email === email.from_email && o.source === email.source);
  const earlier = thread.filter((m) => m.id < email.id);
  const later = thread.filter((m) => m.id > email.id);
  return (
    <section className="panel" aria-label="Email">
      <div className="scroll">
        <h2 className="subject">{email.subject}</h2>
        <p className="muted small">{email.source === "demo" && "Demo email · "}{email.from_name && `${email.from_name} · `}{email.from_email} · {timeAgo(email.received_at)}</p>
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
        {proposal?.original_reply && (
          <details className="earlier">
            <summary>The agent&apos;s version, before you edited it</summary>
            {proposal.original_refund_cents ? <p className="num">Refund {dollars(proposal.original_refund_cents)}</p> : null}
            <p className="letter">{proposal.original_reply}</p>
          </details>
        )}

        {run && run.status !== "queued" && (
          <>
            <h3>Steps taken</h3>
            <Steps calls={calls} />
            <p className="faint">Rules used: {describeRules(run)}</p>
          </>
        )}
      </div>

      {proposal && isPending(item) && <Review key={proposal.id} item={item} proposal={proposal} busy={busy} act={act} />}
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

/** Approve, edit or reject. On a follow-up to an automatic reply, that reply is judged first. */
function Review({ item, proposal, busy, act }: {
  item: EmailState; proposal: NonNullable<EmailState["proposal"]>; busy: boolean; act: Props["act"];
}) {
  const [step, setStep] = useState<"choose" | "edit" | "reject">("choose");
  const [note, setNote] = useState("");
  const [reply, setReply] = useState(proposal.reply);
  const [amount, setAmount] = useState((proposal.refund_cents / 100).toFixed(2));
  const [earlier, setEarlier] = useState<boolean | null>(null);
  const isRefund = proposal.refund_cents > 0;
  const asks = item.follow_up?.needs_verdict ?? false;
  const off = busy || (asks && earlier === null);
  const cents = Math.round(Number(amount) * 100);
  const validEdit = reply.trim() !== "" && (!isRefund || (cents > 0 && cents <= (item.order?.price_cents ?? 0)));

  const oldAmount = dollars(proposal.refund_cents);
  const staleAmount = isRefund && cents !== proposal.refund_cents && reply.includes(oldAmount);

  const approve = (edit?: { reply: string; refund_cents: number }) =>
    act(`/proposals/${proposal.id}/approve`, "POST", { ...edit, earlier_was_right: earlier });
  const reject = (reason: "agent_mistake" | "business") =>
    act(`/proposals/${proposal.id}/reject`, "POST", { reason, note, earlier_was_right: earlier });
  const back = <button className="ghost-button" disabled={busy} onClick={() => setStep("choose")}>Cancel</button>;

  const verdict = asks && (
    <div className="judge" role="group" aria-label="Was the earlier reply right?">
      <p>The agent&apos;s last reply went out automatically{item.follow_up!.refund_cents > 0 && `, with a ${dollars(item.follow_up!.refund_cents)} refund`}. Was it right?</p>
      <button aria-pressed={earlier === true} disabled={busy} onClick={() => setEarlier(true)}>It was right</button>
      <button aria-pressed={earlier === false} disabled={busy} onClick={() => setEarlier(false)}>Agent mistake</button>
    </div>
  );

  if (step === "edit") {
    return (
      <footer>
        {verdict}
        {isRefund && (
          <label>
            Refund ($), up to {dollars(item.order?.price_cents ?? 0)}
            <input type="number" min="0.01" step="0.01" value={amount} disabled={busy} onChange={(e) => setAmount(e.target.value)} />
          </label>
        )}
        <label>
          Reply to customer
          <textarea rows={10} value={reply} maxLength={20000} autoFocus disabled={busy} onChange={(e) => setReply(e.target.value)} />
        </label>
        {staleAmount && <p className="error" role="alert">The reply still says {oldAmount}.</p>}
        <button className="primary" disabled={off || !validEdit}
          onClick={() => approve({ reply, refund_cents: isRefund ? cents : 0 })}>
          {isRefund ? `Approve ${validEdit ? dollars(cents) : "refund"} with changes` : "Approve with changes"}
        </button>
        {back}
      </footer>
    );
  }
  if (step === "reject") {
    return (
      <footer>
        {verdict}
        <label>
          Note for the agent (optional)
          <input value={note} maxLength={1000} autoFocus disabled={busy} onChange={(e) => setNote(e.target.value)} />
        </label>
        <p className="muted">Why are you rejecting it? A mistake lowers the agent&apos;s score; a business decision doesn&apos;t. Either way it drafts a new reply.</p>
        <button className="danger" disabled={off} onClick={() => reject("agent_mistake")}>Agent mistake</button>
        <button disabled={off} onClick={() => reject("business")}>Business decision</button>
        {back}
      </footer>
    );
  }
  return (
    <footer>
      {verdict}
      <button className="primary" disabled={off} onClick={() => approve()}>
        {isRefund ? `Approve refund ${dollars(proposal.refund_cents)}` : "Approve reply"}
      </button>
      <button disabled={busy} onClick={() => setStep("edit")}>Edit…</button>
      <button disabled={busy} onClick={() => setStep("reject")}>Reject…</button>
    </footer>
  );
}
