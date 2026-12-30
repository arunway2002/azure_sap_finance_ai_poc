import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

export function useData(path) {
  const [state, setState] = useState({ loading: true });
  const load = useCallback(() => {
    let current = true;
    api(path).then((data) => current && setState({ data }), (error) => current && setState({ error: error.message }));
    return () => { current = false; };
  }, [path]);
  useEffect(() => { setState({ loading: true }); return load(); }, [load]);
  return { ...state, reload: load, setData: (data) => setState({ data }) };
}

export function Loading({ state, children }) {
  if (state.error) return <p className="message error" role="alert">{state.error}</p>;
  if (!state.data) return <p className="muted">Loading…</p>;
  return children(state.data);
}

const LABEL = {
  READY_TO_POST: ["Ready to post", "good"], NEEDS_REVIEW: ["Needs review", "warn"], BLOCKED: ["Blocked", "bad"], POSTED: ["Posted in SAP", "done"],
  FAILED: ["Reading failed", "bad"], UPLOADED: ["Being read", "idle"],
  APPROVED: ["Approved", "good"], REJECTED: ["Rejected", "bad"], CORRECTED: ["Corrected", "idle"], COMMENT: ["Comment", "idle"],
};

export function Badge({ value }) {
  const [text, tone] = LABEL[value] ?? [value, "idle"];
  return <span className={`badge ${tone}`}>{text}</span>;
}

/** columns: [title, row => cell, "right"?] */
export function Table({ columns, rows, empty = "Nothing here yet.", rowKey, onRow }) {
  if (!rows.length) return <p className="muted">{empty}</p>;
  return (
    <div className="scroll">
      <table>
        <thead><tr>{columns.map(([title, , align]) => <th key={title} className={align}>{title}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={rowKey ? rowKey(row) : i} className={onRow?.(row) ? "link" : undefined} onClick={onRow?.(row) || undefined}>
              {columns.map(([title, cell, align]) => <td key={title} className={align}>{cell(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Panel({ title, note, action, children }) {
  return (
    <section className="panel">
      {title && <header><div><h2>{title}</h2>{note && <p className="muted">{note}</p>}</div>{action}</header>}
      {children}
    </section>
  );
}
