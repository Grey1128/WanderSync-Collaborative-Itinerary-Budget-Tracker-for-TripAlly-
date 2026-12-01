// Thin REST client for the WanderSync Flask API.
const BASE = import.meta.env?.VITE_API_URL || "";

let token = localStorage.getItem("wandersync.token") || "";

export function setToken(t) {
  token = t || "";
  if (t) localStorage.setItem("wandersync.token", t);
  else localStorage.removeItem("wandersync.token");
}

export const hasToken = () => Boolean(token);

export async function raw(method, path, body) {
  return fetch(`${BASE}/api${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export async function call(method, path, body) {
  const res = await raw(method, path, body);
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) setToken("");
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

export async function download(path, filename) {
  const res = await raw("GET", path);
  if (!res.ok) throw new Error(`Export failed (${res.status})`);
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  URL.revokeObjectURL(url);
}

export const api = {
  register: (b) => call("POST", "/auth/register", b),
  login: (b) => call("POST", "/auth/login", b),
  me: () => call("GET", "/me"),
  notifications: () => call("GET", "/me/notifications"),
  currencies: () => call("GET", "/currencies"),
  trips: () => call("GET", "/trips"),
  createTrip: (b) => call("POST", "/trips", b),
  trip: (id) => call("GET", `/trips/${id}`),
  join: (code) => call("POST", "/trips/join", { code }),
  invite: (id, email) => call("POST", `/trips/${id}/invite`, { email }),
  addItem: (id, b) => call("POST", `/trips/${id}/items`, b),
  updateItem: (id, itemId, b) => call("PATCH", `/trips/${id}/items/${itemId}`, b),
  deleteItem: (id, itemId) => call("DELETE", `/trips/${id}/items/${itemId}`),
  reorder: (id, day, itemIds) => call("PUT", `/trips/${id}/days/${day}/order`, { item_ids: itemIds }),
  deleteExpense: (id, eid) => call("DELETE", `/trips/${id}/expenses/${eid}`),
  balance: (id) => call("GET", `/trips/${id}/balance`),
  coachTrips: (params) => call("GET", `/coach/trips?${new URLSearchParams(params)}`),
};
