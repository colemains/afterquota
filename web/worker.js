// Durable, one-shot queue. Only this service worker writes the queue.
importScripts("guard.js");
const STORE = "queue09",
  DAY = 86400000,
  LATE = 300000,
  WINDOW = 1800000,
  INTERVAL = 60000;
const access = { origins: ["https://chatgpt.com/*"] };
const local = chrome.storage.local;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const active = (job) => ["waiting", "claimed"].includes(job.state);
const pauseKey = "queuePaused";
const paused = async () => (await local.get(pauseKey))[pauseKey] === true;
const review = (j) =>
  j.kind === "send" && !j.reviewed && /^(click|check delivery|interrupted|stopped)/.test(j.state);
const alarm = (id) => "afterquota09:" + id;
const urls = {
  "chatgpt.com": /^\/c\/[\w-]+\/?$/,
  "claude.ai": /^\/chat\/[\w-]+\/?$/,
  "gemini.google.com": /^\/(?:u\/\d+\/)?app\/[\w-]+\/?$/,
};
function normalize(raw) {
  const u = new URL(raw);
  if (
    u.protocol !== "https:" ||
    u.username ||
    u.password ||
    u.port ||
    !Object.hasOwn(urls, u.hostname) ||
    !urls[u.hostname].test(u.pathname)
  )
    throw Error("Choose a supported conversation.");
  return u.origin + u.pathname.replace(/\/$/, "");
}
async function records() {
  const data = (await local.get(STORE))[STORE] || [];
  return data
    .filter((job) => active(job) || job.updated > Date.now() - 7 * DAY)
    .map((job) => {
      if (job.state === "claimed" && !inFlight.has(job.id))
        return { ...job, state: "interrupted · verify delivery", updated: Date.now() };
      return job;
    });
}
async function write(data) {
  const done = data
    .filter((j) => !active(j) && !review(j))
    .sort((a, b) => b.updated - a.updated)
    .slice(0, 50);
  await local.set({ [STORE]: [...data.filter((j) => active(j) || review(j)), ...done] });
}
let tail = Promise.resolve();
function serial(task) {
  const result = tail.then(task);
  tail = result.catch(() => {});
  return result;
}
async function schedule(msg) {
  if (await paused()) throw Error("Queue paused. Resume before adding a job.");
  const { due, kind } = msg;
  const tab = await chrome.tabs.get(msg.tabId);
  const url = normalize(tab.url);
  if (tab.incognito || url !== msg.url || !["send", "open", "test", "check"].includes(kind))
    throw Error("Reopen the popup in the original non-private chat.");
  if (!Number.isSafeInteger(due) || due <= Date.now() || due > Date.now() + 7 * DAY)
    throw Error("Choose a future time within seven days.");
  if (kind === "send" || kind === "check") {
    if (
      (kind === "send" && msg.consent !== true) ||
      !url.startsWith("https://chatgpt.com/c/") ||
      !(await chrome.permissions.contains(access))
    )
      throw Error("ChatGPT access and explicit consent required.");
    const key = "afterquota:" + new URL(url).pathname;
    if ((await local.get(key))[key])
      throw Error("Review and clear the existing saved record first.");
    const [probe] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: guard,
      args: ["status", 0, tab.url],
    });
    if (!probe?.result || probe.result.active) throw Error("Check the existing tab timer first.");
  }
  const data = await records();
  if (kind === "send" && data.some((j) => review(j) && j.url === url))
    throw Error("Check the previous delivery in this chat, then mark it reviewed.");
  if (data.some((j) => active(j) && j.url === url))
    throw Error("This chat already has a background job.");
  if (data.filter(active).length >= 20) throw Error("Queue full. Cancel a job first.");
  if (kind === "send" && data.filter(review).length >= 50)
    throw Error("Review pending send attempts before scheduling more.");
  const job = { id: crypto.randomUUID(), kind, url, due, state: "waiting", updated: Date.now() };
  if ((kind === "send" || kind === "check") && msg.wait === true) job.until = due + WINDOW;
  // Install the alarm inside the same serialization boundary as the write.
  await chrome.alarms.create(alarm(job.id), { when: due });
  await write([...data, job]);
  return job;
}
async function edit({ id, type }) {
  const data = await records();
  const job = data.find((j) => j.id === id);
  if (type === "review" && job && review(job)) {
    job.reviewed = true;
    await write(data);
  } else if (type === "cancel" && job?.state === "waiting") {
    job.state = "canceled";
    job.updated = Date.now();
    await write(data);
    await chrome.alarms.clear(alarm(id));
  } else if (type === "clear") await write(data.filter((j) => active(j) || review(j)));
  else throw Error("Job already started or finished. Check the chat.");
}
async function control(msg) {
  if (msg.type === "snapshot") {
    const data = await records();
    return { paused: await paused(), jobs: data.map((job) => ({ ...job, review: review(job) })) };
  }
  if (msg.type === "pause") {
    await local.set({ [pauseKey]: true });
    return;
  }
  if (msg.type === "resume") {
    // Never release a backlog of messages on resume. Commit skips before enabling dispatch.
    const data = await records();
    if (!(await paused())) return;
    const now = Date.now();
    for (const job of data) {
      if (job.state !== "waiting") continue;
      if (job.follow || job.due <= now) {
        job.state = "skipped while paused";
        job.updated = now;
      } else await chrome.alarms.create(alarm(job.id), { when: job.due });
    }
    await write(data);
    await local.set({ [pauseKey]: false });
    return;
  }
  return edit(msg);
}
async function deliver(job) {
  const url = normalize(job.url);
  const end = job.follow ? job.until : job.due + LATE;
  if (url !== job.url || Date.now() < job.due || Date.now() > end) return "expired";
  if (job.kind === "test") return "test passed";
  if (job.kind === "open") {
    await chrome.tabs.create({ url, active: false });
    return "tab opened";
  }
  if (
    !["send", "check"].includes(job.kind) ||
    !url.startsWith("https://chatgpt.com/c/") ||
    !(await chrome.permissions.contains(access))
  )
    return "access missing";
  // A deferred check must stay on the original document, even after worker suspension.
  const id = job.follow?.tabId ?? (await chrome.tabs.create({ url, active: false })).id;
  // Never automate a tab the user has selected, a redirect or an ambiguous load.
  for (let i = 0; i < 20; i++) {
    await sleep(1000);
    const tab = await chrome.tabs.get(id);
    if (tab.active || tab.incognito || (tab.pendingUrl && tab.pendingUrl !== url))
      return "tab changed";
    if (tab.status !== "complete") continue;
    if (tab.url !== url) return "redirected";
    const [probe] = await chrome.scripting.executeScript({
      target: { tabId: id },
      func: guard,
      args: ["probe", 0, url, false, "worker", job.id],
    });
    if (!probe?.documentId || probe.result?.active) return "review tab";
    if (job.follow && probe.documentId !== job.follow.documentId) return "document changed";
    if (probe.result?.changed) return "tab changed";
    if (probe.result?.locked) {
      if (!job.until) return "editor locked";
      const next = Date.now() + INTERVAL;
      if (next + 5000 > job.until) return "lock wait expired";
      return { tabId: id, documentId: probe.documentId, next };
    }
    if (!probe.result?.ready) {
      if (job.follow) return "editor changed";
      continue;
    }
    const target = { tabId: id, documentIds: [probe.documentId] };
    await sleep(1500);
    const checked = await chrome.tabs.get(id);
    if (
      checked.active ||
      checked.url !== url ||
      checked.pendingUrl ||
      checked.status !== "complete"
    )
      return "tab changed";
    if (Date.now() < job.due || Date.now() + 3000 > end) return "expired";
    if (job.kind === "check") {
      const [last] = await chrome.scripting.executeScript({
        target,
        func: guard,
        args: ["probe", 0, url, false, "worker", job.id],
      });
      return last?.result?.ready ? "editor ready · no send" : "editor changed";
    }
    if (await paused()) return "skipped while paused";
    // Exactly one call capable of arming a send. No retries after this boundary.
    const [armed] = await chrome.scripting.executeScript({
      target,
      func: guard,
      args: ["arm", Date.now() + 3000, url, false, "worker", job.id],
    });
    if (!armed?.result?.active) return "blocked before send";
    for (let n = 0; n < 14; n++) {
      await sleep(1000);
      const [status] = await chrome.scripting.executeScript({
        target,
        func: guard,
        args: ["status", 0, url],
      });
      const result = status?.result;
      if (!result) return "check delivery";
      if (result.active || result.message.startsWith("One click attempted. Checking")) continue;
      if (result.message.startsWith("Clicked once."))
        return result.message.includes("still present")
          ? "click · draft remains"
          : "click · verify delivery";
      return "stopped · check tab";
    }
    return "check delivery";
  }
  return "editor unavailable";
}
const inFlight = new Set();
async function wake() {
  const jobs = await serial(async () => {
    const data = await records(),
      now = Date.now(),
      pending = [];
    const hold = await paused();
    for (const job of data) {
      if (job.state !== "waiting") continue;
      const next = job.follow?.next ?? job.due;
      if (next > now && !(hold && job.follow)) {
        await chrome.alarms.create(alarm(job.id), { when: next });
        continue;
      }
      job.updated = now;
      if (hold) job.state = "skipped while paused";
      else if (now - next > LATE || (job.follow && now >= job.until)) job.state = "expired";
      else {
        job.state = "claimed";
        pending.push(job);
      }
    }
    await write(data);
    for (const j of pending) inFlight.add(j.id);
    return pending;
  });
  await Promise.all(
    jobs.map(async (job) => {
      let result = "interrupted · verify delivery";
      try {
        result = await deliver(job);
      } catch {}
      await serial(async () => {
        try {
          const data = await records(),
            record = data.find((j) => j.id === job.id);
          if (record?.state === "claimed") {
            const delayed = typeof result === "object";
            if (delayed && !(await paused())) {
              await chrome.alarms.create(alarm(record.id), { when: result.next });
              record.follow = result;
              record.state = "waiting";
            } else {
              delete record.follow;
              record.state = delayed ? "skipped while paused" : result;
            }
            record.updated = Date.now();
            await write(data);
          }
        } finally {
          inFlight.delete(job.id);
        }
      });
    }),
  );
}
chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (sender.url !== chrome.runtime.getURL("popup.html")) return false;
  serial(() =>
    msg.type === "schedule" ? schedule(msg) : msg.type === "list" ? records() : control(msg),
  ).then(
    (value) => respond({ value }),
    (error) => respond({ error: error.message }),
  );
  return true;
});
chrome.alarms.onAlarm.addListener((a) => {
  if (a.name.startsWith("afterquota09:")) return wake();
});
chrome.runtime.onStartup.addListener(wake);
chrome.runtime.onInstalled.addListener(wake);
