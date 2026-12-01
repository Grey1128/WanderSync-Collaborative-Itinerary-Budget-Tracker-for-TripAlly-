import assert from "node:assert/strict";
import { test } from "node:test";
import { createQueue } from "./offlineQueue.js";

function memoryStorage() {
  const m = new Map();
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) };
}

function fakeServer() {
  const seen = new Map();
  return {
    seen,
    async send(e) {
      const created = !seen.has(e.client_ref);
      seen.set(e.client_ref, e);
      return { ok: true, status: created ? 201 : 200 };
    },
  };
}

test("queues while offline and syncs in order on reconnect", async () => {
  let online = false;
  const server = fakeServer();
  const q = createQueue({ storage: memoryStorage(), send: server.send, isOnline: () => online });
  await q.add({ description: "Metro", amount: "600" });
  await q.add({ description: "Onigiri", amount: "400" });
  assert.equal(q.pending().length, 2);
  assert.equal(server.seen.size, 0);
  online = true;
  assert.equal(await q.flush(), 2);
  assert.deepEqual([...server.seen.values()].map((e) => e.description), ["Metro", "Onigiri"]);
  assert.equal(q.pending().length, 0);
});

test("network error keeps the item for the next attempt", async () => {
  let fail = true;
  const q = createQueue({
    storage: memoryStorage(),
    isOnline: () => true,
    send: async () => {
      if (fail) throw new Error("offline");
      return { ok: true, status: 201 };
    },
  });
  await q.add({ description: "Taxi" });
  assert.equal(q.pending().length, 1);
  fail = false;
  assert.equal(await q.flush(), 1);
});

test("permanent 4xx parked then next item synced", async () => {
  const storage = memoryStorage();
  let online = false;
  const sent = [];
  const q = createQueue({
    storage,
    isOnline: () => online,
    send: async (e) => {
      sent.push(e.description);
      return e.description === "bad" ? { ok: false, status: 422 } : { ok: true, status: 201 };
    },
  });
  await q.add({ description: "bad" });
  await q.add({ description: "good" });
  online = true;
  assert.equal(await q.flush(), 1);
  assert.deepEqual(sent, ["bad", "good"]);
  assert.equal(q.pending().length, 0);
  assert.equal(q.failed()[0].failed, 422);
});

test("client_ref is stable so a replay is idempotent", async () => {
  const server = fakeServer();
  const q = createQueue({ storage: memoryStorage(), send: server.send, isOnline: () => true });
  const ref = await q.add({ description: "Sushi", client_ref: "fixed-1" });
  await server.send({ client_ref: ref, description: "Sushi" });
  assert.equal(server.seen.size, 1);
});
