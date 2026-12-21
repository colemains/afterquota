const alarm = "return-to-chat";
const paths = {
  "chatgpt.com": /^\/c\/[a-zA-Z0-9_-]+\/?$/,
  "claude.ai": /^\/chat\/[a-zA-Z0-9_-]+\/?$/,
  "gemini.google.com": /^\/(?:u\/\d+\/)?app\/[a-zA-Z0-9_-]+\/?$/
};

function chatURL(raw) {
  const url = new URL(raw);
  if (url.protocol !== "https:" || url.port || url.username || url.password ||
      !Object.hasOwn(paths, url.hostname) || !paths[url.hostname].test(url.pathname)) {
    throw new Error("Open an existing ChatGPT, Claude or Gemini chat first.");
  }
  return url.origin + url.pathname;
}

async function handle(message) {
  const {job} = await chrome.storage.local.get("job");
  if (message.type === "cancel") {
    await chrome.storage.local.remove("job");
    await chrome.alarms.clear(alarm);
    return {};
  }
  if (message.type === "schedule") {
    if (job) return {job, error: "Cancel the current return first."};
    if (!Number.isFinite(message.when) || message.when <= Date.now()) {
      return {error: "Choose a future time."};
    }
    const next = {url: chatURL(message.url), when: message.when};
    await chrome.storage.local.set({job: next});
    await chrome.alarms.create(alarm, {when: next.when});
    return {job: next};
  }
  if (job && message.type === "wake") {
    if (job.when > Date.now()) {
      await chrome.alarms.create(alarm, {when: job.when});
    } else {
      const url = chatURL(job.url);
      await chrome.storage.local.remove("job");
      await chrome.tabs.create({url, active: false});
      return {};
    }
  }
  return {job};
}

let pending = Promise.resolve();
function enqueue(message) {
  pending = pending.then(() => handle(message)).catch(error => ({error: error.message}));
  return pending;
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  enqueue(message).then(respond);
  return true;
});
chrome.alarms.onAlarm.addListener(event => {
  if (event.name === alarm) enqueue({type: "wake"});
});
chrome.runtime.onStartup.addListener(() => enqueue({type: "wake"}));
