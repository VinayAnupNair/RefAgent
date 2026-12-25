export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export type Mailbox = "demo" | "gmail";

export type Settings = { refund_window_days: number };

/** What a run went by: the refund window, and the limit the agent had earned when it started. */
export type RunRules = Settings & { auto_approve_cents: number };

export type RunStatus = "queued" | "running" | "completed" | "failed";

export type Order = {
  id: string; source: Mailbox; customer_name: string; customer_email: string; item: string;
  price_cents: number; delivered_on: string; status: string; refunded_cents: number;
};

export type Message = {
  id: number; direction: "in" | "out"; from_name: string; from_email: string; body: string; received_at: string;
};

export type Email = Message & { subject: string; source: Mailbox };

export type GmailStatus = {
  enabled: boolean; connected: boolean; problem: string | null; support_email: string; can_connect: boolean;
};

export type ScoreEvent = {
  id: number; basis: "decision" | "follow_up" | "reset"; kind: string; points: number; created_at: string;
  email_id: number | null; subject: string | null; refund_cents: number | null;
};

/** The agent's score in one mailbox, from GET /trust. */
export type Trust = {
  score: number; limit_cents: number; replies_automatic: boolean; reply_score: number; agent_version: string;
  events: ScoreEvent[];
};

/** Demo progress, from GET /demo. matched: first proposals that were the expected outcome. */
export type DemoStatus = { total: number; sent: number; judged: number; matched: number };

/** An email with its latest run and proposal, from GET /emails. */
export type EmailState = {
  email: Email;
  // Set when the customer is writing back about a reply we sent.
  follow_up: { reply: string; refund_cents: number; approved_by: "auto" | "human"; needs_verdict: boolean } | null;
  thread: Message[]; // the conversation's other messages, oldest first
  run: (RunRules & { id: number; status: RunStatus; summary: string | null }) | null;
  proposal: {
    id: number;
    refund_cents: number;
    reply: string;
    reason: string;
    status: "pending" | "approved";
    approved_by: "auto" | "human" | null;
    reply_status: "sending" | "sent" | "failed" | null;
    reply_error: string | null;
    hold_reason: string | null;
    check_ok: number | null;
    check_reason: string | null;
    original_reply: string | null;
    original_refund_cents: number | null;
  } | null;
  order: Order | null;
};

export type ToolCall = {
  id: number; tool_name: string; reason: string; input: unknown; result: unknown; is_error: number;
};

export type Run = RunRules & {
  id: number; email_id: number; status: RunStatus; summary: string | null; created_at: string;
  tool_calls: ToolCall[];
};

/** The stored data, from GET /records. */
export type Records = { orders: Order[]; emails: Email[]; runs: Run[] };

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export const dollars = (cents: number) => money.format(cents / 100);

/** "$50" rather than "$50.00", for tight spots. */
export const shortDollars = (cents: number) => dollars(cents).replace(/\.00$/, "");

/** "Dec 14" from YYYY-MM-DD, with no time zone shift. */
export const shortDate = (date: string) =>
  new Date(`${date}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

export const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** "12s ago" from a UTC "YYYY-MM-DD HH:MM:SS" timestamp. */
export function timeAgo(utc: string) {
  const seconds = Math.max(0, Math.round((Date.now() - Date.parse(utc.replace(" ", "T") + "Z")) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86_400)}d ago`;
}

/** Whole days since a YYYY-MM-DD date, by the local calendar. */
export function daysSince(date: string) {
  const [year, month, day] = date.split("-").map(Number);
  const today = new Date();
  return Math.round(
    (Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()) - Date.UTC(year, month - 1, day)) / 86_400_000,
  );
}

export const describeRules = (r: RunRules) =>
  `Automatic up to ${shortDollars(r.auto_approve_cents)}, ${r.refund_window_days}-day window`;

export const isOpen = ({ run }: EmailState) => run?.status === "queued" || run?.status === "running";

/** Waiting for a person. While its run is still going, the second check is looking at it. */
export const isPending = (item: EmailState) => item.proposal?.status === "pending" && !isOpen(item);

/** Label and dot colour for an email's place in the queue. */
export function progress(item: EmailState): [label: string, tone: string] {
  const { run, proposal } = item;
  if (isPending(item)) return [item.follow_up ? "Needs approval: follow-up" : "Needs approval", "amber"];
  if (proposal?.status === "pending") return ["Second check", "accent"];
  if (proposal?.reply_status === "failed") return ["Reply not sent", "red"];
  if (proposal?.refund_cents === 0) return [proposal.approved_by === "auto" ? "Auto-replied" : "Replied by you", "green"];
  if (proposal) return [proposal.approved_by === "auto" ? "Auto-refunded" : "Refunded by you", "green"];
  switch (run?.status) {
    case "queued": return ["Queued", "gray"];
    case "running": return ["Working", "accent"];
    case "completed": return ["No refund", "gray"];
    case "failed": return ["Failed", "red"];
    default: return ["New", "gray"];
  }
}

export async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(API + path, {
      method,
      ...(body !== undefined && {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    });
  } catch {
    throw new Error(`Can't reach the backend at ${API}. Is it running?`);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
  }
  return data;
}
