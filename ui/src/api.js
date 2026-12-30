let demoUser = localStorage.getItem("demoUser") || "";

export function setDemoUser(name) {
  demoUser = name;
  localStorage.setItem("demoUser", name);
}

export async function api(path, { method = "GET", body, form, blob } = {}) {
  const headers = {};
  if (demoUser) headers["X-Demo-User"] = demoUser;
  if (body) headers["Content-Type"] = "application/json";
  const answer = await fetch(`/api${path}`, { method, headers, body: form ?? (body && JSON.stringify(body)) })
    .catch(() => { throw new Error("The server cannot be reached. Reload the page; you may have to sign in again."); });
  if (answer.ok) return blob ? answer.blob() : answer.json();
  const error = await answer.json().catch(() => ({}));
  const detail = Array.isArray(error.detail) ? error.detail.map((d) => `${d.loc?.at(-1)}: ${d.msg}`).join(", ") : error.detail;
  throw new Error(detail || `The server answered ${answer.status}.`);
}

export const money = (value, currency) =>
  value == null ? "–" : `${Number(value).toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}${currency ? ` ${currency}` : ""}`;
export const number = (value) => (value == null ? "–" : Number(value).toLocaleString("en-GB", { maximumFractionDigits: 3 }));
export const day = (value) => (value ? new Date(value).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) : "–");
export const time = (value) => new Date(value).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
