import { useState } from "react";
import { capitalize, describeRules, type Records, type RunStatus } from "./api";
import Prose from "./prose";
import Status from "./status";
import Steps from "./steps";

const TONE: Record<RunStatus, string> = { queued: "gray", running: "accent", completed: "gray", failed: "red" };

/** Every agent run, newest first, with the full log of the selected one. */
export default function Activity({ records }: { records: Records }) {
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const run = records.runs.find((r) => r.id === selectedId) ?? records.runs[0];
  if (!run) return <div className="panel empty">No runs yet. Run the queue to see what the agent does.</div>;

  const subject = (emailId: number) => records.emails.find((e) => e.id === emailId)?.subject ?? `Email #${emailId}`;

  return (
    <div className="activity-view">
      <section className="panel" aria-label="Runs">
        <ul className="list">
          {records.runs.map((r) => (
            <li key={r.id}>
              <button aria-pressed={r === run} onClick={() => setSelectedId(r.id)}>
                <span className="line">
                  <strong>{subject(r.email_id)}</strong>
                  <span className="num muted">{new Date(r.created_at.replace(" ", "T") + "Z").toLocaleTimeString()}</span>
                </span>
                <span className="line muted">
                  <span>Run {r.id}, {r.tool_calls.length} steps</span>
                  <Status label={capitalize(r.status)} tone={TONE[r.status]} />
                </span>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section className="panel" aria-label="Run details">
        <div className="scroll" key={run.id}>
          <h2>{subject(run.email_id)}</h2>
          <h3>Steps taken</h3>
          <Steps calls={run.tool_calls} />
          {run.summary && <><h3>Outcome</h3><Prose text={run.summary} /></>}
          {run.status !== "queued" && <p className="faint">Rules used: {describeRules(run)}</p>}
        </div>
      </section>
    </div>
  );
}
