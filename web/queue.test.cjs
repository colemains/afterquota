const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  vm = require("node:vm");
const source = fs.readFileSync(__dirname + "/worker.js", "utf8");
const url = "https://chatgpt.com/c/abc";
function fixture() {
  const s = {
    now: 10000,
    permitted: true,
    store: {},
    alarms: new Map(),
    tabs: [],
    calls: [],
    tab: { url, id: 2 },
  };
  const endpoint = "chrome-extension://fixture/popup.html";
  function boot() {
    const chrome = {
      runtime: {
        getURL: () => endpoint,
        onStartup: { addListener: (f) => (s.start = f) },
        onInstalled: { addListener: (f) => (s.install = f) },
        onMessage: { addListener: (f) => (s.listener = f) },
      },
      storage: {
        local: {
          async get(key) {
            return { [key]: structuredClone(s.store[key]) };
          },
          async set(value) {
            if (s.diskError) throw Error("full");
            Object.assign(s.store, structuredClone(value));
          },
        },
      },
      permissions: { contains: async () => s.permitted },
      alarms: {
        onAlarm: { addListener: (f) => (s.alarm = f) },
        create: async (n, o) => s.alarms.set(n, o),
        clear: async (n) => s.alarms.delete(n),
      },
      tabs: {
        async get(id) {
          return id === 2 ? s.tab : { id, active: false, status: "complete", url, ...s.override };
        },
        async create(opts) {
          s.tabs.push(opts);
          return { id: 3 };
        },
      },
      scripting: {
        async executeScript({ target, args }) {
          s.calls.push(args[0]);
          if (target.tabId === 2) return [{ result: { active: !!s.busy } }];
          if (args[0] === "probe")
            return [
              {
                result: { ready: !s.blocked && !s.locked, locked: s.locked, changed: s.changed },
                documentId: s.doc || "doc",
              },
            ];
          assert.equal(target.documentIds[0], "doc");
          if (args[0] === "arm") {
            assert.equal(s.store.queue09[0].state, "claimed");
            assert.equal(args[4], "worker");
            if (s.interrupt) throw Error("connection lost");
            return [{ result: { active: true } }];
          }
          return [
            {
              result: {
                active: false,
                message: "Clicked once. Draft changed or cleared. Check the chat for delivery.",
              },
            },
          ];
        },
      },
    };
    vm.runInNewContext(source, {
      chrome,
      URL,
      crypto: require("node:crypto"),
      Date: { now: () => s.now },
      setTimeout: (f) => f(),
      importScripts: () => {},
      guard: () => {},
    });
    s.send = (msg) => new Promise((resolve) => s.listener(msg, { url: endpoint }, resolve));
    s.add = (change = {}) =>
      s.send({
        type: "schedule",
        url: s.tab.url,
        tabId: 2,
        consent: true,
        kind: "send",
        due: s.now + 60000,
        ...change,
      });
    s.wake = () => s.alarm({ name: "afterquota09:x" });
  }
  boot();
  s.boot = boot;
  return s;
}
for (const kind of ["open", "test", "send"])
  test("restart before due and simultaneous wakes " + kind, async () => {
    const s = fixture();
    assert.ok((await s.add({ kind })).value);
    s.alarms.clear();
    s.boot();
    await s.start();
    assert.equal(s.alarms.size, 1);
    assert.equal(s.tabs.length, 0);
    s.now += 60001;
    await Promise.all([s.wake(), s.start(), s.install()]);
    s.boot();
    await s.start();
    assert.equal(s.tabs.length, kind === "test" ? 0 : 1);
    assert.equal(s.calls.filter((c) => c === "arm").length, kind === "send" ? 1 : 0);
    assert.equal(
      s.store.queue09[0].state,
      kind === "send" ? "click · verify delivery" : kind === "test" ? "test passed" : "tab opened",
    );
  });
for (const entry of [
  "https://claude.ai/chat/hi",
  "https://gemini.google.com/app/test",
  "https://gemini.google.com/u/2/app/abc",
])
  test("return only " + entry, async () => {
    const s = fixture();
    s.tab.url = entry;
    assert.ok((await s.add()).error);
    assert.ok((await s.add({ kind: "open" })).value);
    s.now += 60000;
    await s.start();
    assert.equal(s.tabs[0].url, entry);
    assert.equal(s.calls.length, 0);
  });
for (const raw of [
  "https://chatgpt.com.evil.invalid/c/demo",
  "https://chatgpt.com/c/abc?secret=x",
  "http://chatgpt.com/c/abc",
  "https://chatgpt.com/settings",
  "javascript:alert(1)",
])
  test("reject " + raw, async () => {
    const s = fixture();
    s.tab.url = raw;
    assert.ok((await s.add()).error);
    assert.equal(s.tabs.length, 0);
  });
for (const issue of [
  "no consent",
  "wrong tab",
  "busy",
  "permission",
  "past",
  "too far",
  "incognito",
])
  test("reject " + issue, async () => {
    const s = fixture();
    s.busy = issue === "busy";
    s.permitted = issue !== "permission";
    s.tab.incognito = issue === "incognito";
    const msg = {
      "no consent": { consent: false },
      "wrong tab": { url: url + "z" },
      past: { due: 0 },
      "too far": { due: s.now + 8 * 86400000 },
    };
    assert.ok((await s.add(msg[issue])).error);
    assert.equal(s.alarms.size, 0);
  });
for (const issue of [
  "canceled",
  "redirect",
  "expired",
  "revoked",
  "not ready",
  "active",
  "crash",
  "claimed",
  "disk failure",
])
  test("safety " + issue, async () => {
    const s = fixture();
    const { value } = await s.add();
    s.now += 60000;
    if (issue === "canceled") await s.send({ type: "cancel", id: value.id });
    if (issue === "expired") s.now += 300001;
    if (issue === "revoked") s.permitted = false;
    if (issue === "not ready") s.blocked = true;
    if (issue === "active") s.override = { active: true };
    if (issue === "redirect") s.override = { url: "https://chatgpt.com/login" };
    if (issue === "crash") s.interrupt = true;
    if (issue === "claimed") s.store.queue09[0].state = "claimed";
    if (issue === "disk failure") {
      s.diskError = true;
      await assert.rejects(s.wake());
      assert.equal(s.tabs.length, 0);
      return;
    }
    await s.wake();
    s.boot();
    await s.start();
    assert.equal(s.calls.filter((c) => c === "arm").length, issue === "crash" ? 1 : 0);
    if (["claimed", "crash"].includes(issue))
      assert.match(s.store.queue09[0].state, /verify delivery/);
  });
test("serialized double click, separate chats, clearing history", async () => {
  const s = fixture(),
    results = await Promise.all([s.add({ kind: "open" }), s.add({ kind: "test" })]);
  assert.equal(results.filter((r) => r.value).length, 1);
  s.tab.url = "https://claude.ai/chat/demo";
  await s.add({ kind: "open", due: s.now + 90000 });
  s.now += 60000;
  await s.wake();
  await s.send({ type: "clear" });
  assert.equal(s.store.queue09.length, 1);
  assert.equal(s.store.queue09[0].state, "waiting");
  s.now += 30000;
  await s.wake();
  assert.equal(s.tabs.length, 2);
});
const { JSDOM } = require("jsdom");
for (const kind of ["test", "open", "send", "check"])
  test("popup and worker " + kind, async () => {
    const s = fixture(),
      dom = new JSDOM(fs.readFileSync(__dirname + "/popup.html", "utf8"), {
        runScripts: "outside-only",
      });
    const w = dom.window,
      d = w.document,
      el = (id) => d.getElementById(id);
    const now = Date.now();
    s.now = now;
    w.chrome = {
      tabs: { query: async () => [s.tab] },
      runtime: { sendMessage: s.send },
      scripting: { executeScript: async () => [{ result: { active: false, message: "Ready" } }] },
    };
    for (const name of ["reset", "guard", "popup", "queue"])
      w.eval(fs.readFileSync(__dirname + "/" + name + ".js", "utf8"));
    const tick = () => new Promise((resolve) => setImmediate(resolve));
    try {
      await tick();
      el("background").click();
      await tick();
      assert.equal(el("kind").value, "test");
      assert.equal(el("qSetup").hidden, false);
      el("kind").value = kind;
      el("kind").dispatchEvent(new w.Event("change"));
      if (kind === "send") {
        assert.equal(el("add").disabled, true);
        el("qAgree").click();
        assert.equal(el("add").disabled, false);
      }
      el("add").click();
      await tick();
      assert.equal(s.store.queue09[0].kind, kind);
      assert.match(el("jobs").textContent, /waiting/);
      if (kind === "test") {
        s.now += 180000;
        s.boot();
        await s.start();
        assert.equal(s.store.queue09[0].state, "test passed");
        assert.equal(s.calls.length, 0);
        assert.equal(s.tabs.length, 0);
      } else {
        el("jobs").querySelector("button").click();
        await tick();
        assert.equal(s.store.queue09[0].state, "canceled");
        assert.equal(s.calls.filter((a) => a === "arm").length, 0);
      }
    } finally {
      w.close();
    }
  });
for (const when of ["alarm", "startup", "resume"])
  test("pause survives " + when + " without catch-up", async () => {
    const s = fixture();
    await s.add();
    await s.send({ type: "pause" });
    s.boot();
    s.now += 60001;
    assert.equal((await s.send({ type: "snapshot" })).value.paused, true);
    assert.ok((await s.add()).error);
    if (when === "alarm") await s.wake();
    if (when === "startup") await s.start();
    await s.send({ type: "resume" });
    await s.wake();
    assert.equal(s.tabs.length, 0);
    assert.equal(s.store.queue09[0].state, "skipped while paused");
    assert.equal(s.store.queuePaused, false);
  });
test("resume keeps future jobs", async () => {
  const s = fixture();
  await s.add({ kind: "test" });
  await s.send({ type: "pause" });
  s.alarms.clear();
  await s.send({ type: "resume" });
  assert.equal(s.alarms.size, 1);
  s.now += 60000;
  await s.wake();
  assert.equal(s.store.queue09[0].state, "test passed");
});
for (const state of ["clicked", "uncertain", "interrupted"])
  test("review gate survives history cleanup " + state, async () => {
    const s = fixture(),
      { value } = await s.add();
    s.now += 60000;
    if (state === "interrupted") s.store.queue09[0].state = "claimed";
    if (state === "uncertain") s.interrupt = true;
    await s.wake();
    s.boot();
    await s.send({ type: "clear" });
    const snap = (await s.send({ type: "snapshot" })).value;
    assert.equal(snap.jobs[0].review, true);
    assert.match((await s.add()).error, /previous delivery/);
    assert.ok((await s.send({ type: "review", id: "other" })).error);
    await s.send({ type: "review", id: value.id });
    assert.equal((await s.send({ type: "snapshot" })).value.jobs[0].review, false);
    assert.ok((await s.add()).value);
    assert.equal(s.calls.filter((a) => a === "arm").length, state === "interrupted" ? 0 : 1);
  });
test("a failed resume leaves dispatch paused", async () => {
  const s = fixture();
  await s.add();
  await s.send({ type: "pause" });
  s.now += 60000;
  s.diskError = true;
  assert.ok((await s.send({ type: "resume" })).error);
  s.diskError = false;
  await s.start();
  assert.equal(s.store.queuePaused, true);
  assert.equal(s.tabs.length, 0);
});
for (const scenario of [
  "unlock",
  "check",
  "timeout",
  "pause",
  "cancel",
  "replaced",
  "changed",
  "revoked",
  "duplicate",
  "late",
  "default",
  "lost tab",
])
  test("locked editor · " + scenario, async () => {
    const s = fixture();
    const check = scenario === "check";
    const { value } = await s.add({
      kind: check ? "check" : "send",
      consent: !check,
      wait: scenario !== "default",
    });
    s.locked = true;
    s.now = value.due;
    await s.wake();
    const current = () => s.store.queue09[0];
    if (scenario === "default") {
      assert.equal(current().state, "editor locked");
      return;
    }
    assert.equal(current().state, "waiting");
    assert.equal(current().follow.next, s.now + 60000);
    await s.wake();
    assert.equal(s.tabs.length, 1);
    if (scenario === "pause") await s.send({ type: "pause" });
    if (scenario === "cancel") await s.send({ type: "cancel", id: value.id });
    if (scenario === "replaced") s.doc = "changed";
    if (scenario === "changed") s.changed = true;
    if (scenario === "revoked") s.permitted = false;
    if (scenario === "lost tab") s.override = { active: true };
    if (scenario === "late") s.now += 400000;
    if (scenario === "timeout") {
      for (let i = 0; i < 30; i++) {
        s.now += 60000;
        await s.wake();
      }
      assert.equal(current().state, "lock wait expired");
    }
    s.locked = false;
    s.now += 60000;
    s.boot();
    await Promise.all([s.start(), s.wake()]);
    assert.equal(s.tabs.length, 1);
    assert.equal(
      s.calls.filter((x) => x === "arm").length,
      ["unlock", "duplicate"].includes(scenario) ? 1 : 0,
    );
    if (check) assert.equal(current().state, "editor ready · no send");
    if (scenario === "pause") assert.equal(current().state, "skipped while paused");
    if (scenario === "replaced") assert.equal(current().state, "document changed");
    assert.notEqual(current().state, "waiting");
  });
for (const which of [
  "ready",
  "draft",
  "replace",
  "visit",
  "click",
  "lock",
  "dialog",
  "other ticket",
])
  test("worker pin · " + which, async () => {
    const dom = new JSDOM('<form><textarea name="prompt" disabled></textarea></form>', {
      url,
      runScripts: "outside-only",
    });
    const w = dom.window;
    w.HTMLElement.prototype.getClientRects = () => [{}];
    w.eval(fs.readFileSync(__dirname + "/guard.js", "utf8"));
    const probe = (ticket = "a") => w.guard("probe", 0, url, false, "worker", ticket);
    const d = w.document,
      editor = d.querySelector("textarea");
    Object.defineProperty(d, "visibilityState", { value: "hidden" });
    try {
      const initial = probe();
      assert.equal(initial.locked, true);
      editor.disabled = false;
      if (which === "draft") editor.value = "untouched";
      if (which === "replace") editor.replaceWith(editor.cloneNode());
      if (which === "visit") d.dispatchEvent(new w.Event("visibilitychange"));
      if (which === "click") w.dispatchEvent(new w.Event("pointerdown"));
      if (which === "lock") editor.readOnly = true;
      if (which === "dialog") d.body.insertAdjacentHTML("beforeend", "<dialog open></dialog>");
      const result = probe(which === "other ticket" ? "b" : "a");
      assert.equal(!!result.ready, which === "ready");
      assert.equal(editor.value, which === "draft" ? "untouched" : "");
    } finally {
      w.close();
    }
  });
