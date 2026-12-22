// Injected only into the selected tab, in Chrome's isolated extension world.
function guard(action, due, expected, remember = false, mode = "time", ticket = "") {
  const state = (globalThis.afterQuotaPreview ??= { active: false, message: "Ready for a timer." });
  const report = () => ({
    active: state.active,
    message: state.message,
    timer: state.active ? state.timer : null,
  });
  const key = "afterquota:" + location.pathname.replace(/\/$/, "");
  const store = globalThis.chrome?.storage?.local;
  const ttl = 86400000;
  async function savedTime() {
    if (!store) return null;
    const entry = (await store.get(key))[key];
    if (!entry || !Number.isFinite(entry.due) || Date.now() > entry.due + ttl) return null;
    return entry;
  }
  if (action === "recover")
    return savedTime().then((entry) => {
      if (!entry) return {};
      const text = new Date(entry.due).toLocaleString();
      if (entry.practice)
        return {
          practice: true,
          due: entry.due,
          warning:
            "Practice record · " + text + ". No send scheduled. Clear this record after testing.",
        };
      if (entry.claimed)
        return {
          warning:
            "Attempt recorded for " +
            text +
            ". Verify delivery in the chat before clearing. No replay.",
        };
      if (entry.due <= Date.now())
        return {
          warning: "Saved time passed · " + text + ". Check the chat before choosing a new time.",
        };
      return {
        due: entry.due,
        grace: entry.grace === true,
        warning:
          "Saved time · " +
          text +
          ". Check the account and chat. Confirm again to schedule in this tab.",
      };
    });
  if (action === "forget" || action === "practice") {
    if (!navigator.locks || !store || location.href !== expected)
      return reportResult("Storage unavailable or chat changed.");
    return navigator.locks.request(key, { ifAvailable: true }, async (lock) => {
      if (!lock || state.active)
        return reportResult("A timer is active. Cancel in the original tab first.");
      if (action === "practice") {
        if (await savedTime()) return reportResult("Review the existing record first.");
        await store.set({
          [key]: { due: Math.ceil(Date.now() / 60000) * 60000 + 600000, practice: true },
        });
        return reportResult(
          "Practice time saved. No send scheduled. Refresh this chat and reopen AfterQuota.",
        );
      }
      await store.remove(key);
      return reportResult("Saved record cleared.");
    });
  }
  function reportResult(message) {
    return { active: state.active, message };
  }
  if (action === "cancel") state.cancel?.();
  if (state.active || !["dry", "arm", "inspect", "probe"].includes(action)) return report();
  const reject = (message) => {
    state.message = message;
    return report();
  };
  const same = () =>
    location.href === expected && /^https:\/\/chatgpt\.com\/c\/[\w-]+\/?$/.test(expected);
  const visible = (node) =>
    node?.getClientRects().length > 0 && getComputedStyle(node).visibility !== "hidden";
  const shown = (selector) => Array.from(document.querySelectorAll(selector)).some(visible);
  const field =
    'textarea,[contenteditable="true"],[contenteditable=""],[contenteditable="plaintext-only"]';
  const scope =
    'form,[role="form"],[data-testid="composer"],[data-type="unified-composer"],#thread-bottom-container,[data-testid="composer-container"]';
  const excluded =
    'aside,nav,dialog,[role="dialog"],[role="search"],[data-message-author-role],article,[inert],[aria-hidden="true"]';
  function find() {
    const inputs = [...document.querySelectorAll(field)].filter(visible);
    const candidates = [...new Set([...document.querySelectorAll("#prompt-textarea"), ...inputs])]
      .filter((n) => visible(n) && !n.closest(excluded) && !n.parentElement?.closest(field))
      .filter(
        (n) =>
          n.id === "prompt-textarea" ||
          (n.closest(scope) &&
            (n.matches(
              '.ProseMirror,[data-testid="prompt-textarea"],[data-lexical-editor="true"],[name="prompt"]',
            ) ||
              n.closest(
                '[data-testid="composer"],[data-type="unified-composer"],#thread-bottom-container,[data-testid="composer-container"]',
              ) ||
              n.closest(scope).querySelector('button[data-testid="send-button"]') ||
              n === document.activeElement)),
      );
    const counts =
      inputs.length +
      " visible editors, " +
      inputs.filter((n) => n.closest(scope)).length +
      " in recognized containers, " +
      document.querySelectorAll("iframe").length +
      " frames.";
    return { candidates, counts };
  }
  let composer, form;
  function select() {
    const { candidates, counts } = find();
    if (candidates.length > 1)
      return "Multiple possible chat boxes. Close other editors and retry.";
    if (!candidates.length)
      return "No standard chat box detected. " + counts + " Click the empty chat box, then retry.";
    const node = candidates[0];
    const container = node.closest(scope);
    if (composer && (composer !== node || form !== container))
      return "Chat box changed. Start a new timer.";
    composer = node;
    form = container;
    if (
      form &&
      [...form.querySelectorAll(field)].some(
        (other) => visible(other) && other !== node && !node.contains(other),
      )
    )
      return "Multiple editors in this form. Close other editors and retry.";
    return "";
  }
  const content = () => (composer.tagName === "TEXTAREA" ? composer.value : composer.textContent);
  const locked = () =>
    !!(
      composer.closest('[aria-disabled="true"],[aria-readonly="true"]') ||
      composer.matches('textarea:disabled,textarea[readonly],[contenteditable="false"]')
    );
  function reason(allowLock = false) {
    if (mode === "worker" && document.visibilityState !== "hidden")
      return "Background tab became visible.";
    if (!same()) return "Chat URL changed. Reopen the extension.";
    const issue = select();
    if (issue) return issue;
    if (!visible(composer)) return "The message box is hidden. Return to the normal chat view.";
    if (shown('[data-testid="stop-button"]'))
      return "A response appears active. Wait for it to finish.";
    if (shown('dialog[open],[aria-modal="true"]'))
      return "A dialog is open. Close it and try again.";
    if (
      (composer.tagName !== "TEXTAREA" &&
        !composer.isContentEditable &&
        !(allowLock && composer.matches('[contenteditable="false"]'))) ||
      (!allowLock && locked())
    )
      return "The message box is locked or uses a different editor. Check whether ChatGPT is allowing messages.";
    if (!form?.contains(composer))
      return "Editor found, but its surrounding controls are unfamiliar. Layout check failed.";
    if (
      form.querySelector(
        '[data-testid*="attachment"],[data-testid*="file-preview"],[aria-label*="Remove file"]',
      ) ||
      Array.from(form.querySelectorAll('input[type="file"]')).some((input) => input.files.length)
    )
      return "File controls indicate a possible attachment. Try a plain text chat.";
    if (form.querySelector("img,video,audio"))
      return "Media found near the input. An icon can also trigger this check.";
    return "";
  }
  const safe = () => !reason();
  const empty = () => content() === "" && !composer.querySelector('img,[contenteditable="false"]');
  const check = () =>
    reason() ||
    (!empty()
      ? "Draft or formatting detected. Save your draft elsewhere and try an empty box."
      : "");
  // Pin a background operation to one uninterrupted, hidden document.
  // No message or banner contents are returned to the worker.
  if (mode === "worker" && ticket) {
    if (action === "probe" && !state.worker) {
      const pin = (state.worker = { ticket, changed: false });
      const stopWatching = new AbortController();
      function invalidate() {
        pin.changed = true;
        stopWatching.abort();
      }
      for (const event of [
        "visibilitychange",
        "pagehide",
        "pointerdown",
        "keydown",
        "input",
        "paste",
        "popstate",
        "hashchange",
      ])
        window.addEventListener(event, invalidate, { signal: stopWatching.signal, capture: true });
      window.navigation?.addEventListener("navigate", invalidate, { signal: stopWatching.signal });
      pin.release = () => stopWatching.abort();
    }
    const pin = state.worker;
    if (
      !pin ||
      pin.ticket !== ticket ||
      pin.changed ||
      !same() ||
      document.visibilityState !== "hidden"
    )
      return { changed: true, active: false, ready: false };
    if (action === "probe") {
      const issue = reason(true);
      if (pin.node && (pin.node !== composer || pin.container !== form))
        return { changed: true, active: false };
      if (issue || !empty()) return { active: false, ready: false, changed: !!pin.node };
      pin.node = composer;
      pin.container = form;
      return { ready: !locked(), locked: locked(), active: false };
    }
    if (action === "arm") {
      pin.release();
      if (reason() || !pin.node || pin.node !== composer || pin.container !== form || !empty())
        return reject("Editor changed. No send.");
    }
  }
  if (action === "probe") return { ready: !check(), active: false };
  function sendControl() {
    const controls = [...form.querySelectorAll('button,[role="button"]')].filter(
      (b) =>
        visible(b) &&
        !composer.contains(b) &&
        !b.closest(excluded) &&
        (!b.closest("form") || b.closest("form").contains(composer)),
    );
    const matches = controls.filter((b) => {
      const label = (b.getAttribute("aria-label") || b.title || "").trim();
      if (label && !/^send( message| prompt)?( to chatgpt)?$/i.test(label)) return false;
      return !!label || b.dataset.testid === "send-button";
    });
    if (matches.length > 1) return { error: "Multiple Send controls. No click.", halt: true };
    if (!matches.length)
      return {
        error: "Send not identified among " + controls.length + " visible controls. No click.",
      };
    const button = matches[0];
    if (
      button.disabled ||
      button.matches(":disabled") ||
      button.closest('[aria-disabled="true"]') ||
      getComputedStyle(button).pointerEvents === "none"
    )
      return { error: "Send is disabled. No click." };
    return { button };
  }
  if (action === "inspect") {
    const issue = reason();
    if (issue) return reject(issue);
    if (empty()) return reject("Type Continue in the empty chat box first. Leave it unsent.");
    const result = sendControl();
    return reject(result.error || "One enabled Send control found. No click.");
  }
  // A lock signal is local UI state. It does not establish quota or model identity.
  const unlock = action === "arm" && mode === "unlock";
  const demo = action === "dry" && mode === "demo";
  const monitor = unlock || demo || (action === "arm" && mode === "grace");
  const eligible = () =>
    reason(true) || (!empty() ? "Draft or formatting detected. Leave the box empty." : "");
  const blocked = monitor ? eligible() : check();
  if (monitor && blocked) return reject(blocked);
  if (unlock && !locked())
    return reject("This box is already enabled. No timer started. Use a reset time instead.");
  if (unlock && remember)
    return reject("Unlock-only mode needs the original tab. Turn off restart backup.");
  if (unlock || demo) due = Date.now();
  const expires = due + (unlock ? 8 * 3600000 : demo ? 60000 : monitor ? 1800000 : 120000);
  let readySince = null,
    lastSeen = null;
  const overdue = () => Date.now() > expires;

  if (action === "dry" && !demo) {
    composer = null;
    form = null;
  }
  if (blocked && action !== "dry") return reject(blocked);
  if (
    !Number.isFinite(due) ||
    (!unlock && !demo && due <= Date.now()) ||
    due > Date.now() + 86400000
  )
    return reject("Choose a future time within 24 hours.");
  const controller = new AbortController();
  let timer;
  let release, backup;
  let writing = Promise.resolve();
  function stop(message) {
    if (backup) writing.finally(() => release?.());
    else release?.();
    clearTimeout(timer);
    controller.abort();
    state.active = false;
    state.cancel = null;
    state.message = message;
  }
  const cancel = (state.cancel = () => {
    if (backup && !backup.claimed) writing = writing.then(() => store.remove(key)).catch(() => {});
    stop("Canceled. No send attempted.");
  });
  const suspend = () => stop("Tab closed or reloaded. Review saved time before scheduling.");
  state.active = true;
  const started = Date.now();
  state.timer = {
    start: started,
    end: demo ? due + 10000 : unlock ? expires : due,
    label: demo
      ? "Simulated lock"
      : unlock
        ? "Watch time left"
        : action === "dry"
          ? "Timer test"
          : "Scheduled time in",
  };
  state.message =
    (action === "dry" ? "Test only until " : "One send scheduled for ") +
    new Date(due).toLocaleString();
  if (demo) state.message = "Test only · Simulating a locked box for 10 seconds.";
  else if (unlock)
    state.message = "Waiting for this box to unlock until " + new Date(expires).toLocaleString();
  else if (monitor) state.message += " · Allow up to 30 minutes for the box to unlock.";
  for (const event of [
    "pointerdown",
    "keydown",
    "beforeinput",
    "input",
    "paste",
    "drop",
    "pagehide",
    "popstate",
    "hashchange",
  ])
    window.addEventListener(
      event,
      (e) => {
        if (e.isTrusted && e.type === "pagehide" && backup) return suspend();
        if (e.isTrusted && !(state.inserting && ["beforeinput", "input"].includes(event))) cancel();
      },
      { capture: true, signal: controller.signal },
    );
  window.navigation?.addEventListener(
    "navigate",
    (e) => (e.navigationType === "reload" && backup ? suspend() : cancel()),
    { signal: controller.signal },
  );
  if (mode === "worker")
    document.addEventListener("visibilitychange", cancel, { signal: controller.signal });
  async function attempt() {
    if (controller.signal.aborted) return;
    if (Date.now() < due) {
      timer = setTimeout(attempt, due - Date.now());
      return;
    }
    if (!same()) return cancel();
    if (overdue()) return stop("Time window expired. No click.");
    if (monitor) {
      const issue = eligible();
      if (issue) return stop("Stopped. " + issue);
      const now = Date.now();
      const interval = demo ? 1000 : 5000;
      const hold = demo ? 5000 : 30000;
      const prefix = demo ? "Test only · " : "";
      if (lastSeen !== null && (now - lastSeen > interval * 3 || now < lastSeen)) readySince = null;
      lastSeen = now;
      if (locked() || (demo && now - due < 10000)) {
        readySince = null;
        state.timer =
          demo && now < due + 10000
            ? { start: due, end: due + 10000, label: "Simulated lock" }
            : { start: due, end: expires, label: "Watch time left" };
        state.message =
          prefix +
          (demo
            ? "Simulated wait or locked input."
            : "Box locked. Waiting until " + new Date(expires).toLocaleString());
        timer = setTimeout(attempt, interval);
        return;
      }
      if (readySince === null) readySince = now;
      if (now - readySince < hold) {
        state.timer = { start: readySince, end: readySince + hold, label: "Readiness check" };
        state.message =
          prefix +
          "Box enabled. Rechecking for " +
          Math.ceil((hold - now + readySince) / 1000) +
          " seconds.";
        timer = setTimeout(attempt, interval);
        return;
      }
      if (demo) return stop("Unlock simulation passed. Editor ready. No message sent.");
    }
    const issue = check();
    if (issue) return stop((action === "dry" ? "Timer passed. No send. " : "Stopped. ") + issue);
    if (action === "dry") return stop("Timer passed. Composer ready. No message sent.");
    try {
      if (backup) {
        const entry = await savedTime();
        if (controller.signal.aborted) return;
        if (!entry || entry.claimed || entry.due !== due) return stop("Record changed. No click.");
        // Persist the attempt before touching the editor, including across abrupt shutdowns.
        backup.claimed = true;
        const commit = store.set({ [key]: backup });
        writing = commit.catch(() => {});
        await commit;
        if (controller.signal.aborted) return;
        if (Date.now() < due || overdue() || check())
          return stop("Chat or clock changed. No click.");
      }
      composer.focus({ preventScroll: true });
      if (controller.signal.aborted || document.activeElement !== composer || !safe() || !empty())
        return cancel();
      state.inserting = true;
      try {
        document.execCommand("insertText", false, "Continue");
      } finally {
        state.inserting = false;
      }
      const deadline = Date.now() + 5000;
      state.timer = { start: Date.now(), end: deadline, label: "Send check" };
      state.message = "Draft inserted. Waiting up to five seconds for Send.";
      function dispatch() {
        if (controller.signal.aborted) return;
        try {
          const issue = reason();
          if (issue) return stop("No click. " + issue);
          if (content() !== "Continue" || composer.querySelector('img,[contenteditable="false"]'))
            return stop("Draft did not match Continue. No click.");
          if (Date.now() < due || overdue() || Date.now() > deadline + 1000)
            return stop("Timer delayed. No click.");
          const { button, error, halt } = sendControl();
          if (!button) {
            if (halt || Date.now() >= deadline) return stop(error);
            timer = setTimeout(dispatch, 200);
            return;
          }
          // Disarm before calling the page. Never send an Enter key or retry a click.
          stop("One click attempted. Checking the message box.");
          button.click();
          const marker = state.cancel;
          setTimeout(() => {
            if (
              state.active ||
              state.cancel !== marker ||
              state.message !== "One click attempted. Checking the message box."
            )
              return;
            state.message =
              !same() || !composer.isConnected
                ? "One click attempted. Chat changed. Check delivery."
                : content() === "Continue"
                  ? "Clicked once. Draft still present. No retry."
                  : "Clicked once. Draft changed or cleared. Check the chat for delivery.";
          }, 1800);
        } catch {
          stop("Could not confirm submission. Check the chat. No retry.");
        }
      }
      timer = setTimeout(dispatch, 250);
    } catch {
      stop("Stopped. Inspect the composer before continuing.");
    }
  }
  if (action === "arm" && remember && (!store || !navigator.locks)) {
    stop("Local recovery unavailable. No timer started.");
    return report();
  }
  if (action === "arm" && navigator.locks) {
    // The callback holds the origin-scoped lock until the timer stops or this document closes.
    return new Promise((resolve) => {
      const fail = () => {
        if (!controller.signal.aborted) stop("Cannot reserve this chat. No send scheduled.");
        resolve(report());
      };
      try {
        navigator.locks
          .request(key, { ifAvailable: true }, (lock) => {
            if (controller.signal.aborted) return resolve(report());
            if (!lock) {
              stop("Another tab already has a timer for this chat. No second send scheduled.");
              return resolve(report());
            }
            return new Promise((done) => {
              release = done;
              async function begin() {
                if (store) {
                  if (mode !== "worker") {
                    const jobs = (await store.get("queue09")).queue09 || [];
                    if (controller.signal.aborted) return resolve(report());
                    if (
                      jobs.some(
                        (j) =>
                          j.kind === "send" &&
                          j.url === location.href.replace(/\/$/, "") &&
                          (["waiting", "claimed"].includes(j.state) ||
                            (!j.reviewed &&
                              j.updated > Date.now() - 7 * 86400000 &&
                              /^(click|check delivery|interrupted|stopped)/.test(j.state))),
                      )
                    ) {
                      stop("Check Queue for a pending send or delivery review.");
                      return resolve(report());
                    }
                  }
                  const previous = await savedTime();
                  if (controller.signal.aborted) return resolve(report());
                  if (
                    previous &&
                    (unlock ||
                      previous.practice ||
                      previous.claimed ||
                      previous.due !== due ||
                      due <= Date.now())
                  ) {
                    stop("Review and clear the existing record first.");
                    return resolve(report());
                  }
                  if (remember) {
                    backup = { due, claimed: false, grace: mode === "grace" };
                    const write = store.set({ [key]: backup });
                    writing = write.catch(() => {});
                    await write;
                    if (controller.signal.aborted) return resolve(report());
                    state.message += " · Time saved locally.";
                  } else if (previous) {
                    stop("Keep recovery enabled or clear the record first.");
                    return resolve(report());
                  }
                }
                timer = setTimeout(attempt, Math.max(0, due - Date.now()));
                resolve(report());
              }
              begin().catch(fail);
            });
          })
          .catch(fail);
      } catch {
        fail();
      }
    });
  }
  timer = setTimeout(attempt, due - Date.now());
  if (action === "dry" && blocked) state.message += ". " + blocked;
  return report();
}
