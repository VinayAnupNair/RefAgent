const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export type Limits = {
  auto_approve_cents: number;
  max_refund_cents: number;
  refund_window_days: number;
  full_autonomy: boolean;
};

export type RunStatus = "queued" | "running" | "completed" | "failed";

export type Order = {
  id: string; customer_name: string; customer_email: string; item: string;
  price_cents: number; delivered_on: string; status: string; refunded_cents: number;
};

export type Email = { id: number; from_email: string; subject: string; body: string };

/** An email with its latest run and proposal, from GET /emails. */
export type EmailState = {
  email: Email;
  run: (Limits & { id: number; status: RunStatus; summary: string | null }) | null;
  proposal: {
    id: number;
    refund_cents: number;
    reply: string;
    reason: string;
    status: "pending" | "approved";
    approved_by: "auto" | "human" | null;
  } | null;
  order: Order | null;
};

export type ToolCall = {
  id: number; tool_name: string; reason: string; input: unknown; result: unknown; is_error: number;
};

export type Run = Limits & {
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

/** Whole days since a YYYY-MM-DD date, by the local calendar. */
export function daysSince(date: string) {
  const [year, month, day] = date.split("-").map(Number);
  const today = new Date();
  return Math.round(
    (Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()) - Date.UTC(year, month - 1, day)) / 86_400_000,
  );
}

export const describeRules = (l: Limits) =>
  `${l.full_autonomy ? "Full autonomy" : `Automatic up to ${dollars(l.auto_approve_cents)}`}, ` +
  `rejected above ${dollars(l.max_refund_cents)}, ${l.refund_window_days}-day window`;

export const isOpen = ({ run }: EmailState) => run?.status === "queued" || run?.status === "running";

/** Label and dot colour for an email's place in the queue. */
export function progress({ run, proposal }: EmailState): [label: string, tone: string] {
  if (proposal?.status === "pending") return ["Needs approval", "amber"];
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
