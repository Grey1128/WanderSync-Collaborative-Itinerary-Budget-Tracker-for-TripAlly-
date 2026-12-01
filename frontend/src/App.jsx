import { useCallback, useEffect, useMemo, useState } from "react";
import { api, download, hasToken, raw, setToken } from "./api.js";
import { createQueue } from "./offlineQueue.js";

const CATEGORIES = ["attraction", "transport", "accommodation", "food", "other"];

// One shared offline queue for the app; it posts to /api/expenses.
const queue = createQueue({
  storage: localStorage,
  isOnline: () => navigator.onLine,
  send: (e) => raw("POST", "/expenses", e),
  onChange: (items) => window.dispatchEvent(new CustomEvent("queue", { detail: items })),
});

function useOnline() {
  const [online, setOnline] = useState(navigator.onLine);
  const [pending, setPending] = useState(queue.pending().length);
  useEffect(() => {
    const up = () => { setOnline(true); queue.flush(); };
    const down = () => setOnline(false);
    const q = (e) => setPending(e.detail.filter((x) => !x.failed).length);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    window.addEventListener("queue", q);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
      window.removeEventListener("queue", q);
    };
  }, []);
  return { online, pending };
}

const money = (v, ccy) => {
  const n = Number(v);
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: ccy }).format(n);
  } catch {
    return `${n.toFixed(2)} ${ccy}`;
  }
};

export default function App() {
  const [user, setUser] = useState(null);
  const [tripId, setTripId] = useState(null);
  const [error, setError] = useState("");
  const { online, pending } = useOnline();

  useEffect(() => {
    if (hasToken()) api.me().then((d) => setUser(d.user)).catch(() => setToken(""));
    const m = location.pathname.match(/^\/join\/(\w+)/);
    if (m) sessionStorage.setItem("wandersync.join", m[1]);
  }, []);

  useEffect(() => {
    const code = sessionStorage.getItem("wandersync.join");
    if (user && code) {
      sessionStorage.removeItem("wandersync.join");
      history.replaceState(null, "", "/");
      api.join(code).then((t) => setTripId(t.id)).catch((e) => setError(e.message));
    }
  }, [user]);

  const logout = () => { setToken(""); setUser(null); setTripId(null); };

  return (
    <div className="shell">
      <header className="topbar">
        <button className="brand" onClick={() => setTripId(null)} aria-label="All trips">
          WanderSync
        </button>
        <div className="status">
          {!online && <span className="pill offline">Offline</span>}
          {pending > 0 && <span className="pill">{pending} expense{pending > 1 ? "s" : ""} waiting to sync</span>}
          {user && <span className="who">{user.display_name}{user.role === "coach" ? " (coach)" : ""}</span>}
          {user && <button className="ghost" onClick={logout}>Sign out</button>}
        </div>
      </header>
      {error && <p className="error" role="alert" onClick={() => setError("")}>{error}</p>}
      <main>
        {!user && <Auth onAuthed={setUser} />}
        {user && !tripId && user.role === "coach" && <CoachDashboard onOpen={setTripId} />}
        {user && !tripId && user.role !== "coach" && <TripList onOpen={setTripId} />}
        {user && tripId && <TripView id={tripId} user={user} />}
      </main>
    </div>
  );
}

function Auth({ onAuthed }) {
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({ email: "", password: "", display_name: "", role: "traveller" });
  const [err, setErr] = useState("");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault();
    try {
      const d = mode === "login" ? await api.login(form) : await api.register(form);
      setToken(d.token);
      onAuthed(d.user);
    } catch (x) { setErr(x.message); }
  };
  return (
    <section className="auth">
      <h1>Plan the trip together.<br />Split it fairly.</h1>
      <p className="lede">Shared day-by-day plans and live balances in any currency.</p>
      <form onSubmit={submit} className="stack">
        {mode === "register" && <label>Your name<input required value={form.display_name} onChange={set("display_name")} /></label>}
        <label>Email<input type="email" required autoComplete="email" value={form.email} onChange={set("email")} /></label>
        <label>Password<input type="password" required minLength={mode === "register" ? 10 : 1}
          autoComplete={mode === "login" ? "current-password" : "new-password"} value={form.password} onChange={set("password")} /></label>
        {mode === "register" && (
          <label>I am a
            <select value={form.role} onChange={set("role")}>
              <option value="traveller">Traveller</option>
              <option value="coach">Trip coach (leader, teacher or agent)</option>
            </select>
          </label>)}
        {err && <p className="error" role="alert">{err}</p>}
        <button className="primary">{mode === "login" ? "Sign in" : "Create account"}</button>
        <button type="button" className="link" onClick={() => { setMode(mode === "login" ? "register" : "login"); setErr(""); }}>
          {mode === "login" ? "New here? Create an account" : "Already have an account? Sign in"}
        </button>
      </form>
    </section>
  );
}

function TripList({ onOpen }) {
  const [trips, setTrips] = useState(null);
  const [code, setCode] = useState("");
  const [err, setErr] = useState("");
  const [creating, setCreating] = useState(false);
  const load = () => api.trips().then(setTrips).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const join = async (e) => {
    e.preventDefault();
    try { onOpen((await api.join(code.trim().split("/").pop())).id); } catch (x) { setErr(x.message); }
  };
  return (
    <section>
      <div className="row between">
        <h1>Your trips</h1>
        <button className="primary" onClick={() => setCreating(!creating)}>{creating ? "Close" : "New trip"}</button>
      </div>
      {creating && <NewTrip onCreated={(t) => onOpen(t.id)} />}
      {err && <p className="error">{err}</p>}
      {trips && trips.length === 0 && !creating && <p className="empty">No trips yet. Start one, or paste an invite link below.</p>}
      <ul className="trips">
        {trips?.map((t) => (
          <li key={t.id}>
            <button className="trip-card" onClick={() => onOpen(t.id)}>
              <strong>{t.name}</strong>
              <span>{t.start_date} to {t.end_date}</span>
              <Meter spent={t.total_spent} budget={t.budget} ccy={t.base_currency} health={t.budget_health} />
            </button>
          </li>
        ))}
      </ul>
      <form className="row join" onSubmit={join}>
        <input placeholder="Invite link or code" value={code} onChange={(e) => setCode(e.target.value)} aria-label="Invite link or code" />
        <button>Join trip</button>
      </form>
    </section>
  );
}

function NewTrip({ onCreated }) {
  const [ccys, setCcys] = useState(["AUD"]);
  const [f, setF] = useState({ name: "", base_currency: "AUD", start_date: "", end_date: "", budget: "" });
  const [err, setErr] = useState("");
  useEffect(() => { api.currencies().then(setCcys).catch(() => {}); }, []);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault();
    try { onCreated(await api.createTrip({ ...f, budget: f.budget || 0 })); } catch (x) { setErr(x.message); }
  };
  return (
    <form className="panel grid2" onSubmit={submit}>
      <label className="span2">Trip name<input required value={f.name} onChange={set("name")} placeholder="Tokyo 2025" /></label>
      <label>Starts<input type="date" required value={f.start_date} onChange={set("start_date")} /></label>
      <label>Ends<input type="date" required value={f.end_date} onChange={set("end_date")} /></label>
      <label>Home currency<CurrencySelect list={ccys} value={f.base_currency} onChange={set("base_currency")} /></label>
      <label>Group budget<input type="number" min="0" step="0.01" value={f.budget} onChange={set("budget")} /></label>
      {err && <p className="error span2">{err}</p>}
      <button className="primary span2">Create trip</button>
    </form>
  );
}

const CurrencySelect = ({ list, ...p }) => (
  <select {...p}>{list.map((c) => <option key={c}>{c}</option>)}</select>
);

function Meter({ spent, budget, ccy, health }) {
  const pct = Number(budget) > 0 ? Math.min(100, (Number(spent) / Number(budget)) * 100) : 0;
  return (
    <span className={`meter ${health}`}>
      <span className="bar"><span style={{ width: `${pct}%` }} /></span>
      <span>{money(spent, ccy)}{Number(budget) > 0 && ` of ${money(budget, ccy)}`}</span>
    </span>
  );
}

function TripView({ id, user }) {
  const [trip, setTrip] = useState(null);
  const [tab, setTab] = useState("plan");
  const [err, setErr] = useState("");
  const load = useCallback(() => api.trip(id).then(setTrip).catch((e) => setErr(e.message)), [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { const h = () => load(); window.addEventListener("queue", h); return () => window.removeEventListener("queue", h); }, [load]);
  if (err) return <p className="error">{err}</p>;
  if (!trip) return <p className="empty">Loading trip…</p>;
  const isCoach = user.role === "coach";
  const tabs = isCoach ? ["plan", "money"] : ["plan", "spend", "money", "people"];
  const labels = { plan: "Itinerary", spend: "Add expense", money: "Balances", people: "People" };
  return (
    <section>
      <div className="trip-head">
        <h1>{trip.name}</h1>
        <p>{trip.start_date} to {trip.end_date} · {trip.days} days · {trip.members.length} travellers</p>
        <Meter spent={trip.total_spent} budget={trip.budget} ccy={trip.base_currency} health={trip.budget_health} />
      </div>
      <nav className="tabs" role="tablist">
        {tabs.map((t) => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{labels[t]}</button>)}
      </nav>
      {tab === "plan" && <Itinerary trip={trip} reload={load} readOnly={isCoach} />}
      {tab === "spend" && <ExpenseForm trip={trip} user={user} onDone={() => { load(); setTab("money"); }} />}
      {tab === "money" && <Balances trip={trip} user={user} reload={load} />}
      {tab === "people" && <People trip={trip} />}
    </section>
  );
}

function Itinerary({ trip, reload, readOnly }) {
  const [drag, setDrag] = useState(null);
  const [draft, setDraft] = useState({ day: 1, title: "", category: "attraction", start_time: "" });
  const [err, setErr] = useState("");
  const byDay = useMemo(() => {
    const m = {};
    for (let d = 1; d <= trip.days; d++) m[d] = [];
    trip.items.forEach((i) => m[i.day]?.push(i));
    return m;
  }, [trip]);

  const dropOn = async (day, beforeId) => {
    if (!drag) return;
    const ids = byDay[day].map((i) => i.id).filter((x) => x !== drag);
    const at = beforeId ? ids.indexOf(beforeId) : ids.length;
    ids.splice(at < 0 ? ids.length : at, 0, drag);
    setDrag(null);
    try { await api.reorder(trip.id, day, ids); reload(); } catch (e) { setErr(e.message); }
  };
  const move = async (item, delta) => {
    const ids = byDay[item.day].map((i) => i.id);
    const i = ids.indexOf(item.id);
    const j = i + delta;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    await api.reorder(trip.id, item.day, ids);
    reload();
  };
  const add = async (e) => {
    e.preventDefault();
    try {
      await api.addItem(trip.id, { ...draft, day: Number(draft.day), start_time: draft.start_time || null });
      setDraft({ ...draft, title: "", start_time: "" });
      reload();
    } catch (x) { setErr(x.message); }
  };

  return (
    <div>
      {!readOnly && (
        <form className="row add-item" onSubmit={add}>
          <select aria-label="Day" value={draft.day} onChange={(e) => setDraft({ ...draft, day: e.target.value })}>
            {Object.keys(byDay).map((d) => <option key={d} value={d}>Day {d}</option>)}
          </select>
          <input type="time" aria-label="Time" value={draft.start_time} onChange={(e) => setDraft({ ...draft, start_time: e.target.value })} />
          <input required placeholder="What's the plan?" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} aria-label="Item title" />
          <select aria-label="Category" value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })}>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
          <button className="primary">Add stop</button>
        </form>
      )}
      {err && <p className="error">{err}</p>}
      <div className="days">
        {Object.entries(byDay).map(([day, items]) => (
          <section key={day} className="day" onDragOver={(e) => e.preventDefault()} onDrop={() => dropOn(Number(day), null)}>
            <h3>Day {day}</h3>
            <ol className="line">
              {items.length === 0 && <li className="stop empty-stop">Drop a stop here</li>}
              {items.map((i) => (
                <li key={i.id} className={`stop cat-${i.category}`} draggable={!readOnly}
                  onDragStart={() => setDrag(i.id)} onDragEnd={() => setDrag(null)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => { e.stopPropagation(); dropOn(Number(day), i.id); }}>
                  <span className="dot" aria-hidden />
                  <span className="stop-body">
                    <span className="time">{i.start_time || ""}</span>
                    <strong>{i.title}</strong>
                    <span className="cat">{i.category}</span>
                  </span>
                  {!readOnly && (
                    <span className="stop-actions">
                      <button className="icon" aria-label={`Move ${i.title} up`} onClick={() => move(i, -1)}>↑</button>
                      <button className="icon" aria-label={`Move ${i.title} down`} onClick={() => move(i, 1)}>↓</button>
                      <button className="icon" aria-label={`Remove ${i.title}`} onClick={() => api.deleteItem(trip.id, i.id).then(reload)}>×</button>
                    </span>
                  )}
                </li>
              ))}
            </ol>
          </section>
        ))}
      </div>
    </div>
  );
}

function ExpenseForm({ trip, user, onDone }) {
  const [ccys, setCcys] = useState([trip.base_currency]);
  const [f, setF] = useState({ description: "", amount: "", currency: trip.base_currency, split_type: "equal", payer_id: user.id, personal: false });
  const [weights, setWeights] = useState(Object.fromEntries(trip.members.map((m) => [m.id, ""])));
  const [included, setIncluded] = useState(Object.fromEntries(trip.members.map((m) => [m.id, true])));
  const [msg, setMsg] = useState("");
  useEffect(() => { api.currencies().then(setCcys).catch(() => {}); }, []);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const submit = async (e) => {
    e.preventDefault();
    const people = trip.members.filter((m) => included[m.id]);
    const w = f.split_type === "equal"
      ? Object.fromEntries(people.map((m) => [m.id, 1]))
      : Object.fromEntries(people.map((m) => [m.id, weights[m.id] || 0]));
    await queue.add({ trip_id: trip.id, ...f, weights: f.personal ? undefined : w });
    if (navigator.onLine && queue.pending().length === 0 && queue.failed().length === 0) onDone();
    else if (queue.failed().length) setMsg(`Rejected by server (${queue.failed().at(-1).failed}). Check the split.`);
    else setMsg("Saved on this device. It will sync when you're back online.");
  };
  const unit = { percent: "%", shares: "shares", exact: f.currency }[f.split_type];

  return (
    <form className="panel grid2" onSubmit={submit}>
      <label className="span2">What was it?<input required value={f.description} onChange={set("description")} placeholder="Sushi dinner" /></label>
      <label>Amount<input required type="number" min="0.001" step="any" value={f.amount} onChange={set("amount")} /></label>
      <label>Currency<CurrencySelect list={ccys} value={f.currency} onChange={set("currency")} /></label>
      <label>Paid by
        <select value={f.payer_id} onChange={set("payer_id")}>{trip.members.map((m) => <option key={m.id} value={m.id}>{m.display_name}</option>)}</select>
      </label>
      <label className="check"><input type="checkbox" checked={f.personal} onChange={set("personal")} /> Personal, not shared</label>
      {!f.personal && (
        <fieldset className="span2">
          <legend>Split</legend>
          <div className="seg" role="radiogroup">
            {["equal", "percent", "shares", "exact"].map((s) => (
              <label key={s} className={f.split_type === s ? "on" : ""}>
                <input type="radio" name="split" value={s} checked={f.split_type === s} onChange={set("split_type")} />{s === "exact" ? "amounts" : s}
              </label>))}
          </div>
          {trip.members.map((m) => (
            <div key={m.id} className="row split-row">
              <label className="check"><input type="checkbox" checked={included[m.id]} onChange={(e) => setIncluded({ ...included, [m.id]: e.target.checked })} />{m.display_name}</label>
              {f.split_type !== "equal" && included[m.id] && (
                <span className="row"><input type="number" min="0" step="any" aria-label={`${m.display_name} ${unit}`} value={weights[m.id]} onChange={(e) => setWeights({ ...weights, [m.id]: e.target.value })} /> {unit}</span>)}
            </div>
          ))}
        </fieldset>
      )}
      {msg && <p className="note span2">{msg}</p>}
      <button className="primary span2">Save expense</button>
    </form>
  );
}

function Balances({ trip, user, reload }) {
  const [b, setB] = useState(null);
  useEffect(() => { api.balance(trip.id).then(setB); }, [trip]);
  const name = (id) => trip.members.find((m) => m.id === id)?.display_name || "Someone";
  if (!b) return <p className="empty">Working out balances…</p>;
  return (
    <div className="money">
      <div className="ledger">
        {Object.entries(b.balances).map(([uid, v]) => (
          <div key={uid} className={`ticket ${Number(v) < 0 ? "owes" : Number(v) > 0 ? "owed" : ""}`}>
            <span>{name(uid)}{uid === user.id ? " (you)" : ""}</span>
            <strong>{money(v, b.base_currency)}</strong>
            <small>{Number(v) < 0 ? "owes the group" : Number(v) > 0 ? "is owed" : "all square"}</small>
          </div>))}
      </div>
      {b.settlements.length > 0 && (
        <>
          <h3>To settle up</h3>
          <ul className="settle">{b.settlements.map((s, i) => <li key={i}>{name(s.from)} pays {name(s.to)} <strong>{money(s.amount, b.base_currency)}</strong></li>)}</ul>
        </>)}
      <h3>Expenses</h3>
      {trip.expenses.length === 0 && <p className="empty">No expenses yet.</p>}
      <table className="exp">
        <tbody>
          {[...trip.expenses].reverse().map((e) => (
            <tr key={e.id}>
              <td>{e.description}<small>{name(e.payer_id)} paid · {e.is_personal ? "personal" : e.split_type}</small></td>
              <td className="num">{money(e.amount, e.currency)}{e.currency !== trip.base_currency && <small>{money(e.amount_base, trip.base_currency)}</small>}</td>
              <td>{(e.payer_id === user.id || trip.owner_id === user.id) && user.role !== "coach" &&
                <button className="icon" aria-label={`Delete ${e.description}`} onClick={() => api.deleteExpense(trip.id, e.id).then(reload)}>×</button>}</td>
            </tr>))}
        </tbody>
      </table>
    </div>
  );
}

function People({ trip }) {
  const [email, setEmail] = useState("");
  const [link, setLink] = useState("");
  const invite = async (e) => { e.preventDefault(); setLink((await api.invite(trip.id, email)).link); };
  const shareLink = `${location.origin}/join/${trip.invite_code}`;
  return (
    <div className="panel">
      <ul className="people">{trip.members.map((m) => <li key={m.id}>{m.display_name}</li>)}</ul>
      <p>Share this link with your group or your trip coach:</p>
      <p className="row"><code>{shareLink}</code><button onClick={() => navigator.clipboard?.writeText(shareLink)}>Copy link</button></p>
      <form className="row" onSubmit={invite}>
        <input type="email" required placeholder="friend@example.com" value={email} onChange={(e) => setEmail(e.target.value)} aria-label="Invite by email" />
        <button>Send invite</button>
      </form>
      {link && <p className="note">Invite sent. They can also use {link}</p>}
    </div>
  );
}

function CoachDashboard({ onOpen }) {
  const [rows, setRows] = useState([]);
  const [q, setQ] = useState({ sort: "name", health: "", q: "" });
  const [ccy, setCcy] = useState("GBP");
  const [code, setCode] = useState("");
  const [err, setErr] = useState("");
  const load = useCallback(() => api.coachTrips(Object.fromEntries(Object.entries(q).filter(([, v]) => v))).then(setRows).catch((e) => setErr(e.message)), [q]);
  useEffect(() => { load(); }, [load]);
  const sortBy = (k) => setQ({ ...q, sort: q.sort === k ? `-${k}` : k });
  const join = async (e) => { e.preventDefault(); try { await api.join(code.trim().split("/").pop()); setCode(""); load(); } catch (x) { setErr(x.message); } };
  const exp = (t, fmt) => download(`/coach/trips/${t.id}/report?format=${fmt}&currency=${ccy}`, `${t.name}-${ccy}.${fmt}`).catch((e) => setErr(e.message));
  return (
    <section>
      <h1>Groups you coach</h1>
      <div className="row filters">
        <input placeholder="Search trips" value={q.q} onChange={(e) => setQ({ ...q, q: e.target.value })} aria-label="Search trips" />
        <select value={q.health} onChange={(e) => setQ({ ...q, health: e.target.value })} aria-label="Budget health">
          <option value="">All budgets</option><option value="healthy">Healthy</option><option value="warning">Near limit</option><option value="over">Over budget</option>
        </select>
        <label className="row">Export in <input className="ccy" maxLength={3} value={ccy} onChange={(e) => setCcy(e.target.value.toUpperCase())} aria-label="Export currency" /></label>
      </div>
      {err && <p className="error">{err}</p>}
      <table className="coach">
        <thead><tr>
          <th><button className="link" onClick={() => sortBy("name")}>Trip</button></th>
          <th><button className="link" onClick={() => sortBy("start")}>Starts</button></th>
          <th className="num"><button className="link" onClick={() => sortBy("spent")}>Spent</button></th>
          <th className="num"><button className="link" onClick={() => sortBy("used")}>Budget used</button></th>
          <th>Export</th>
        </tr></thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={5} className="empty">No groups yet. Join one with its invite link below.</td></tr>}
          {rows.map((t) => (
            <tr key={t.id} className={`h-${t.health}`}>
              <td><button className="link" onClick={() => onOpen(t.id)}>{t.name}</button><small>{t.members} travellers</small></td>
              <td>{t.start_date}</td>
              <td className="num">{money(t.spent, t.base_currency)}</td>
              <td className="num"><span className="flag">{t.used_pct ?? "–"}%</span></td>
              <td><button onClick={() => exp(t, "csv")}>CSV</button> <button onClick={() => exp(t, "pdf")}>PDF</button></td>
            </tr>))}
        </tbody>
      </table>
      <form className="row join" onSubmit={join}>
        <input placeholder="Group invite link or code" value={code} onChange={(e) => setCode(e.target.value)} aria-label="Invite link or code" />
        <button>Coach this group</button>
      </form>
    </section>
  );
}
