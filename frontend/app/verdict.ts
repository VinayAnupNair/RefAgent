import { capitalize, daysSince, dollars, type EmailState, type Order, type ToolCall } from "./api";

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

  const next = proposal?.status === "pending" ? "Approve to send the reply below by email."
    : proposal?.reply_status === "failed" ? `The reply wasn't sent. ${proposal.reply_error}.`
    : proposal?.reply_status === "sending" ? "The reply is being sent."
    : "Nothing left to do. The reply was sent in the same Gmail thread.";

  if (proposal && proposal.refund_cents === 0) {
    const title = proposal.status === "pending" ? "Reply proposed" : proposal.reply_status === "sent" ? "Reply sent" : "Reply approved";
    return { title, reason: "No refund, only a reply to the customer.",
      details: [...details, { label: "Why", value: proposal.reason }], next };
  }

  if (proposal) {
    const amount = dollars(proposal.refund_cents);
    const share = proposal.refund_cents === order?.price_cents ? "Full price paid" : `Part of the ${dollars(order?.price_cents ?? 0)} paid`;
    const limit = dollars(run.auto_approve_cents);
    const pending = proposal.status === "pending";
    const over = proposal.refund_cents > run.max_refund_cents;
    const hard = dollars(run.max_refund_cents);
    const how = pending ? (over ? `above your ${hard} limit` : `above the ${limit} automatic limit`)
      : proposal.overridden ? `approved by you over the ${hard} limit`
      : proposal.approved_by === "human" ? "approved by you"
      : run.full_autonomy ? "approved under full autonomy"
      : `within the ${limit} automatic limit`;
    details.push({ label: "Why", value: proposal.reason });
    return {
      title: `${pending ? "Refund" : "Refunded"} ${amount}`,
      reason: `${share}, ${how}.`,
      details,
      next: pending
        ? over ? "Override the limit to refund the customer, or reject it and the agent will draft a decline."
        : "Approve to record the refund and email the reply below. The refund itself is simulated."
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
    : seen && seen.price_cents > run.max_refund_cents
      ? `Full refund would be ${dollars(seen.price_cents)}, above the ${dollars(run.max_refund_cents)} limit.`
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
