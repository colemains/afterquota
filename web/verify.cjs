// Run with node --test verify.cjs after installing jsdom.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const src = require("fs").readFileSync(__dirname + "/guard.js", "utf8");
const url = "https://chatgpt.com/c/fixture";
for (const name of [
  "dry",
  "cancel",
  "draft",
  "navigate",
  "disabled",
  "duplicate",
  "send",
  "late",
  "attachment",
  "busy",
  "changed",
  "reload",
  "past",
  "cancel-before-click",
]) {
  test(name, () => {
    const dom = new JSDOM(
      '<form><div id="prompt-textarea" contenteditable="true" tabindex="0"><p><br></p></div><button type="button" data-testid="send-button">Send</button></form>',
      { url, runScripts: "outside-only" },
    );
    const w = dom.window,
      d = w.document,
      box = d.querySelector("div"),
      btn = d.querySelector("button");
    box.isContentEditable = true;
    box.getClientRects = btn.getClientRects = () => [{}];
    d.execCommand = (action, _, text) => {
      assert.equal(action, "insertText");
      box.textContent = text;
    };
    const sent = [];
    btn.onclick = () => sent.push(box.textContent);
    let time = 100,
      task;
    w.Date.now = () => time;
    w.setTimeout = (fn) => {
      task = fn;
      return 1;
    };
    w.clearTimeout = () => (task = null);
    w.eval(src);
    if (name === "draft") box.textContent = "unfinished";
    if (name === "busy") btn.dataset.testid = "stop-button";
    if (name === "attachment") box.parentElement.append(d.createElement("img"));
    const result = w.guard(name === "dry" ? "dry" : "arm", name === "past" ? 90 : 200, url);
    assert.equal(result.active, !["draft", "busy", "attachment", "past"].includes(name));
    if (name === "cancel") w.guard("cancel");
    if (name === "reload") w.dispatchEvent(new w.Event("pagehide")); // synthetic event, also detach the form
    if (name === "reload") box.remove();
    if (name === "navigate") w.history.pushState({}, "", "/c/other");
    if (name === "disabled") btn.disabled = true;
    if (name === "duplicate") assert.equal(w.guard("arm", 350, url).message, result.message);
    time = name === "late" ? 130000 : 200;
    const fire = () => {
      const fn = task;
      task = null;
      fn?.();
    };
    fire();
    if (name === "changed") box.textContent = "different";
    if (name === "cancel-before-click") w.guard("cancel");
    time += 500;
    fire();
    fire();
    if (name === "disabled") {
      time += 4500;
      fire();
    }
    assert.deepEqual(sent, ["send", "duplicate"].includes(name) ? ["Continue"] : []);
    assert.equal(w.guard("status").active, false);
    if (name === "dry") assert.match(w.guard("status").message, /passed/);
    if (name === "draft") assert.equal(box.textContent, "unfinished");
    dom.window.close();
  });
}
test("popup requires opt-in and targets the original tab", async () => {
  const fs = require("fs"),
    dom = new JSDOM(fs.readFileSync(__dirname + "/popup.html", "utf8"), {
      runScripts: "outside-only",
    });
  const w = dom.window,
    d = w.document,
    history = [];
  w.chrome = {
    tabs: { query: async () => [{ id: 55, url }] },
    scripting: {
      executeScript: async (opts) => {
        assert.equal(opts.target.tabId, 55);
        assert.equal(opts.args[2], url);
        history.push(opts.args[0]);
        return [{ result: { active: ["arm", "dry"].includes(opts.args[0]), message: "test" } }];
      },
    },
  };
  w.eval(src);
  w.eval(fs.readFileSync(__dirname + "/reset.js", "utf8"));
  w.eval(fs.readFileSync(__dirname + "/popup.js", "utf8"));
  const tick = () => new Promise((resolve) => setImmediate(resolve));
  await tick();
  const click = (id) => d.getElementById(id).click();
  const notice = d.querySelector("#notice");
  click("agree");
  notice.value = "try again in 5 minutes";
  notice.dispatchEvent(new w.Event("input"));
  assert.ok(d.querySelector("#when").value);
  assert.ok(d.querySelector("#arm").disabled);
  assert.deepEqual(history, ["status"]);
  notice.value = "ambiguous";
  notice.dispatchEvent(new w.Event("input"));
  assert.equal(d.querySelector("#when").value, "");
  d.querySelector("#when").value = "2030-01-01T12:30";
  click("arm");
  await tick();
  assert.deepEqual(history, ["status"]);
  click("dry");
  await tick();
  click("cancel");
  await tick();
  click("agree");
  click("arm");
  await tick();
  assert.deepEqual(history, ["status", "dry", "cancel", "arm"]);
  assert.equal(d.getElementById("cancel").hidden, false);
  dom.window.close();
});
for (const [name, markup, pattern] of [
  ["missing", "", /No standard/],
  ["unknown", '<div id="prompt-textarea"></div>', /Layout check/],
  ["media", '<form><div id="prompt-textarea"></div><img></form>', /Media found/],
  ["draft", '<form><div id="prompt-textarea">private</div></form>', /Draft or formatting/],
  [
    "busy",
    '<form><div id="prompt-textarea"></div><button data-testid="stop-button"></button></form>',
    /response appears/,
  ],
])
  test("diagnose " + name, () => {
    const dom = new JSDOM(markup, { url, runScripts: "outside-only" }),
      w = dom.window;
    w.HTMLElement.prototype.getClientRects = () => [{}];
    w.HTMLElement.prototype.isContentEditable = true;
    let now = 100,
      callback;
    w.Date.now = () => now;
    w.setTimeout = (fn) => {
      callback = fn;
      return 1;
    };
    w.eval(src);
    assert.equal(w.guard("arm", 200, url).active, false);
    assert.equal(w.guard("dry", 200, url).active, true);
    now = 200;
    callback();
    const result = w.guard("status");
    assert.match(result.message, /Timer passed/);
    assert.match(result.message, pattern);
    assert.doesNotMatch(result.message, /private/);
    dom.window.close();
  });
for (const [name, html, ready] of [
  ["prosemirror", '<form><div contenteditable="true" class="ProseMirror"></div></form>', true],
  ["textarea", '<form><textarea name="prompt"></textarea></form>', true],
  ["draft value", '<form><textarea name="prompt"></textarea></form>', false],
  [
    "ambiguous",
    '<form><textarea name="prompt"></textarea><textarea name="prompt"></textarea></form>',
    false,
  ],
  ["search", '<form role="search"><textarea name="prompt"></textarea></form>', false],
  ["late editor", "", true],
  ["frame", "<iframe></iframe>", false],
  [
    "alternate",
    '<div data-testid="composer"><div contenteditable="plaintext-only"></div></div>',
    true,
  ],
  ["history", '<article><form><textarea name="prompt"></textarea></form></article>', false],
])
  test("layout " + name, () => {
    const dom = new JSDOM(html, { url, runScripts: "outside-only" });
    const w = dom.window,
      d = w.document;
    w.HTMLElement.prototype.getClientRects = () => [{}];
    w.HTMLElement.prototype.isContentEditable = true;
    if (name === "draft value") d.querySelector("textarea").value = "private";
    let now = 100,
      callback;
    w.Date.now = () => now;
    w.setTimeout = (fn) => {
      callback = fn;
      return 1;
    };
    w.clearTimeout = () => {};
    w.eval(src);
    if (!ready) assert.equal(w.guard("arm", 200, url).active, false);
    w.guard("dry", 200, url);
    if (name === "late editor")
      d.body.innerHTML = '<form><textarea name="prompt"></textarea></form>';
    now = 200;
    callback();
    const msg = w.guard("status").message;
    assert.equal(msg.includes("Composer ready"), ready, msg);
    assert.doesNotMatch(msg, /private/);
    if (name === "frame") assert.match(msg, /1 frames/);
    dom.window.close();
  });
for (const kind of [
  "label",
  "late",
  "unknown",
  "voice",
  "multiple",
  "inspect",
  "ignored",
  "cleared",
  "cancel-wait",
  "outside",
]) {
  test("send control " + kind, () => {
    const dom = new JSDOM(
      '<form><textarea name="prompt"></textarea><button type="button" aria-label="Send message"></button></form>',
      { url, runScripts: "outside-only" },
    );
    const w = dom.window,
      d = w.document,
      b = d.querySelector("button"),
      box = d.querySelector("textarea");
    w.HTMLElement.prototype.getClientRects = () => [{}];
    let time = 100,
      task,
      clicks = 0;
    w.Date.now = () => time;
    w.setTimeout = (fn) => {
      task = fn;
      return 1;
    };
    w.clearTimeout = () => (task = null);
    d.execCommand = () => {
      box.value = "Continue";
    };
    d.addEventListener("click", () => {
      clicks++;
      if (kind === "cleared") box.value = "";
    });
    if (kind === "late" || kind === "cancel-wait") b.disabled = true;
    if (kind === "unknown") b.removeAttribute("aria-label");
    if (kind === "voice") b.setAttribute("aria-label", "Start voice mode");
    if (kind === "outside") d.body.append(b);
    if (kind === "multiple") b.after(b.cloneNode());
    w.eval(src);
    if (kind === "inspect") {
      box.value = "private";
      assert.match(w.guard("inspect", 0, url).message, /One enabled/);
      assert.equal(box.value, "private");
      assert.equal(clicks, 0);
      dom.window.close();
      return;
    }
    assert.ok(w.guard("arm", 200, url).active);
    const fire = (t) => {
      time = t;
      const cb = task;
      task = null;
      cb?.();
    };
    fire(200);
    fire(450);
    if (kind === "cancel-wait") w.guard("cancel");
    b.disabled = false;
    fire(900);
    fire(2800);
    fire(5200);
    fire(6000);
    assert.equal(clicks, ["label", "late", "ignored", "cleared"].includes(kind) ? 1 : 0);
    const status = w.guard("status");
    assert.equal(status.active, false);
    if (kind === "ignored") assert.match(status.message, /still present/);
    if (kind === "cleared") assert.match(status.message, /cleared/);
    dom.window.close();
  });
}
const resetSource = require("fs").readFileSync(__dirname + "/reset.js", "utf8");
const { resetTime, minuteText, localMinute } = new Function(
  resetSource + ";return {resetTime,minuteText,localMinute}",
)();
const now = new Date("2026-12-21T19:05:30").getTime();
for (const [notice, expected] of [
  ["You've reached your limit. It resets at 9:15 PM.", "2026-12-21T21:17"],
  ["Try again in 45 minutes", "2026-12-21T19:53"],
  ["resets in 1h 15m", "2026-12-21T20:23"],
  ["available again tomorrow at 12:01 AM", "2026-12-22T00:03"],
  ["reset at 23:59", "2026-12-22T00:01"],
])
  test(notice, () => assert.equal(minuteText(resetTime(notice, now).due), expected));
for (const invalid of [
  "resets at 29:10",
  "resets at 7:60 pm",
  "reset at 7:00 PM",
  "try again in 0 min",
  "reset at 8:00 PM PST",
  "reset at 8:00 PM or 9:00 PM",
  "reset at 8:00 PM, retry in 4 hours",
  "available again next week",
  "resets in 24h",
  "unrelated",
]) {
  test("reject " + invalid, () => assert.throws(() => resetTime(invalid, now)));
}
if (process.env.TZ === "America/New_York")
  test("DST gap and repeated clock hour", () => {
    assert.throws(() => localMinute("2026-03-08T02:30"));
    assert.throws(() => localMinute("2026-11-01T01:30"));
  });
test("two tabs, one reservation, cancel releases", async () => {
  let held = false;
  const locks = {
    async request(key, options, callback) {
      assert.equal(key, "afterquota:/c/fixture");
      if (held) return callback(null);
      held = true;
      try {
        await callback({});
      } finally {
        held = false;
      }
    },
  };
  function tab() {
    const dom = new JSDOM('<form><textarea name="prompt"></textarea></form>', {
      url,
      runScripts: "outside-only",
    });
    const w = dom.window;
    w.HTMLElement.prototype.getClientRects = () => [{}];
    w.navigator.locks = locks;
    w.eval(src);
    return w;
  }
  const a = tab(),
    b = tab(),
    due = Date.now() + 60000;
  try {
    assert.equal((await a.guard("arm", due, url)).active, true);
    assert.match((await b.guard("arm", due, url)).message, /Another tab/);
    a.guard("cancel");
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal((await b.guard("arm", due, url)).active, true);
    b.guard("cancel");
  } finally {
    a.close();
    b.close();
  }
});
for (const kind of [
  "practice",
  "restore",
  "cancel",
  "interrupted",
  "clicked",
  "blocked write",
  "expired",
  "different time",
  "forget",
  "private",
])
  test("recovery " + kind, async () => {
    let db = {},
      now = 1750000020000,
      due = now + 120000,
      sent = 0;
    const tick = () => new Promise((resolve) => setImmediate(resolve));
    function tab() {
      const dom = new JSDOM(
        '<form><textarea name="prompt"></textarea><button type="button" aria-label="Send message"></button></form>',
        { url, runScripts: "outside-only" },
      );
      const w = dom.window,
        d = w.document;
      w.HTMLElement.prototype.getClientRects = () => [{}];
      w.chrome = {
        storage: {
          local: {
            async get() {
              return structuredClone(db);
            },
            async set(data) {
              if (kind === "blocked write" && Object.values(data)[0].claimed) throw Error("full");
              db = structuredClone(data);
            },
            async remove(k) {
              delete db[k];
            },
          },
        },
      };
      w.navigator.locks = {
        async request(k, o, cb) {
          return cb({});
        },
      };
      let task;
      w.Date.now = () => now;
      w.setTimeout = (fn) => {
        task = fn;
        return 1;
      };
      w.clearTimeout = () => (task = null);
      w.fire = async () => {
        const cb = task;
        task = null;
        await cb?.();
        await tick();
      };
      d.execCommand = () => {
        assert.ok(Object.values(db)[0].claimed);
        d.querySelector("textarea").value = "Continue";
      };
      d.querySelector("button").onclick = () => sent++;
      w.eval(src);
      return w;
    }
    const a = tab();
    if (kind === "practice") {
      assert.match((await a.guard("practice", 0, url)).message, /No send scheduled/);
      assert.equal(a.guard("status").active, false);
      due = Object.values(db)[0].due;
    } else {
      assert.ok((await a.guard("arm", due, url, kind !== "private")).active);
    }
    if (kind === "cancel") {
      a.guard("cancel");
      await tick();
    }
    if (["clicked", "interrupted", "blocked write"].includes(kind)) {
      now = due;
      await a.fire();
      if (kind === "clicked") {
        now += 250;
        await a.fire();
      }
      if (kind === "blocked write") assert.equal(a.document.querySelector("textarea").value, "");
    }
    a.close();
    if (kind === "expired") now = due + 86400001;
    const b = tab(),
      record = await b.guard("recover", 0, url);
    assert.equal(b.guard("status").active, false);
    assert.equal(sent, kind === "clicked" ? 1 : 0);
    if (["private", "expired", "cancel"].includes(kind)) assert.ok(!record.warning);
    if (["clicked", "interrupted"].includes(kind)) {
      assert.match(record.warning, /Attempt recorded/);
      assert.equal((await b.guard("arm", now + 60000, url, true)).active, false);
    }
    if (kind === "blocked write") assert.match(record.warning, /passed/);
    if (kind === "forget") {
      await b.guard("forget", 0, url);
      assert.deepEqual(db, {});
    }
    if (kind === "different time")
      assert.equal((await b.guard("arm", due + 60000, url, true)).active, false);
    if (kind === "restore" || kind === "practice") {
      assert.equal(record.due, due);
      assert.equal((await b.guard("arm", due, url, true)).active, kind === "restore");
      b.guard("cancel");
    }
    b.close();
  });
for (const name of [
  "demo",
  "already open",
  "locked",
  "grace",
  "delayed",
  "relock",
  "cancel",
  "replace",
  "draft",
  "expired",
  "busy",
  "ambiguous",
  "sleep",
  "fallback disabled",
])
  test("watch " + name, async () => {
    const dom = new JSDOM(
      '<form><textarea name="prompt"></textarea><button aria-label="Send message" type="button"></button></form>',
      { url, runScripts: "outside-only" },
    );
    const w = dom.window,
      d = w.document,
      box = d.querySelector("textarea");
    w.HTMLElement.prototype.getClientRects = () => [{}];
    let t = 1000,
      task,
      clicks = 0,
      insertions = 0;
    w.setTimeout = (fn) => {
      task = fn;
      return 1;
    };
    w.clearTimeout = () => (task = null);
    w.Date.now = () => t;
    d.execCommand = () => {
      insertions++;
      box.value = "Continue";
    };
    d.querySelector("button").onclick = () => clicks++;
    w.eval(src);
    box.disabled = !["demo", "already open", "grace"].includes(name);
    const demo = name === "demo",
      grace = ["grace", "delayed"].includes(name);
    const initial = await w.guard(
      demo ? "dry" : "arm",
      grace ? t + 60000 : 0,
      url,
      false,
      demo ? "demo" : grace ? "grace" : "unlock",
    );
    assert.equal(initial.active, name !== "already open", initial.message);
    async function advance(ms) {
      t += ms;
      const fn = task;
      task = null;
      await fn?.();
    }
    if (grace) await advance(60000);
    else await advance(0);
    if (name === "expired") await advance(8 * 3600000 + 1);
    if (name === "cancel") w.guard("cancel");
    if (name === "replace") box.replaceWith(box.cloneNode());
    if (name === "draft") box.value = "private";
    if (name === "busy") d.querySelector("button").dataset.testid = "stop-button";
    if (name === "ambiguous") box.after(box.cloneNode());
    box.disabled = false;
    for (let i = 0; i < (demo ? 18 : 14); i++) {
      if (name === "relock") box.disabled = i === 3;
      if (name === "fallback disabled") box.setAttribute("aria-disabled", "true");
      await advance(demo ? 1000 : name === "sleep" && i === 3 ? 120000 : 5000);
      if (i < 5) assert.equal(clicks, 0);
      if ((name === "relock" || name === "sleep") && i < 9) assert.equal(clicks, 0);
      if (box.value === "Continue") await advance(250);
    }
    const expected = Number(["locked", "grace", "delayed", "relock", "sleep"].includes(name));
    assert.equal(insertions, expected, name);
    assert.equal(clicks, expected, name);
    if (demo) assert.match(w.guard("status").message, /simulation passed/);
    if (name === "draft") assert.equal(box.value, "private");
    dom.window.close();
  });
for (const mode of ["demo", "unlock", "grace"])
  test("popup to page " + mode, async () => {
    const fs = require("fs");
    const ext = new JSDOM(fs.readFileSync(__dirname + "/popup.html", "utf8"), {
      runScripts: "outside-only",
    });
    const page = new JSDOM('<form><textarea name="prompt" disabled></textarea></form>', {
      url,
      runScripts: "outside-only",
    });
    const w = ext.window,
      d = w.document,
      h = page.window;
    h.HTMLElement.prototype.getClientRects = () => [{}];
    h.eval(src);
    w.eval(src);
    if (mode === "demo") h.document.querySelector("textarea").disabled = false;
    const calls = [];
    w.chrome = {
      tabs: { query: async () => [{ id: 2, url }] },
      scripting: {
        executeScript: async ({ args }) => {
          calls.push(args);
          return [{ result: await h.guard(...args) }];
        },
      },
    };
    w.eval(fs.readFileSync(__dirname + "/reset.js", "utf8"));
    w.eval(fs.readFileSync(__dirname + "/popup.js", "utf8"));
    const tick = () => new Promise((resolve) => setImmediate(resolve));
    await tick();
    if (mode === "demo") d.querySelector("#simulate").click();
    else {
      d.querySelector("#when").value = w.minuteText(Date.now() + 120000);
      d.querySelector("#agree").click();
      d.querySelector("#mode").value = mode;
      d.querySelector("#mode").dispatchEvent(new w.Event("change"));
      assert.ok(d.querySelector("#arm").disabled);
      assert.equal(d.querySelector("#clock").hidden, mode === "unlock");
      d.querySelector("#agree").click();
      d.querySelector("#arm").click();
    }
    await tick();
    assert.equal(calls.at(-1)[4], mode);
    assert.equal(calls.at(-1)[0], mode === "demo" ? "dry" : "arm");
    assert.equal(d.querySelector("#cancel").hidden, false);
    d.querySelector("#cancel").click();
    await tick();
    assert.equal(h.guard("status").active, false);
    w.close();
    h.close();
  });
test("saved dashboard filters links, orders records, and opens without arming", async () => {
  const fs = require("node:fs");
  const dom = new JSDOM(fs.readFileSync(__dirname + "/popup.html", "utf8"), {
    runScripts: "outside-only",
  });
  const w = dom.window,
    d = w.document,
    opened = [],
    actions = [],
    now = Date.now();
  const records = {
    "afterquota:/c/fixture": { due: now + 60000 },
    "afterquota:/c/other": { due: now + 5000, claimed: true },
    "afterquota:/c/old": { due: now - 90000000 },
    "afterquota:/c/test": { due: now + 120000, practice: true },
    "afterquota:/c/test?token=secret": { due: now },
    "afterquota:/c/../foo": { due: now },
    "afterquota:/c/malformed": null,
  };
  w.chrome = {
    storage: { local: { get: async () => records } },
    tabs: { query: async () => [{ id: 1, url }], create: async (arg) => opened.push(arg.url) },
    scripting: {
      executeScript: async ({ args }) => {
        actions.push(args[0]);
        return [{ result: { active: false, message: "Ready" } }];
      },
    },
  };
  for (const file of ["guard", "reset", "popup"])
    w.eval(fs.readFileSync(__dirname + "/" + file + ".js", "utf8"));
  const next = () => new Promise((resolve) => setImmediate(resolve));
  await next();
  d.getElementById("saved").click();
  await next();
  const rows = d.querySelectorAll("#rows .row");
  assert.equal(rows.length, 3);
  assert.match(rows[0].textContent, /Attempt recorded/);
  assert.match(rows[1].textContent, /This chat/);
  assert.match(rows[2].textContent, /Practice/);
  rows[0].querySelector("button").click();
  await next();
  assert.deepEqual(opened, ["https://chatgpt.com/c/other"]);
  rows[1].querySelector("button").click();
  assert.equal(d.getElementById("overview").hidden, false);
  assert.deepEqual(actions, ["status", "recover"]);
  dom.window.close();
});
test("countdown renders wall clock, phase, expiration and cancel", async () => {
  const fs = require("node:fs");
  const dom = new JSDOM(fs.readFileSync(__dirname + "/popup.html", "utf8"), {
    runScripts: "outside-only",
  });
  const w = dom.window,
    d = w.document;
  let time = 1000,
    callback;
  w.Date.now = () => time;
  w.setTimeout = (fn) => {
    callback = fn;
    return 1;
  };
  w.clearTimeout = () => (callback = null);
  w.chrome = {
    tabs: { query: async () => [{ id: 1, url }] },
    scripting: {
      executeScript: async ({ args }) => [
        {
          result: {
            active: args[0] !== "cancel",
            message: "Watching",
            timer: { label: "Readiness check", start: 1000, end: 31000 },
          },
        },
      ],
    },
  };
  for (const file of ["guard", "reset", "popup"])
    w.eval(fs.readFileSync(__dirname + "/" + file + ".js", "utf8"));
  const next = () => new Promise((resolve) => setImmediate(resolve));
  await next();
  assert.equal(d.getElementById("phase").textContent, "READINESS CHECK");
  assert.equal(d.getElementById("remaining").textContent, "00:00:30");
  time = 16000;
  await callback();
  assert.equal(d.getElementById("progress").value, 0.5);
  time = 32500;
  await callback();
  assert.equal(d.getElementById("remaining").textContent, "00:00:00");
  d.getElementById("cancel").click();
  await next();
  assert.equal(d.getElementById("live").hidden, true);
  assert.equal(d.getElementById("cancel").hidden, true);
  assert.equal(callback, null);
  dom.window.close();
});
