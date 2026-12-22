"use client";

import { useCallback, useEffect, useState } from "react";
import { Activity as ActivityIcon, Database, Inbox, Moon, Play, SlidersHorizontal, Square, Sun } from "lucide-react";
import Activity from "./activity";
import { API, dollars, isOpen, request, shortDollars, type EmailState, type GmailStatus, type Limits, type Records } from "./api";
import Data from "./data";
import Queue from "./queue";
import Rules, { toForm, type RulesForm } from "./rules";

const POLL_MS = 5000;
const BUSY_POLL_MS = 1500; // while the agent is working
const VIEWS = ["Queue", "Activity", "Data", "Rules"] as const;
type View = (typeof VIEWS)[number];
const ICONS = { Queue: Inbox, Activity: ActivityIcon, Data: Database, Rules: SlidersHorizontal };

const isTodo = ({ run }: EmailState) => !run || run.status === "failed";
const isPending = ({ proposal }: EmailState) => proposal?.status === "pending";
const isRefunded = ({ proposal }: EmailState) =>
  proposal?.status === "approved" && proposal.refund_cents > 0;

const FILTERS: { key: string; label: string; test: (item: EmailState) => boolean }[] = [
  { key: "all", label: "All", test: () => true },
  { key: "pending", label: "Needs approval", test: isPending },
  { key: "refunded", label: "Refunded", test: isRefunded },
  { key: "none", label: "No refund", test: ({ run, proposal }) =>
    proposal ? proposal.status === "approved" && proposal.refund_cents === 0 : run?.status === "completed" },
];

type Loaded = { items: EmailState[]; records: Records; gmail: GmailStatus; running: boolean };

async function fetchAll(): Promise<Loaded> {
  const [items, records, gmail, agent] = await Promise.all([
    request<EmailState[]>("/emails"), request<Records>("/records"), request<GmailStatus>("/gmail"),
    request<{ running: boolean }>("/agent"),
  ]);
  return { items, records, gmail, running: agent.running };
}

export default function Home() {
  const [data, setData] = useState<Loaded | null>(null);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [form, setForm] = useState<RulesForm | null>(null);
  const [view, setView] = useState<View>("Queue");
  const [filter, setFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  /** Run one user action at a time and show its error, if any. */
  const perform = useCallback(async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  const load = useCallback(() => perform(async () => {
    const [loaded, settings] = await Promise.all([fetchAll(), request<Limits>("/settings")]);
    setData(loaded);
    setLimits(settings);
    setForm(toForm(settings));
  }), [perform]);

  useEffect(() => {
    load();
  }, [load]);

  const act = (path: string, method: string, body?: unknown) => perform(async () => {
    await request(path, method, body);
    setData(await fetchAll());
  });

  const saveLimits = (next: Limits, resetForm: boolean) => perform(async () => {
    const saved = await request<Limits>("/settings", "PUT", next);
    setLimits(saved);
    if (resetForm) setForm(toForm(saved));
  });

  // Watch for new mail and progress. Paused during an action, so an older poll can't
  // overwrite its result.
  const active = data?.items.some(isOpen) ?? false;
  const loaded = data !== null;
  useEffect(() => {
    if (!loaded || busy) return;
    const wait = active ? BUSY_POLL_MS : POLL_MS;
    let current = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await fetchAll();
        if (current) {
          setData(next);
          setError("");
        }
      } catch (e) {
        if (current) setError((e as Error).message);
      }
      if (current) timer = setTimeout(poll, wait);
    }
    timer = setTimeout(poll, wait);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [loaded, active, busy]);

  if (!data || !limits || !form) return <Skeleton error={error} busy={busy} retry={load} />;

  const { items, records, gmail, running } = data;
  const saved = toForm(limits);
  const dirty = form.auto !== saved.auto || form.max !== saved.max || form.days !== saved.days;
  const shown = items.filter(FILTERS.find((f) => f.key === filter)!.test);
  const todo = items.filter(isTodo).length;
  const pending = items.filter(isPending).length;
  const queued = items.filter(({ run }) => run?.status === "queued").length;
  const refunded = items.filter(isRefunded).reduce((sum, { proposal }) => sum + proposal!.refund_cents, 0);

  return (
    <div className="shell">
      <aside>
        <div className="brand"><h1>RefAgent</h1><ThemeToggle /></div>
        <nav aria-label="Views">
          {VIEWS.map((name) => {
            const Icon = ICONS[name];
            return (
              <button key={name} aria-current={view === name ? "page" : undefined} onClick={() => setView(name)}>
                <Icon size={16} strokeWidth={1.75} aria-hidden />
                {name}
                {name === "Queue" && todo + pending > 0 && (
                  <span className={`tally num ${pending > 0 ? "amber" : ""}`} title={`${pending} need approval, ${todo} to run`}>
                    {todo + pending}
                  </span>
                )}
                {name === "Rules" && dirty && <span className="tally">Unsaved</span>}
              </button>
            );
          })}
        </nav>
        <button className="mode" onClick={() => setView("Rules")}>
          <i className={`dot ${limits.full_autonomy ? "red" : "green"}`} />
          {limits.full_autonomy
            ? `Full autonomy up to ${shortDollars(limits.max_refund_cents)}`
            : `Approval required over ${shortDollars(limits.auto_approve_cents)}`}
        </button>
      </aside>

      <header>
        <div className="tabs" role="group" aria-label="Filter the queue">
          {FILTERS.map(({ key, label, test }) => (
            <button key={key} aria-pressed={view === "Queue" && filter === key}
              onClick={() => { setFilter(key); setView("Queue"); }}>
              {label} <span className="num muted">{items.filter(test).length}</span>
            </button>
          ))}
        </div>
        <div className="actions">
          {refunded > 0 && <span className="muted num">{dollars(refunded)} refunded</span>}
          <span className="status" role="status">
            <i className={`dot ${running ? "green" : "gray"}`} />
            {running ? "Agent running" : `Agent stopped${queued > 0 ? `, ${queued} waiting` : ""}`}
          </span>
          {todo > 0 && (dirty
            ? <button onClick={() => setView("Rules")}>Save rules to run</button>
            : <button disabled={busy} onClick={() => act("/queue", "POST")}>Run all ({todo})</button>
          )}
          <button className={running ? "" : "primary"} disabled={busy}
            onClick={() => act("/agent", "PUT", { running: !running })}>
            {running ? <Square size={12} aria-hidden /> : <Play size={12} aria-hidden />}
            {running ? "Stop agent" : "Start agent"}
          </button>
        </div>
      </header>

      <main>
        {error && <p className="error banner" role="alert">{error}</p>}
        {!gmail.connected && (
          <div className="banner" role="alert">
            <span><i className="dot red" /><strong>Gmail disconnected.</strong> {gmail.problem}</span>
            {gmail.can_connect && <a className="button" href={`${API}/gmail/connect`}>Connect Gmail</a>}
          </div>
        )}
        {view === "Queue" && items.length === 0 && (
          <div className="panel empty">
            {gmail.connected
              ? `Send an email with "RefAgent" in the subject to ${gmail.support_email} to see the agent work.`
              : "Connect Gmail to start receiving customer emails."}
          </div>
        )}
        {view === "Queue" && items.length > 0 && (
          <Queue items={shown} records={records} selectedId={selectedId} onSelect={setSelectedId}
            busy={busy} canRun={!dirty} act={act} />
        )}
        {view === "Activity" && <Activity records={records} />}
        {view === "Data" && <Data records={records} />}
        {view === "Rules" && (
          <Rules stored={limits} form={form} onEdit={setForm} dirty={dirty} orders={records.orders}
            busy={busy} save={saveLimits} />
        )}
      </main>
    </div>
  );
}

/** Dark unless the user picks light, which is remembered in this browser. */
function ThemeToggle() {
  const [light, setLight] = useState(false);

  useEffect(() => {
    setLight(localStorage.getItem("theme") === "light");
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = light ? "light" : "dark";
  }, [light]);

  function toggle() {
    localStorage.setItem("theme", light ? "dark" : "light");
    setLight(!light);
  }
  const Icon = light ? Moon : Sun;
  const label = light ? "Switch to dark theme" : "Switch to light theme";
  return (
    <button className="icon" onClick={toggle} aria-label={label} title={label}>
      <Icon size={16} strokeWidth={1.75} aria-hidden />
    </button>
  );
}

/** The queue's outline while the first load runs, or its error if that fails. */
function Skeleton({ error, busy, retry }: { error: string; busy: boolean; retry: () => void }) {
  const bars = (widths: number[]) => widths.map((width, i) => <i key={i} className="bone" style={{ width: `${width}%` }} />);
  return (
    <div className="shell" aria-busy={!error}>
      <aside><div className="brand"><h1>RefAgent</h1></div></aside>
      <header>
        {error
          ? <p className="error" role="alert">{error}</p>
          : <span className="muted" role="status">Loading…</span>}
        {error && <button disabled={busy} onClick={retry}>Try again</button>}
      </header>
      <main>
        <div className="queue-view" aria-hidden>
          <div className="panel">{[70, 55, 62, 48, 66, 58, 45, 64].map((w, i) => <div className="ghost" key={i}>{bars([w, w - 15])}</div>)}</div>
          <div className="panel"><div className="scroll ghost">{bars([45, 30, 85, 80, 60])}</div></div>
          <div className="panel"><div className="scroll ghost">{bars([40, 65, 90, 85, 50])}</div></div>
        </div>
      </main>
    </div>
  );
}
