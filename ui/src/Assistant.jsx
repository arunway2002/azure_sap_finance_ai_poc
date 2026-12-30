import { useState } from "react";
import { api } from "./api.js";
import { Loading, Panel, Table, useData } from "./parts.jsx";

const EXAMPLES = ["Who may approve an invoice of 4,500 EUR?", "The IBAN on an invoice is new. What must I do?", "The goods have not arrived. How long does the invoice wait?"];

export default function Assistant({ invoiceId }) {
  const documents = useData("/policies");
  const [question, setQuestion] = useState(invoiceId ? "What does the policy say about the findings of this invoice?" : "");
  const [state, setState] = useState({});

  async function ask(text) {
    setQuestion(text);
    setState({ busy: true });
    try { setState({ data: await api("/assistant", { method: "POST", body: { question: text, invoice_id: invoiceId ? Number(invoiceId) : null } }) }); }
    catch (e) { setState({ error: e.message }); }
  }

  return (
    <>
      <Panel title="Ask about the invoice policies" note={invoiceId ? <>About <a href={`#/invoices/${invoiceId}`}>this invoice</a>. The assistant cannot approve or change it.</> : "The answer uses only the documents below and shows its sources."}>
        <form className="ask" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
          <input aria-label="Question" value={question} minLength="3" maxLength="1000" required placeholder="Your question" onChange={(e) => setQuestion(e.target.value)} />
          <button className="primary" disabled={state.busy}>{state.busy ? "Searching…" : "Ask"}</button>
        </form>
        {!invoiceId && !state.data && <div className="buttons">{EXAMPLES.map((e) => <button key={e} disabled={state.busy} onClick={() => ask(e)}>{e}</button>)}</div>}
        {(state.data || state.error) && <Loading state={state}>{(a) => (
          <div aria-live="polite">
            <p className={a.written_by_model ? "answer" : "message"}>{a.answer}</p>
            <ol className="sources">{a.sources.map((s) => <li key={s.chunk_id}><strong>{s.title}, {s.heading}</strong> <small>page {s.page_no}</small><p>{s.content.split("\n").slice(1).join(" ")}</p></li>)}</ol>
          </div>
        )}</Loading>}
      </Panel>
      <Panel title="Policy documents">
        <Loading state={documents}>{(rows) => <Table rows={rows} columns={[["Title", (d) => d.title], ["File", (d) => d.blob_path], ["Sections", (d) => d.sections, "right"], ["With vector", (d) => d.vectors, "right"]]} />}</Loading>
      </Panel>
    </>
  );
}
