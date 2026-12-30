import { useEffect, useState } from "react";
import { api, day, money, number, time } from "./api.js";
import { Badge, Loading, Panel, Table, useData } from "./parts.jsx";

const FIELDS = [["invoice_number", "Invoice number"], ["invoice_date", "Invoice date", "date"], ["supplier_name", "Supplier"],
  ["supplier_vat_id", "VAT ID"], ["supplier_iban", "IBAN"], ["purchase_order", "Purchase order"], ["currency", "Currency"],
  ["net_amount", "Net amount", "number"], ["tax_amount", "VAT amount", "number"], ["gross_amount", "Gross amount", "number"]];
const COLUMNS = [["purchase_order_item", "PO item"], ["description", "Text"], ["quantity", "Quantity", "number"],
  ["unit_price", "Unit price", "number"], ["line_amount", "Amount", "number"]];

export default function Invoice({ id, me }) {
  const state = useData(`/invoices/${id}`);
  const [pdf, setPdf] = useState();
  useEffect(() => {
    let url;
    api(`/invoices/${id}/pdf`, { blob: true }).then((b) => setPdf(url = URL.createObjectURL(b)), () => setPdf(null));
    return () => url && URL.revokeObjectURL(url);
  }, [id]);

  return (
    <Loading state={state}>{(d) => (
      <>
        <div className="title">
          <h1>{d.invoice.invoice_number ?? "Invoice without a number"} <Badge value={d.invoice.decision} /></h1>
          <p className="muted">{d.invoice.supplier_name} · {money(d.invoice.gross_amount, d.invoice.currency)} · {d.invoice.file_name}, uploaded by {d.invoice.uploaded_by}</p>
        </div>
        <div className="split">
          <div>
            <Panel title="Findings">
              {d.findings.length ? (
                <ul className="findings">{d.findings.map((f, i) => <li key={i} className={f.severity === "BLOCK" ? "bad" : "warn"}><strong>{f.message}</strong><small>{f.code}</small></li>)}</ul>
              ) : <p>{d.posting ? "The invoice is posted." : "Invoice, purchase order and goods receipt agree."}</p>}
              <a href={`#/assistant/${id}`}>Ask what the policy says</a>
            </Panel>
            <Review d={d} me={me} onChange={state.setData} />
            <Match d={d} />
            <Values key={JSON.stringify([d.invoice, d.lines])} d={d} onChange={state.setData} />
            <Posting d={d} />
            <Panel title="Audit trail">
              <Table rows={d.actions} empty="No action yet." rowKey={(a) => a.action_id} columns={[
                ["When", (a) => <small>{time(a.acted_at)}</small>], ["Who", (a) => a.acted_by], ["What", (a) => <Badge value={a.action} />],
                ["Comment", (a) => <>{a.comment}{a.changes && <small className="block">{Object.entries(a.changes).map(([k, c]) => k === "lines" ? "lines changed" : `${k}: ${c.old ?? "empty"} → ${c.new ?? "empty"}`).join("; ")}</small>}</>],
              ]} />
            </Panel>
          </div>
          <div className="pdf">{pdf ? <iframe title="Invoice PDF" src={`${pdf}#navpanes=0&view=FitH`} /> : <p className="muted">{pdf === null ? "The PDF could not be loaded." : "Loading PDF…"}</p>}</div>
        </div>
      </>
    )}</Loading>
  );
}

function useAction(onChange) {
  const [error, setError] = useState();
  const [busy, setBusy] = useState(false);
  async function run(path, options) {
    setBusy(true); setError();
    try { onChange(await api(path, options)); return true; } catch (e) { setError(e.message); return false; } finally { setBusy(false); }
  }
  return { error, busy, run };
}

function Review({ d, me, onChange }) {
  const { error, busy, run } = useAction(onChange);
  const [comment, setComment] = useState("");
  if (d.posting) {
    return <Panel title="Posted"><p>SAP document <strong>{d.posting.supplier_invoice}</strong> / {d.posting.fiscal_year} ({d.posting.sap_mode}), posted by {d.posting.posted_by}. <a href={`#/sap/${d.invoice.purchase_order}`}>Show the document flow</a></p></Panel>;
  }
  const last = d.actions.find((a) => a.action !== "COMMENT")?.action;
  const act = async (action) => { if (await run(`/invoices/${d.invoice.invoice_id}/actions`, { method: "POST", body: { action, comment } })) setComment(""); };
  return (
    <Panel title="Decision" note={`Needed: ${d.invoice.approver_role}${me ? `. You are: ${me.role}` : ""}`}>
      {error && <p className="message error" role="alert">{error}</p>}
      <label className="stack">Comment<textarea rows="2" maxLength="1000" value={comment} onChange={(e) => setComment(e.target.value)} /></label>
      <div className="buttons">
        {last === "APPROVED"
          ? <button className="primary" disabled={busy} onClick={() => run(`/invoices/${d.invoice.invoice_id}/post`, { method: "POST" })}>Post to SAP simulator</button>
          : <button className="primary" disabled={busy || d.invoice.decision === "BLOCKED"} onClick={() => act("APPROVED")}>Approve</button>}
        <button disabled={busy || last === "REJECTED"} onClick={() => act("REJECTED")}>Reject</button>
        <button disabled={busy || !comment.trim()} onClick={() => act("COMMENT")}>Add comment</button>
      </div>
    </Panel>
  );
}

function Match({ d }) {
  return (
    <Panel title="Three-way match" note={d.invoice.supplier ? <>Order <a href={`#/sap/${d.invoice.purchase_order}`}>{d.invoice.purchase_order}</a> of {day(d.invoice.purchase_order_date)}, supplier {d.invoice.supplier} {d.invoice.sap_supplier_name}</> : "The purchase order was not found in SAP."}>
      <Table rows={d.match} empty="No lines to compare." columns={[
        ["Item", (m) => <>{m.purchase_order_item ?? "–"}<small className="block">{m.item_text}</small></>],
        ["Ordered", (m) => number(m.order_quantity), "right"], ["Received", (m) => number(m.received_quantity), "right"],
        ["Invoiced in SAP", (m) => number(m.invoiced_quantity), "right"], ["This invoice", (m) => <strong>{number(m.quantity)}</strong>, "right"],
        ["Order price", (m) => money(m.order_price), "right"], ["Invoice price", (m) => <strong>{money(m.unit_price)}</strong>, "right"],
      ]} />
    </Panel>
  );
}

function Values({ d, onChange }) {
  const { error, busy, run } = useAction(onChange);
  const [edit, setEdit] = useState(false);
  const [fields, setFields] = useState(d.invoice);
  const [lines, setLines] = useState(d.lines);
  const [comment, setComment] = useState("");
  const clean = (v, type) => (v === "" || v == null ? null : type === "number" ? Number(v) : v);

  function save() {
    const changed = FIELDS.filter(([k]) => String(fields[k] ?? "") !== String(d.invoice[k] ?? ""));
    const newLines = lines.map((l) => Object.fromEntries(COLUMNS.map(([k, , t]) => [k, clean(l[k], t)])));
    const linesChanged = JSON.stringify(lines) !== JSON.stringify(d.lines);
    if (!changed.length && !linesChanged) return setEdit(false);
    run(`/invoices/${d.invoice.invoice_id}`, { method: "PATCH", body: {
      fields: Object.fromEntries(changed.map(([k, , t]) => [k, clean(fields[k], t)])), ...(linesChanged && { lines: newLines }), comment } });
  }

  const setLine = (i, k, v) => setLines(lines.map((l, n) => (n === i ? { ...l, [k]: v } : l)));
  return (
    <Panel title="Values from the PDF" note="The percentage shows how sure the reader is. Below 80% a person must check."
      action={!d.posting && !edit && <button onClick={() => setEdit(true)}>Correct</button>}>
      {error && <p className="message error" role="alert">{error}</p>}
      <dl className="values">
        {FIELDS.map(([key, title, type]) => (
          <div key={key}>
            <dt>{edit ? <label htmlFor={key}>{title}</label> : title}</dt>
            <dd>{edit
              ? <input id={key} type={type ?? "text"} step="0.01" value={fields[key] ?? ""} onChange={(e) => setFields({ ...fields, [key]: e.target.value })} />
              : <>{type === "number" ? money(d.invoice[key]) : type === "date" ? day(d.invoice[key]) : d.invoice[key] ?? "not found"}
                  {d.confidence[key] != null && <small className={d.confidence[key] < 0.8 ? "low" : ""}> {Math.round(d.confidence[key] * 100)}%</small>}</>}</dd>
          </div>
        ))}
      </dl>
      {edit ? (
        <>
          <div className="scroll"><table>
            <thead><tr>{COLUMNS.map(([k, t]) => <th key={k}>{t}</th>)}<th /></tr></thead>
            <tbody>{lines.map((l, i) => (
              <tr key={i}>{COLUMNS.map(([k, t, type]) => <td key={k}><input aria-label={`${t}, line ${i + 1}`} type={type ?? "text"} step="any" value={l[k] ?? ""} onChange={(e) => setLine(i, k, e.target.value)} /></td>)}
                <td><button onClick={() => setLines(lines.filter((_, n) => n !== i))}>Remove</button></td></tr>
            ))}</tbody>
          </table></div>
          <label className="stack">Reason for the correction<input value={comment} maxLength="1000" onChange={(e) => setComment(e.target.value)} /></label>
          <div className="buttons">
            <button className="primary" disabled={busy} onClick={save}>Save correction</button>
            <button onClick={() => setLines([...lines, {}])}>Add line</button>
            <button onClick={() => { setEdit(false); setFields(d.invoice); setLines(d.lines); }}>Cancel</button>
          </div>
        </>
      ) : (
        <Table rows={d.lines} empty="No lines were read." columns={COLUMNS.map(([k, t, type]) => [t, (l) => (k === "quantity" ? number(l[k]) : type ? money(l[k]) : l[k] ?? "–"), type && "right"])} />
      )}
    </Panel>
  );
}

function Posting({ d }) {
  const [preview, setPreview] = useState();
  const load = () => api(`/invoices/${d.invoice.invoice_id}/posting-preview`).then((data) => setPreview({ data }), (e) => setPreview({ error: e.message }));
  return (
    <Panel title="SAP posting preview" note="What transaction MIRO would book. Nothing is sent." action={!preview && <button onClick={load}>Show</button>}>
      {preview && <Loading state={preview}>{(p) => (
        <>
          <Table rows={p.journal} columns={[
            ["Key", (j) => j.posting_key], ["Account", (j) => <>{j.account}<small className="block">{j.name}</small></>],
            ["Debit", (j) => (j.amount > 0 ? money(j.amount) : ""), "right"], ["Credit", (j) => (j.amount < 0 ? money(-j.amount) : ""), "right"],
            ["Why", (j) => <small>{j.why}</small>],
          ]} />
          <details><summary>Request for {p.entity}</summary><pre>{JSON.stringify(p.request, null, 2)}</pre></details>
        </>
      )}</Loading>}
    </Panel>
  );
}
