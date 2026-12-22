function el(id) {
  return document.getElementById(id);
}
let target;
let requestNumber = 0,
  refresh;
function panel(name) {
  for (const [button, section] of [
    ["home", "overview"],
    ["saved", "library"],
    ["tests", "checks"],
    ["background", "queue"],
  ]) {
    el(section).hidden = button !== name;
    el(button).setAttribute("aria-pressed", String(button === name));
  }
  if (name === "saved") listRecords();
  if (name === "background") openQueue();
  else clearTimeout(window.queueRefresh);
}
for (const name of ["home", "saved", "tests", "background"]) el(name).onclick = () => panel(name);

async function listRecords() {
  const rows = el("rows");
  try {
    const data = await chrome.storage.local.get(null);
    const records = Object.entries(data)
      .filter(
        ([key, item]) =>
          /^afterquota:\/c\/[\w-]+$/.test(key) &&
          Number.isFinite(item?.due) &&
          item.due >= Date.now() - 86400000 &&
          item.due <= Date.now() + 86400000,
      )
      .sort((a, b) => a[1].due - b[1].due);
    rows.replaceChildren();
    el("count").textContent = records.length ? String(records.length) : "";
    if (!records.length)
      rows.textContent =
        "No saved chats yet. Enable Persistent Mode when scheduling to keep a local record.";
    for (const [key, item] of records) {
      const id = key.split("/").pop();
      const url = "https://chatgpt.com/c/" + id;
      const row = document.createElement("div"),
        info = document.createElement("div");
      row.className = "row";
      const title = document.createElement("b"),
        detail = document.createElement("p"),
        open = document.createElement("button");
      const kind = item.practice
        ? "Practice"
        : item.claimed
          ? "Attempt recorded"
          : item.due <= Date.now()
            ? "Time passed"
            : "Saved time";
      title.textContent = kind + " · " + id.slice(-8);
      detail.textContent = new Date(item.due).toLocaleString();
      const current = target?.url.replace(/\/$/, "") === url;
      open.textContent = current ? "This chat" : "Open";
      open.onclick = async () => {
        if (current) return panel("home");
        try {
          await chrome.tabs.create({ url });
        } catch {
          open.textContent = "Unavailable";
        }
      };
      info.append(title, detail);
      row.append(info, open);
      rows.append(row);
    }
  } catch {
    rows.textContent = "Local records unavailable.";
  }
}

function renderTimer(result) {
  const next = result.timer;
  el("live").hidden = !result.active || !next;
  if (el("live").hidden) return;
  const now = Date.now(),
    seconds = Math.max(0, Math.ceil((next.end - now) / 1000));
  el("phase").textContent = next.label.toUpperCase();
  el("remaining").textContent = [
    Math.floor(seconds / 3600),
    Math.floor(seconds / 60) % 60,
    seconds % 60,
  ]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
  el("progress").value = Math.min(
    1,
    Math.max(0, (now - next.start) / Math.max(1, next.end - next.start)),
  );
}

async function run(action, due, mode = "time") {
  clearTimeout(refresh);
  const request = ++requestNumber;
  if (action !== "status") panel("home");
  try {
    if (!target) {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!/^https:\/\/chatgpt\.com\/c\/[\w-]+\/?$/.test(tab?.url))
        throw Error(
          "Use Queue to reopen Claude or Gemini chats. This panel supports ChatGPT conversations.",
        );
      target = { id: tab.id, url: tab.url };
    }
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: target.id },
      func: guard,
      args: [action, due || 0, target.url, el("remember").checked, mode],
    });
    if (request !== requestNumber) return;
    renderTimer(result);
    el("status").textContent = result.message;
    el("tests").disabled = !!result.active;
    if (action !== "status") listRecords();
    if (
      !result.active &&
      chrome.storage &&
      ["status", "cancel", "practice", "forget", "arm"].includes(action)
    ) {
      const [{ result: saved }] = await chrome.scripting.executeScript({
        target: { tabId: target.id },
        func: guard,
        args: ["recover", 0, target.url],
      });
      if (request !== requestNumber) return;
      el("record").hidden = !saved.warning;
      el("warning").textContent = saved.warning || "";
      el("practice").disabled = !!saved.warning;
      el("agree").disabled = !!saved.practice || (!!saved.warning && !saved.due);
      if (saved.due) {
        el("mode").value = saved.grace ? "grace" : "time";
        configureMode();
        el("when").value = minuteText(saved.due);
        el("remember").checked = true;
        el("hint").textContent = "Restored time. No new timer started.";
      } else if (action === "forget" || saved.warning) {
        el("when").value = "";
        el("hint").textContent = "Review this chat before starting a new timer.";
      }
    }
    if (result.active) el("notice").value = "";
    const checking = result.message === "One click attempted. Checking the message box.";
    if (result.active || checking) refresh = setTimeout(() => run("status"), 1000);
    if (el("tests").disabled && !el("checks").hidden) panel("home");
    el("setup").hidden = result.active || checking;
    el("cancel").hidden = !result.active;
    el("agree").checked = false;
    el("arm").disabled = true;
  } catch (error) {
    if (request !== requestNumber) return;
    el("live").hidden = true;
    el("status").textContent = target
      ? "Cannot reach this chat. Check the tab and reopen the extension."
      : error.message;
  }
}
function resetConsent() {
  el("agree").checked = false;
  el("arm").disabled = true;
}
el("notice").oninput = () => {
  resetConsent();
  el("when").value = "";
  try {
    const { due } = resetTime(el("notice").value);
    el("when").value = minuteText(due);
    el("hint").textContent =
      "Proposed send · " + new Date(due).toLocaleString() + " · PC time. Check the date and time.";
  } catch (error) {
    el("hint").textContent = error.message;
  }
};
el("when").oninput = () => {
  resetConsent();
  el("notice").value = "";
  el("hint").textContent = "Manual time selected. No automatic buffer.";
};
el("agree").onchange = () => {
  el("arm").disabled = !el("agree").checked;
};
el("arm").onclick = () => {
  const mode = el("mode").value;
  if (!el("agree").checked || (mode !== "unlock" && !el("when").reportValidity())) return;
  resetConsent();
  try {
    run("arm", mode === "unlock" ? 0 : localMinute(el("when").value), mode);
  } catch (error) {
    el("status").textContent = error.message;
  }
};
function configureMode() {
  resetConsent();
  const mode = el("mode").value;
  const unlock = mode === "unlock";
  el("clock").hidden = unlock;
  el("remember").disabled = unlock;
  if (unlock) el("remember").checked = false;
  el("persist").textContent = unlock
    ? "Unlock mode requires the original tab."
    : "Save this chat ID and time locally. Confirm again after a restart.";
  el("modeHelp").textContent = unlock
    ? "Use only after you see a limit. Any unlock lasting 30 seconds can trigger a send, including a model switch. No restart backup."
    : mode === "grace"
      ? "At the chosen time, wait for 30 seconds of readiness. A fallback model may respond."
      : "";
  el("arm").textContent = unlock ? "Watch for one unlock and send" : "Schedule one send";
}
el("mode").onchange = configureMode;
el("simulate").onclick = () => run("dry", 0, "demo");
el("remember").onchange = resetConsent;
el("practice").onclick = () => run("practice");
el("forget").onclick = () => run("forget");
el("inspect").onclick = () => run("inspect");
el("dry").onclick = () => run("dry", Date.now() + 15000);
el("cancel").onclick = () => run("cancel");
async function prune() {
  if (!chrome.storage || !navigator.locks) return;
  const local = chrome.storage.local;
  const expired = (item) => item && Number.isFinite(item.due) && Date.now() > item.due + 86400000;
  for (const [key, item] of Object.entries(await local.get(null))) {
    if (!key.startsWith("afterquota:/c/") || !expired(item)) continue;
    // Recheck immediately before removing an expired record.
    if (expired((await local.get(key))[key])) await local.remove(key);
  }
}
prune()
  .catch(() => {})
  .finally(() => {
    listRecords();
    run("status");
  });
