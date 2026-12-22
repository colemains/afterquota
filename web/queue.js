let selected,
  held = false,
  renderNumber = 0;
const originPermission = { origins: ["https://chatgpt.com/*"] };
async function requestQueue(message) {
  const reply = await chrome.runtime.sendMessage(message);
  if (!reply || reply.error) throw Error(reply?.error || "Worker unavailable.");
  return reply.value;
}
function queueMode() {
  const kind = el("kind").value;
  el("opt").hidden = !["check", "send"].includes(kind);
  el("sendConsent").hidden = kind !== "send";
  el("qWait").checked = false;
  el("qAgree").checked = false;
  el("add").disabled = held || kind === "send";
  el("add").textContent = {
    test: "Queue test",
    check: "Queue editor check",
    open: "Queue tab return",
    send: "Queue one send",
  }[kind];
  el("qHelp").textContent = {
    check:
      "Opens a background ChatGPT tab and checks for an empty, enabled editor. No typing or sending.",
    test: "Records a test result at the chosen time. No chat opens and no prompt is sent.",
    open: "Opens the saved URL in a new tab. No prompt is sent.",
    send: "Separate opt-in for this job only. Keep this chat untouched until the attempt.",
  }[kind];
}
function queueError(e) {
  el("qStatus").textContent = e.message;
}
async function showJobs() {
  clearTimeout(window.queueRefresh);
  try {
    const request = ++renderNumber;
    const { jobs, paused } = await requestQueue({ type: "snapshot" });
    if (request !== renderNumber) return;
    if (held !== paused) {
      held = paused;
      queueMode();
    }
    el("pause").disabled = false;
    el("pause").textContent = held ? "Resume future jobs" : "Pause queue";
    el("pauseInfo").textContent = held
      ? "Paused across restarts. Jobs due while paused are skipped."
      : "Pause stops waiting jobs only. In-progress jobs and This chat timers are separate.";
    const rows = el("jobs");
    rows.replaceChildren();
    if (!jobs.length) rows.textContent = "No jobs yet.";
    const waiting = (j) => ["waiting", "claimed"].includes(j.state);
    el("clearJobs").disabled = !jobs.some((j) => !waiting(j) && !j.review);
    jobs.sort(
      (a, b) =>
        Number(waiting(b)) - Number(waiting(a)) ||
        Number(b.review) - Number(a.review) ||
        (waiting(a) ? a.due - b.due : b.updated - a.updated),
    );
    for (const job of jobs) {
      const row = document.createElement("div"),
        info = document.createElement("div");
      row.className = "row";
      const title = document.createElement("b"),
        detail = document.createElement("p");
      const url = new URL(job.url);
      title.textContent = url.hostname + " · " + url.pathname.slice(-8) + " · " + job.kind;
      detail.textContent =
        (job.reviewed ? "Reviewed · " : "") +
        (job.follow && job.state === "waiting" ? "Locked · next check" : job.state) +
        " · " +
        new Date(waiting(job) ? (job.follow?.next ?? job.due) : job.updated).toLocaleString();
      info.append(title, detail);
      row.append(info);
      if (job.state === "waiting") {
        const btn = document.createElement("button");
        btn.textContent = "Cancel";
        btn.onclick = async () => {
          btn.disabled = true;
          try {
            await requestQueue({ type: "cancel", id: job.id });
            el("qStatus").textContent = "Job canceled.";
          } catch (e) {
            queueError(e);
          }
          await showJobs();
        };
        row.append(btn);
      }
      if (job.review) {
        const btn = document.createElement("button");
        btn.textContent = "Review";
        btn.onclick = async () => {
          if (
            !confirm(
              "Have you checked the chat for this attempt? Marking it reviewed unlocks scheduling. It does not send a message.",
            )
          )
            return;
          try {
            await requestQueue({ type: "review", id: job.id });
          } catch (e) {
            queueError(e);
          }
          await showJobs();
        };
        row.append(btn);
      }
      rows.append(row);
    }
  } catch (e) {
    queueError(e);
  }
  if (!el("queue").hidden) window.queueRefresh = setTimeout(showJobs, 3000);
}
async function openQueue() {
  selected = null;
  el("qSetup").hidden = true;
  el("kind").value = "test";
  queueMode();
  showJobs();
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const valid =
      /^https:\/\/(?:chatgpt\.com\/c|claude\.ai\/chat|gemini\.google\.com\/(?:u\/\d+\/)?app)\/[\w-]+\/?$/;
    if (tab.incognito || !valid.test(tab.url))
      throw Error("Open a non-private ChatGPT, Claude or Gemini conversation to add a job.");
    selected = { tabId: tab.id, url: tab.url.replace(/\/$/, "") };
    el("qSend").disabled = !selected.url.startsWith("https://chatgpt.com/");
    el("qCheck").disabled = el("qSend").disabled;
    el("qStatus").textContent =
      "Selected · " + new URL(selected.url).hostname + " · " + selected.url.slice(-8);
    el("qTime").value = minuteText(Date.now() + 180000);
    el("qSetup").hidden = false;
  } catch (e) {
    queueError(e);
  }
}
el("grant").onclick = async () => {
  try {
    const ok = await chrome.permissions.request(originPermission);
    el("qStatus").textContent = ok
      ? "ChatGPT access granted. No job scheduled."
      : "Access declined. No job scheduled.";
  } catch (e) {
    queueError(e);
  }
};
el("kind").onchange = queueMode;
el("qTime").oninput = queueMode;
el("qWait").onchange = () => {
  el("qAgree").checked = false;
  el("add").disabled = held || el("kind").value === "send";
};
el("qAgree").onchange = () => {
  el("add").disabled = held || !el("qAgree").checked;
};
el("add").onclick = async () => {
  const kind = el("kind").value,
    consent = el("qAgree").checked;
  if (held || !selected || (kind === "send" && !consent)) return;
  el("add").disabled = true;
  try {
    const due = localMinute(el("qTime").value);
    await requestQueue({
      type: "schedule",
      ...selected,
      kind,
      due,
      consent,
      wait: el("qWait").checked,
    });
    el("qStatus").textContent = "Queued · " + new Date(due).toLocaleString();
  } catch (e) {
    queueError(e);
  }
  queueMode();
  await showJobs();
};
el("clearJobs").onclick = async () => {
  try {
    await requestQueue({ type: "clear" });
    await showJobs();
  } catch (e) {
    queueError(e);
  }
};

el("pause").onclick = async () => {
  el("pause").disabled = true;
  try {
    await requestQueue({ type: held ? "resume" : "pause" });
  } catch (e) {
    queueError(e);
  }
  await showJobs();
};
