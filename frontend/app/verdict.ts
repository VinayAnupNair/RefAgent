import { capitalize, daysSince, dollars, shortDollars, type EmailState, type Order, type ToolCall } from "./api";

/** The agent's decision, condensed for scanning. Built only from the stored run; nothing is re-decided here. */
export type Verdict = {
  title: string;
  reason: string;
  details: { label: string; value: string }[];
  next: string | null;
};

const plain = (text: string) => text.replace(/\*\*|`/g, "").replace(/^\s*[-*]\s+/, "").trim();
const firstSentence = (text: string) => plain(text).match(/^.+?[.!?]["”']?(?=\s|$)/)?.[0] ?? plain(text);
const lines = (text: string) => text.split("\n").filter((line) => line.trim());

/** Find "**Label:** value" in the agent's note. */
function labelled(note: string, label: RegExp) {
  for (const line of lines(note)) {
    const match = line.match(/\*\*([^*]+?)(?::\*\*|\*\*:)\s*(.+)/);
    if (match && label.test(match[1])) return capitalize(plain(match[2]));
  }
  return null;
}

type Result = Partial<Order> & { problem?: string; error?: string };
const resultOf = (call?: ToolCall) => call?.result as Result | undefined;

export function getVerdict({ email, run, proposal, order }: EmailState, calls: ToolCall[]): Verdict {
  const empty = { details: [], next: null };
  if (!run) return { ...empty, title: "Not reviewed yet", reason: "The agent hasn't looked at this email." };
  if (run.status === "queued") return { ...empty, title: "Waiting in the queue", reason: "The agent hasn't started on it yet." };
  if (run.status === "running" && proposal) {
    return { ...empty, title: "Second check in progress", reason: "Another look at the agent's proposal before it goes out." };
  }
  if (run.status === "running") return { ...empty, title: "Review in progress", reason: "The agent is working on this email." };

  const note = run.summary ?? "";
  if (run.status === "failed" && !proposal) {
    return { title: "Run failed", reason: note, details: [], next: "Run it again to retry." };
  }

  // What the agent saw at the time, which may differ from the order now.
  const seen = order ?? (resultOf(calls.findLast((c) => c.tool_name === "lookup_order" && !c.is_error)) as Order | undefined);
  const details = [{ label: "Request", value: labelled(note, /^(request|problem|issue)/i) ?? email.subject }];
  if (seen) {
    details.push({
      label: "Order",
      value: `#${seen.id} ${seen.item}, ${dollars(seen.price_cents)}, delivered ${daysSince(seen.delivered_on)} days ago`,
    });
  }

  const demo = email.source === "demo";
  const check = proposal?.check_reason ? [{ label: "Second check", value: proposal.check_reason }] : [];
  const next = proposal?.status === "pending"
      ? demo ? "Approve to answer with the reply below. Demo replies are saved, not emailed." : "Approve to send the reply below by email."
    : proposal?.reply_status === "failed" ? `The reply wasn't sent. ${proposal.reply_error}.`
    : proposal?.reply_status === "sending" ? "The reply is being sent."
    : demo ? "Nothing left to do. The demo reply was saved in the conversation."
    : "Nothing left to do. The reply was sent in the same Gmail thread.";

  if (proposal && proposal.refund_cents === 0) {
    const title = proposal.status === "pending" ? "Reply proposed" : proposal.reply_status === "sent" ? "Reply sent" : "Reply approved";
    return { title, reason: proposal.status === "pending" && proposal.hold_reason
        ? `${proposal.hold_reason.replace(/\.$/, "")}.` : "No refund, only a reply to the customer.",
      details: [...details, { label: "Why", value: proposal.reason }, ...check], next };
  }

  if (proposal) {
    const amount = dollars(proposal.refund_cents);
    const share = proposal.refund_cents === order?.price_cents ? "Full price paid" : `Part of the ${dollars(order?.price_cents ?? 0)} paid`;
    const limit = shortDollars(run.auto_approve_cents);
    const pending = proposal.status === "pending";
    const how = pending ? ""
      : proposal.approved_by === "human" ? `${proposal.original_reply ? "edited and " : ""}approved by you`
      : `within the ${limit} automatic limit`;
    details.push({ label: "Why", value: proposal.reason }, ...check);
    return {
      title: `${pending ? "Refund" : "Refunded"} ${amount}`,
      reason: how ? `${share}, ${how}.` : `${share}. ${(proposal.hold_reason ?? "It needs your approval").replace(/\.$/, "")}.`,
      details,
      next: pending
        ? `Approve to record the refund and ${demo ? "save" : "email"} the reply below. The refund itself is simulated.`
        : next,
    };
  }

  const problem = resultOf(calls.findLast((c) => c.tool_name === "check_refund_policy" && !c.is_error))?.problem;
  const lookupError = resultOf(calls.findLast((c) => c.tool_name === "lookup_order" && c.is_error))?.error;
  const refused = resultOf(calls.findLast((c) => c.tool_name === "propose_refund" && c.is_error))?.error;
  // The title already says no refund was proposed, so keep only what follows "because".
  const opening = capitalize(firstSentence(lines(note)[0] ?? "").replace(/^.*?\bbecause\s+/i, ""));
  const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);
  const reason = !seen && lookupError ? sentence(lookupError)
    : problem ? sentence(problem)
    : refused?.includes("already waiting") ? sentence(refused)
    : opening;
  const why = labelled(note, /why|reason|policy|limit|amount/i) ?? plain(lines(note)[0] ?? "");
  if (why && why !== reason) details.push({ label: "Why", value: why });

  const noReply = lines(note).map(plain).find((line) => /^no reply/i.test(line));
  return {
    title: "No refund proposed",
    reason,
    details,
    next: labelled(note, /^next step/i) ?? (noReply ? firstSentence(noReply) : "No reply was sent, so the customer still needs to hear from you."),
  };
}
