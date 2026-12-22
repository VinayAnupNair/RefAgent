const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export type Limits = {
  auto_approve_cents: number;
  max_refund_cents: number;
  refund_window_days: number;
  full_autonomy: boolean;
};

export const dollars = (cents: number) => `$${(cents / 100).toFixed(2)}`;

export const describeRules = (l: Limits) =>
  `${l.full_autonomy ? "full autonomy (no human approval)" : `automatic up to ${dollars(l.auto_approve_cents)}`}, ` +
  `rejected above ${dollars(l.max_refund_cents)}, within ${l.refund_window_days} days of delivery.`;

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
