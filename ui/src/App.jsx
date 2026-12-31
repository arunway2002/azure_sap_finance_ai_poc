import { useEffect, useState } from "react";
import { api, setDemoUser } from "./api.js";
import AgentRuns from "./AgentRuns.jsx";
import Assistant from "./Assistant.jsx";
import Invoice from "./Invoice.jsx";
import Invoices from "./Invoices.jsx";
import Sap from "./Sap.jsx";

const PAGES = [["invoices", "Invoices"], ["sap", "SAP"], ["assistant", "Policy assistant"]];

export default function App() {
  const [route, setRoute] = useState(location.hash.slice(2) || "invoices");
  const [me, setMe] = useState();
  const [error, setError] = useState();
  const [agents, setAgents] = useState();
  const loadMe = () => api("/me").then(setMe, (e) => setError(e.message));

  useEffect(() => {
    const change = () => { setRoute(location.hash.slice(2) || "invoices"); window.scrollTo(0, 0); };
    addEventListener("hashchange", change);
    loadMe();
    api("/agent/info").then(setAgents, () => {});       // the menu entry is there only when the agents are switched on
    return () => removeEventListener("hashchange", change);
  }, []);

  const [page, id] = route.split("/");
  return (
    <>
      <header className="top">
        <a className="brand" href="#/invoices">Invoice check</a>
        <nav aria-label="Main">
          {[...PAGES, ...(agents?.enabled ? [["agents", "Agent runs"]] : [])].map(([key, title]) => <a key={key} href={`#/${key}`} aria-current={page === key ? "page" : undefined}>{title}</a>)}
        </nav>
        {me && (
          <div className="user">
            {me.demo_users.length > 0 ? (
              <label>Acting as{" "}
                <select value={me.user} onChange={(e) => { setDemoUser(e.target.value); loadMe(); }}>
                  {!me.demo_users.some((u) => u.user_name === me.user) && <option value={me.user}>{me.user}</option>}
                  {me.demo_users.map((u) => <option key={u.user_name} value={u.user_name}>{u.user_name}, {u.approver_role}</option>)}
                </select>
              </label>
            ) : <span>{me.user}, {me.role}</span>}
            {location.hostname.endsWith(".azurecontainerapps.io") && <>{" "}<a href="/.auth/logout">Sign out</a></>}
          </div>
        )}
      </header>
      <main>
        {error && <p className="message error" role="alert">{error}</p>}
        {page === "invoices" && (id ? <Invoice key={id} id={id} me={me} /> : <Invoices me={me} />)}
        {page === "sap" && <Sap order={id} />}
        {page === "assistant" && <Assistant invoiceId={id} />}
        {page === "agents" && agents && <AgentRuns id={id} info={agents} />}
      </main>
    </>
  );
}
