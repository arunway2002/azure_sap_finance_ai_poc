import { useState } from "react";
import { api, day, money, number, time } from "./api.js";
import { Badge, Loading, Panel, Table, useData } from "./parts.jsx";

const MOVEMENTS = { 101: "Goods receipt", 102: "Reversal of receipt", 122: "Return to supplier" };

export default function Sap({ order }) {
  return order ? <Flow order={order} /> : <><Orders /><Payables /><Live /><Runs /></>;
}

function Orders() {
  const orders = useData("/sap/orders");
  return (
    <Panel title="Purchase orders" note="Copied from SAP. Open one to see its purchase-to-pay flow.">
      <Loading state={orders}>{(rows) => <Table rows={rows} rowKey={(o) => o.purchase_order} onRow={(o) => () => { location.hash = `#/sap/${o.purchase_order}`; }} columns={[
        ["Order", (o) => <a href={`#/sap/${o.purchase_order}`}>{o.purchase_order}</a>], ["Date", (o) => day(o.purchase_order_date)],
        ["Supplier", (o) => <>{o.supplier_name}<small className="block">{o.supplier}</small></>], ["Net value", (o) => money(o.net_value, o.document_currency), "right"],
        ["Received", (o) => (o.fully_received ? "Complete" : "Open")], ["Invoiced", (o) => (o.fully_invoiced ? "Complete" : "Open")],
      ]} />}</Loading>
    </Panel>
  );
}

function Flow({ order }) {
  const flow = useData(`/sap/orders/${order}`);
  return (
    <Loading state={flow}>{(f) => (
      <>
        <div className="title"><a href="#/sap">All orders</a><h1>Purchase order {order}</h1>
          <p className="muted">{f.order.supplier_name} ({f.order.supplier}), {day(f.order.purchase_order_date)}, payment terms {f.order.payment_terms}{(f.order.posting_is_blocked || f.order.payment_is_blocked) && ", supplier is blocked"}</p></div>
        <Panel title="1. Order" note="ME23N, tables EKKO and EKPO">
          <Table rows={f.items} columns={[["Item", (i) => i.purchase_order_item], ["Text", (i) => i.item_text], ["Price", (i) => money(i.unit_price), "right"],
            ["Ordered", (i) => number(i.order_quantity), "right"], ["Received", (i) => number(i.received_quantity), "right"], ["Invoiced", (i) => number(i.invoiced_quantity), "right"]]} />
        </Panel>
        <Panel title="2. Goods movements" note="MIGO, table MATDOC. Books stock against GR/IR.">
          <Table rows={f.goods_movements} empty="Nothing received yet." columns={[["Document", (g) => g.material_document], ["Movement", (g) => `${g.movement_type} ${MOVEMENTS[g.movement_type] ?? ""}`],
            ["Item", (g) => g.purchase_order_item], ["Quantity", (g) => `${number(g.quantity)} ${g.quantity_unit}`, "right"]]} />
        </Panel>
        <Panel title="3. Invoices in SAP" note="MIR4, tables RBKP and RSEG. Books GR/IR against the supplier.">
          <Table rows={f.sap_invoices} empty="No invoice posted yet." columns={[["Document", (i) => `${i.supplier_invoice} / ${i.fiscal_year}`], ["Supplier's number", (i) => i.invoice_id ? <a href={`#/invoices/${i.invoice_id}`}>{i.supplier_reference}</a> : i.supplier_reference],
            ["Item", (i) => i.purchase_order_item], ["Quantity", (i) => number(i.quantity), "right"], ["Amount", (i) => money(i.item_amount), "right"], ["Reversed", (i) => (i.is_reversed ? "Yes" : "")]]} />
        </Panel>
        <Panel title="Received by this app">
          <Table rows={f.app_invoices} empty="No PDF for this order." columns={[["Invoice", (i) => <a href={`#/invoices/${i.invoice_id}`}>{i.invoice_number ?? "Number not read"}</a>], ["Gross", (i) => money(i.gross_amount, i.currency), "right"], ["Result", (i) => <Badge value={i.decision} />]]} />
        </Panel>
      </>
    )}</Loading>
  );
}

function Payables() {
  const payables = useData("/sap/payables");
  return (
    <Panel title="Payables by due date" note="Invoices posted in SAP, similar to FBL1N. Payments are not part of the data.">
      <Loading state={payables}>{(rows) => <Table rows={rows} columns={[
        ["Document", (p) => `${p.supplier_invoice} / ${p.fiscal_year}`], ["Supplier", (p) => p.supplier_name], ["Supplier's number", (p) => p.supplier_reference],
        ["Amount", (p) => money(p.gross_amount, p.document_currency), "right"], ["Due", (p) => day(p.due_date)],
        ["Days left", (p) => (p.days_left < 0 ? <span className="low">{-p.days_left} late</span> : p.days_left), "right"],
      ]} />}</Loading>
    </Panel>
  );
}

function Live() {
  const catalog = useData("/sap/catalog");
  const [choice, setChoice] = useState({ name: "purchase-orders", source: "default" });
  const [result, setResult] = useState();
  const [busy, setBusy] = useState(false);
  async function read() {
    setBusy(true);
    try { setResult({ data: await api(`/sap/live/${choice.name}?source=${choice.source}&top=10`) }); } catch (e) { setResult({ error: e.message }); }
    setBusy(false);
  }
  return (
    <Panel title="Read SAP live" note="Shows rows straight from the SAP API. The sandbox needs your own key from api.sap.com.">
      <Loading state={catalog}>{(entities) => {
        const picked = entities.find((e) => e.name === choice.name);
        return (
          <>
            <div className="buttons">
              <label>Source <select value={choice.source} onChange={(e) => setChoice({ ...choice, source: e.target.value })}><option value="default">Configured SAP system</option><option value="sandbox">SAP API sandbox</option></select></label>
              <label>Data <select value={choice.name} onChange={(e) => setChoice({ ...choice, name: e.target.value })}>{entities.map((e) => <option key={e.name} value={e.name}>{e.description}{e.simulator ? "" : " (sandbox only)"}</option>)}</select></label>
              <button className="primary" disabled={busy} onClick={read}>{busy ? "Reading…" : "Read"}</button>
            </div>
            <p className="muted">Transaction {picked.transaction}, table {picked.table}, API {picked.entity}</p>
          </>
        );
      }}</Loading>
      {result && <Loading state={result}>{(r) => <><p className="muted">From {r.address}</p><Table rows={r.rows} empty="SAP returned no rows." columns={r.fields.map((f) => [f, (row) => String(row[f] ?? "")])} /></>}</Loading>}
    </Panel>
  );
}

function Runs() {
  const runs = useData("/sap/runs");
  const [state, setState] = useState({});
  async function refresh() {
    setState({ busy: true });
    try { await api("/sap/refresh", { method: "POST" }); setState({}); } catch (e) { setState({ error: e.message }); }
    runs.reload();
  }
  return (
    <Panel title="SAP extracts" action={<button disabled={state.busy} onClick={refresh}>{state.busy ? "Loading…" : "Load SAP data now"}</button>}>
      {state.error && <p className="message error" role="alert">{state.error}</p>}
      <Loading state={runs}>{(rows) => <Table rows={rows} columns={[["Started", (r) => time(r.started_at)], ["Source", (r) => r.sap_mode], ["Status", (r) => r.status],
        ["Rows", (r) => (r.rows_loaded ? Object.values(r.rows_loaded).reduce((a, b) => a + b, 0) : "–"), "right"], ["Error", (r) => r.error_message ?? ""]]} />}</Loading>
    </Panel>
  );
}
