import type { ToolCall } from "./api";

/** The agent's tool calls as a timeline. Each opens to show the exact data sent and received. */
export default function Steps({ calls }: { calls: ToolCall[] }) {
  if (calls.length === 0) return <p className="muted">No steps yet.</p>;
  return (
    <ol className="steps">
      {calls.map((call, i) => (
        <li key={call.id}>
          <span className="marker num" aria-hidden>{i + 1}</span>
          <details>
            <summary>
              <span className="tool"><code>{call.tool_name}</code>{call.is_error ? <><i className="dot red" />Refused</> : null}</span>
              {call.reason}
            </summary>
            <div className="io">
              <div><h3>Input</h3><pre>{JSON.stringify(call.input, null, 2)}</pre></div>
              <div><h3>Output</h3><pre>{JSON.stringify(call.result, null, 2)}</pre></div>
            </div>
          </details>
        </li>
      ))}
    </ol>
  );
}
