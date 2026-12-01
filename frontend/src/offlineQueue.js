// Offline expense queue. Pure module (no React, no DOM) so it can be unit
// tested with `node --test`. Storage is anything with getItem/setItem.
//
// Each expense gets a client_ref when it is created. The server treats a
// repeated client_ref as the same expense, so replaying the queue after a
// lost response can never create duplicates.

const KEY = "wandersync.pendingExpenses";

export function newClientRef(prefix = "web") {
  const rand = globalThis.crypto?.randomUUID
    ? globalThis.crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${rand}`;
}

export function createQueue({ storage, send, isOnline, onChange = () => {} }) {
  const read = () => {
    try {
      return JSON.parse(storage.getItem(KEY) || "[]");
    } catch {
      return [];
    }
  };
  const write = (items) => {
    storage.setItem(KEY, JSON.stringify(items));
    onChange(items);
  };
  let flushing = null;

  async function flush() {
    if (flushing) return flushing;
    flushing = (async () => {
      let synced = 0;
      while (isOnline()) {
        const items = read().filter((e) => !e.failed);
        if (items.length === 0) break;
        let res;
        try {
          res = await send(items[0]);
        } catch {
          break; // network error: keep the item and stop
        }
        if (res.ok) {
          write(read().filter((e) => e.client_ref !== items[0].client_ref));
          synced += 1;
        } else if (res.status >= 400 && res.status < 500 && res.status !== 408 && res.status !== 429) {
          // Permanent rejection (validation, auth): park it so the queue can move on
          const rest = read().filter((e) => e.client_ref !== items[0].client_ref);
          write([...rest, { ...items[0], failed: res.status }]);
        } else {
          break; // 5xx/timeout: try again later
        }
      }
      return synced;
    })();
    try {
      return await flushing;
    } finally {
      flushing = null;
    }
  }

  async function add(expense) {
    const item = { ...expense, client_ref: expense.client_ref || newClientRef() };
    write([...read(), item]);
    if (isOnline()) await flush();
    return item.client_ref;
  }

  return { add, flush, pending: () => read().filter((e) => !e.failed), failed: () => read().filter((e) => e.failed) };
}
