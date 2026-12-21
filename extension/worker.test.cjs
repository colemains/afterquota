const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync(__dirname + "/worker.js", "utf8");

function mock() {
  let time = 100, saved = {}, wake, start, listener;
  const tabs = [];
  const chrome = {
    storage: {local: {
      set(value) { saved = value; }, get() { return saved; }, remove() { saved = {}; }
    }},
    alarms: {create() {}, clear() {}, onAlarm: {addListener(fn) { wake = fn; }}},
    runtime: {onStartup: {addListener(fn) { start = fn; }},
      onMessage: {addListener(fn) { listener = fn; }}},
    tabs: {create(tab) { tabs.push(tab); }}
  };
  vm.runInNewContext(source, {chrome, URL, Date: {now: () => time}});
  return {tabs, send: msg => new Promise(resolve => listener(msg, {}, resolve)),
    wake: () => wake({name: "return-to-chat"}), start, due: () => { time = 200; }};
}

const schedule = url => ({type: "schedule", url, when: 200});
for (const path of ["chatgpt.com/c/abc", "claude.ai/chat/abc", "gemini.google.com/app/abc"]) {
  test(path, async () => {
    const api = mock();
    const url = "https://" + path;
    assert.equal((await api.send(schedule(url + "?secret=1#private"))).job.url, url);
    await api.start();
    assert.equal(api.tabs.length, 0);
    api.due();
    await Promise.all([api.wake(), api.start()]);
    assert.equal(api.tabs.length, 1);
    assert.equal(api.tabs[0].url, url);
    assert.equal(api.tabs[0].active, false);
  });
}
test("cancel", async () => {
  const api = mock();
  await api.send(schedule("https://chatgpt.com/c/example"));
  await api.send({type: "cancel"});
  api.due();
  await api.start();
  assert.equal(api.tabs.length, 0);
});
test("reject invalid targets", async () => {
  for (const url of ["https://chatgpt.com.example.org/c/abc", "http://claude.ai/chat/abc",
                     "https://gemini.google.com/settings", "javascript:alert(1)"]) {
    assert.ok((await mock().send(schedule(url))).error);
  }
});
