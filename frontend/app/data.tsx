import { capitalize, daysSince, dollars, timeAgo, type Records } from "./api";
import Status from "./status";

/** The stored orders and emails, to check the agent's decisions against. */
export default function Data({ records: { orders, emails } }: { records: Records }) {
  return (
    <div className="data-view">
      <section className="panel">
        <div className="scroll">
          <h2>Orders</h2>
          <p className="muted">The store database. All orders are made up. Emails marked Demo are too; the agent's answers to them are real.</p>
          <table>
            <thead>
              <tr>
                <th>Order</th><th>Customer</th><th>Email</th><th>Item</th><th className="right">Paid</th>
                <th>Delivered</th><th>Status</th><th className="right">Refunded</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => (
                <tr key={o.id}>
                  <td className="mono">#{o.id}</td>
                  <td>{o.customer_name}</td>
                  <td className="muted">{o.customer_email}</td>
                  <td>{o.item}</td>
                  <td className="num right">{dollars(o.price_cents)}</td>
                  <td className="num">{o.delivered_on} <span className="muted">({daysSince(o.delivered_on)} days ago)</span></td>
                  <td><Status label={capitalize(o.status)} tone={o.status === "refunded" ? "green" : "gray"} /></td>
                  <td className="num right">{dollars(o.refunded_cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel">
        <div className="scroll">
          <h2>Emails</h2>
          <table>
            <thead><tr><th>When</th><th>Mailbox</th><th>From</th><th>Subject</th><th>Message</th></tr></thead>
            <tbody>
              {emails.map((e) => (
                <tr key={e.id}>
                  <td className="num">{timeAgo(e.received_at)}</td>
                  <td className="muted">{capitalize(e.source)}</td>
                  <td className="muted">{e.from_email}</td>
                  <td>{e.subject}</td>
                  <td className="message">{e.body}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
