import { useEffect, useRef, useState } from "react";
import { api, money, time } from "./api.js";
import { Badge, Loading, Panel, Table, useData } from "./parts.jsx";

const TILES = [["READY_TO_POST", "Ready to post"], ["NEEDS_REVIEW", "Needs review"], ["BLOCKED", "Blocked"], ["POSTED", "Posted in SAP"]];

export default function Invoices({ me }) {
  const list = useData("/invoices");
  const [filter, setFilter] = useState(null);
  const [upload, setUpload] = useState({ busy: false, messages: [] });
  const input = useRef();

  // In Azure a job reads the PDF, so the page looks again until it is done.
  const waiting = list.data?.some((d) => d.document_status === "UPLOADED");
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(list.reload, 4000);
    return () => clearInterval(timer);
  }, [waiting, list.reload]);

  async function send(files) {
    setUpload({ busy: true, messages: [] });
    const messages = [];
    for (const file of files) {
      const form = new FormData();
      form.append("file", file);
      try { await api("/invoices", { method: "POST", form }); } catch (e) { messages.push(`${file.name}: ${e.message}`); }
    }
    setUpload({ busy: false, messages });
    input.current.value = "";
    list.reload();
  }

  async function retry(id) {
    try { await api(`/documents/${id}/retry`, { method: "POST" }); } catch (e) { setUpload({ busy: false, messages: [e.message] }); }
    list.reload();
  }

  async function download() {
    const url = URL.createObjectURL(await api("/reports/invoices.csv", { blob: true }));
    Object.assign(document.createElement("a"), { href: url, download: "invoices.csv" }).click();
    URL.revokeObjectURL(url);
  }

  return (
    <Loading state={list}>{(rows) => (
      <>
        <div className="tiles">
          {TILES.map(([key, title]) => {
            const hits = rows.filter((r) => r.decision === key);
            return (
              <button key={key} className="tile" aria-pressed={filter === key} onClick={() => setFilter(filter === key ? null : key)}>
                <span>{title}</span><strong>{hits.length}</strong>
                <small>{money(hits.filter((r) => r.currency === "EUR").reduce((sum, r) => sum + Number(r.gross_amount ?? 0), 0), "EUR")}</small>
              </button>
            );
          })}
        </div>
        <Panel
          title={filter ? TILES.find(([k]) => k === filter)[1] : "All invoices"}
          note={me && `PDFs are read by: ${me.reader}`}
          action={
            <div className="buttons">
              <button onClick={download} disabled={!rows.length}>Download CSV</button>
              <label className={`button primary ${upload.busy ? "off" : ""}`}>
                {upload.busy ? "Uploading…" : "Upload PDFs"}
                <input ref={input} type="file" accept="application/pdf" multiple disabled={upload.busy} onChange={(e) => send([...e.target.files])} />
              </label>
            </div>
          }
        >
          {upload.messages.map((m) => <p key={m} className="message error" role="alert">{m}</p>)}
          <Table
            rows={rows.filter((r) => !filter || r.decision === filter)}
            rowKey={(r) => r.document_id}
            empty="No invoices. Upload the PDFs from test_data/invoices to start."
            onRow={(r) => r.invoice_id && (() => { location.hash = `#/invoices/${r.invoice_id}`; })}
            columns={[
              ["Invoice", (r) => r.invoice_id ? <a href={`#/invoices/${r.invoice_id}`}>{r.invoice_number ?? "Number not read"}</a> : r.file_name],
              ["Supplier", (r) => r.supplier_name ?? "–"],
              ["Order", (r) => r.purchase_order ?? "–"],
              ["Gross", (r) => money(r.gross_amount, r.currency), "right"],
              ["Result", (r) => <Badge value={r.decision ?? r.document_status} />],
              ["Reasons", (r) => r.document_status === "FAILED"
                ? <>{r.error_message} <button onClick={() => retry(r.document_id)}>Read again</button></>
                : <small>{r.finding_codes}</small>],
              ["Last step", (r) => r.last_action && r.decision !== "POSTED" ? <Badge value={r.last_action} /> : ""],
              ["Uploaded", (r) => <small>{time(r.uploaded_at)}<br />{r.uploaded_by}</small>],
            ]}
          />
        </Panel>
      </>
    )}</Loading>
  );
}
