import { useEffect, useState } from "react";
import { api, number, time } from "./api.js";
import { Badge, Loading, Panel, Table, useData } from "./parts.jsx";

const STATUS = { queued: ["Starting", "idle"], running: ["Running", "warn"], done: ["Done", "good"], failed: ["Failed", "bad"], ok: ["OK", "good"], error: ["Error", "bad"] };
const AGENTS = { supervisor: "Supervisor", sap: "SAP agent", invoice: "Invoice agent", policy: "Policy agent", review: "Review agent", analytics: "Genie" };
const KINDS = { decision: "Decision", agent: "Sub-agent", tool: "MCP tool", answer: "Answer" };
const EXAMPLES = ["Why did this invoice get its decision, and what must I do next?", "Does SAP show the goods receipt for this invoice?", "Which invoices are blocked and what does the policy say?"];
const going = (run) => run.status === "queued" || run.status === "running";
const seconds = (ms) => (ms == null ? "" : `${(ms / 1000).toFixed(1)} s`);

function Status({ value }) {
  const [text, tone] = STATUS[value] ?? [value, "idle"];
  return <span className={`badge ${tone}`}>{text}</span>;
}

export default function AgentRuns({ id, info }) {
  if (!info.enabled) return <p className="message">The agents are switched off. Set AGENTS_ENABLED=true to use them.</p>;
  return id ? <Run key={id} id={id} info={info} /> : <Runs info={info} />;
}

function Runs({ info }) {
  const runs = useData("/agent/runs");
  const invoices = useData("/invoices");
  const [question, setQuestion] = useState("");
  const [invoice, setInvoice] = useState("");
  const [state, setState] = useState({});
  usePolling(runs.reload, runs.data?.some(going));

  async function start(event) {
    event.preventDefault();
    setState({ busy: true });
    try { location.hash = `#/agents/${(await api("/agent/runs", { method: "POST", body: { question, invoice_id: invoice ? Number(invoice) : null } })).run_id}`; }
    catch (e) { setState({ error: e.message }); }
  }

  return (
    <>
      <Panel title="Ask the agent team" note={`A supervisor asks the SAP, invoice, policy and review agents one after the other. They only read. They run ${info.in_foundry ? "in AI Foundry" : "on this computer"}.`}>
        <form onSubmit={start}>
          <div className="ask">
            <input aria-label="Question" value={question} minLength="3" maxLength="1000" required placeholder="Your question" onChange={(e) => setQuestion(e.target.value)} />
            <button className="primary" disabled={state.busy}>{state.busy ? "Starting…" : "Start run"}</button>
          </div>
          <div className="buttons">
            <label>About invoice{" "}
              <select value={invoice} onChange={(e) => setInvoice(e.target.value)}>
                <option value="">No single invoice</option>
                {invoices.data?.filter((i) => i.invoice_id).map((i) => <option key={i.invoice_id} value={i.invoice_id}>{i.invoice_number ?? i.file_name}, {i.supplier_name}</option>)}
              </select>
            </label>
            {EXAMPLES.map((e) => <button type="button" key={e} onClick={() => setQuestion(e)}>{e}</button>)}
          </div>
        </form>
        {state.error && <p className="message error" role="alert">{state.error}</p>}
      </Panel>
      <Panel title="Runs">
        <Loading state={runs}>{(rows) => <Table rows={rows} rowKey={(r) => r.run_id} empty="No run yet." onRow={(r) => () => { location.hash = `#/agents/${r.run_id}`; }} columns={[
          ["Run", (r) => <a href={`#/agents/${r.run_id}`}>{r.run_id}</a>], ["Question", (r) => <>{r.question}{r.invoice_number && <small className="block">Invoice {r.invoice_number}</small>}</>],
          ["Status", (r) => <Status value={r.status} />], ["Started", (r) => <>{time(r.created_at)}<small className="block">{r.asked_by}</small></>],
          ["Steps", (r) => r.steps, "right"], ["Tokens", (r) => number(r.tokens), "right"], ["Cost, EUR", (r) => cost(r), "right"],
        ]} />}</Loading>
      </Panel>
    </>
  );
}

function Run({ id, info }) {
  const state = useData(`/agent/runs/${id}`);
  const [error, setError] = useState();
  usePolling(state.reload, state.data && going(state.data.run));

  async function goOn() {
    setError();
    try { await api(`/agent/runs/${id}/continue`, { method: "POST" }); state.reload(); }
    catch (e) { setError(e.message); }
  }

  return (
    <Loading state={state}>{({ run, steps, saved_states: saved }) => {
      const tokens = steps.reduce((sum, s) => sum + s.input_tokens + s.output_tokens, 0);
      return (
        <>
          <div className="title"><a href="#/agents">All runs</a><h1>Run {run.run_id} <Status value={run.status} /></h1>
            <p className="muted">{run.question}{run.invoice_id && <> About <a href={`#/invoices/${run.invoice_id}`}>invoice {run.invoice_number ?? run.invoice_id}</a>. Decision by the rules: <Badge value={run.decision} /></>}</p></div>
          {error && <p className="message error" role="alert">{error}</p>}
          {run.status === "failed" && <div className="message error" role="alert">{run.error}<div className="buttons"><button onClick={goOn}>Continue from the last saved step</button></div></div>}
          {run.answer && <Panel title="Answer" note={run.model === "none" ? "Collected by the agents without a language model." : "Written by AI. Check it before you act. The decision about an invoice comes from the rules in the app."}><p className="answer">{run.answer}</p></Panel>}
          <Panel title="Steps" note={going(run) ? "The list grows while the agents work." : "Open a step to see what went in and what came out. Bank accounts are masked."}>
            {!steps.length && <p className="muted">Waiting for the supervisor. The first start can take a minute.</p>}
            <ol className="trace" aria-live="polite">{steps.map((s) => <Step key={s.step_id} step={s} />)}</ol>
          </Panel>
          <Panel title="Run details" action={info.in_foundry && <a className="button" href="https://ai.azure.com" target="_blank" rel="noreferrer">Traces in AI Foundry</a>}>
            <dl className="values">
              {[["Started", time(run.created_at)], ["Asked by", run.asked_by], ["Duration", run.finished_at ? seconds(new Date(run.finished_at) - new Date(run.created_at)) : "–"],
                ["Model", run.model === "none" ? "None connected" : run.model ?? "–"], ["Tokens", number(tokens)], ["Cost, EUR (estimate)", cost(run)], ["Saved states in PostgreSQL", saved]]
                .map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
            </dl>
          </Panel>
        </>
      );
    }}</Loading>
  );
}

function Step({ step: s }) {
  return (
    <li className={s.kind === "tool" ? "inner" : undefined}>
      <details>
        <summary>
          <span><strong>{AGENTS[s.agent] ?? s.agent}</strong> {KINDS[s.kind]}{s.kind !== "agent" && <>: {s.name}</>}</span>
          <span className="muted">{new Date(s.started_at).toLocaleTimeString("en-GB")}{s.duration_ms != null && `, ${seconds(s.duration_ms)}`}{s.input_tokens > 0 && `, ${number(s.input_tokens + s.output_tokens)} tokens`}</span>
          <Status value={s.status} />
        </summary>
        {s.error && <p className="message error">{s.error}</p>}
        <h3>Input</h3><pre>{pretty(s.input)}</pre>
        <h3>Output</h3><pre>{pretty(s.output) || (s.status === "running" ? "Not finished yet" : "Nothing")}</pre>
      </details>
    </li>
  );
}

const cost = (run) => (run.cost_eur == null ? "–" : Number(run.cost_eur).toFixed(4));

function pretty(text) {
  try { return JSON.stringify(JSON.parse(text), null, 2); } catch { return text; }
}

/** Loads again every 2 seconds as long as something is running and the page is visible. */
function usePolling(reload, active) {
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => { if (!document.hidden) reload(); }, 2000);
    return () => clearInterval(timer);
  }, [reload, active]);
}
