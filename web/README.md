# AfterQuota Web · 1.0 RC2

Experimental, separate from the desktop worker. Test on a disposable plain text conversation in desktop Chrome or Edge. Avoid chats with files, projects, agents, connectors, tools or sensitive actions. Disable other auto-send tools first.

## Quick start

From a checkout of this repository, run the following commands with Node.js 24 or later. The extension itself uses no runtime dependencies.

```sh
cd web
npm run build
```

Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked** and select `web/dist`. For a packaged download, select the extracted folder containing `manifest.json`. Chrome may show numeric version 0.10.1. The release label is 1.0.0-rc.2. Keep the older reminder-only companion disabled when testing this extension.

| Interface | Available behavior |
| --- | --- |
| ChatGPT web | One scheduled “Continue” attempt in a supported conversation, optional restart recovery and queue |
| Claude and Gemini web | Reopen an existing conversation in a background tab |
| Desktop and native clients | See the separate Python project at the repository root |

The extension cannot verify an account reset. A message box may become available because the site changed models. A click cannot prove delivery. Use only where permitted by your provider.

## Pause and delivery review

**Pause queue** persists locally across restarts. It blocks new queue jobs and skips waiting jobs whose times pass during the pause. **Resume future jobs** restores only upcoming jobs. Jobs already claimed and timers on **This chat** are independent. Cancel a tab timer from its original tab.

After a click or uncertain submission, inspect the conversation before selecting **Review**. This marks the attempt reviewed without sending a message. While an unresolved record is retained, the extension blocks another send to that chat. Clearing finished history leaves unresolved attempts intact. The check applies to one extension installation and browser profile.

## Try Queue first

Open an existing chat in a regular Chrome profile. Choose **Queue → Test recovery · no send**, leave the proposed time a few minutes ahead, and click **Queue test**. Verify that the row is waiting. Close the popup, fully exit Chrome and reopen it shortly after the due time. Open Queue to look for **test passed**. This tests only alarm handling and local records. No tab opens and no message is sent. Chrome must run again within five minutes of the due time.

### Check the background editor without sending

On a regular ChatGPT conversation, choose **Queue → ChatGPT · check editor only**. Grant optional ChatGPT site access, return to Queue if the popup closes, then choose a future time and click **Queue editor check**. Leave the new tab in the background. **editor ready · no send** means the extension saw an empty, enabled editor twice. This check cannot type, click Send or verify your account quota.

### If the editor is locked

For **check editor only** and **send Continue once**, the optional wait checkbox allows a local check about once a minute for up to 30 minutes from the scheduled time. It applies only to the same visibly rendered, empty editor with an explicit disabled or read-only state. There are no test prompts. Missing editors, changed documents and dialogs do not qualify. An unlocked editor can belong to a fallback model.

The queue saves the tab and document identifiers during this wait. Cancel a waiting job before its next check. Pausing during the wait skips it. A browser restart during this stage will usually invalidate the original document. The job stops instead of opening another tab. This is separate from restarting before a scheduled job first wakes.

### Background jobs

- **Test recovery** is the default. It writes a local result only.
- **Reopen chat only** opens the saved URL in a background tab. Supports ordinary chatgpt.com/c/, claude.ai/chat/ and gemini.google.com/app/ conversations, including Gemini /u/number/app/ links. The URL must have no query or fragment. Claude and Gemini web support ends here.
- **ChatGPT · send Continue once** is experimental. Use a disposable text-only conversation. Grant optional access to chatgpt.com, verify the job type and time, and check the one-send box. If Chrome closes the popup while granting access, reopen it and choose the job again. The worker opens a NEW background tab at the scheduled time and attempts one fixed message in that chat. Keep this new tab in the background during dispatch. It stops on a different URL, missing access, a blocked editor or an uncertain send. Inspect the chat to confirm delivery. The worker does not detect actual quota resets.
- Unlike a timer on **This chat**, a Queue job survives closing or editing the original tab and does not ask again on restart. Never use it on a shared profile. The account, chat history, tools or selected model could change before dispatch. Cancel waiting jobs in Queue before making changes. The Cancel control disappears once claimed. No replay after an interrupted attempt.
- Chrome alarms can run late. The extension does not wake a powered-off PC. Schedule up to 20 different chats up to seven days ahead. A job over five minutes late expires. A restart restores pending alarms. History distinguishes a click from verified delivery. Clear completed history from Queue.
- Queue records include the private chat URL, action, random ID, local timing and status. They use extension-local storage. Up to 50 finished jobs plus unresolved attempts are displayed for seven days, with older entries pruned on later queue writes. No conversation text or authentication details are stored. Optional site access stays granted until revoked in Chrome extension settings. The timer-only test and tab returns do not require site access. The editor check does. Removing or disabling the extension stops its worker.

## Dashboard

- **This chat** shows a countdown while the popup is open. Close and reopen the popup to see the same timer. Keep the original chat tab open. During an unlock watch, the countdown shows how long the watch has left, not when quota will reset.
- **Saved** lists local recovery records by time, using the last eight characters of each chat ID. Opening a saved chat opens a new tab without scheduling a send. Return to the original tab to cancel an active timer. Review delivery before clearing an attempt record.
- **Diagnostics** provides no-send checks. Start with **Test timer** and watch the countdown. Then try **Test restart recovery** and open **Saved** to see the practice entry. Clear it from **This chat**.
- **Persistent Mode** on This chat saves a schedule locally. A browser restart still requires confirmation. The toggle does not turn on continuous messaging.

## Upgrade

Cancel any outstanding timers first. To keep existing records, close the chat tabs after canceling, extract the new files over the original unpacked extension folder, and click Reload in chrome://extensions. The manifest and popup.css must sit in the same folder. If you remove the old extension and load a different folder instead, saved records may be lost.

## When to send

Start with **Diagnostics → Simulate unlock** in an ordinary, idle chat with an empty enabled message box. Leave the popup open for about 20 seconds. This simulates ten seconds locked and five seconds ready. It cannot type or send. This test does not create a real usage limit.

- **At a scheduled time** preserves the original single attempt.
- **After reset** uses the time you enter or calculate. Starting then, it waits up to 30 minutes for the same message box to be enabled for 30 seconds. Use this if the website offers an alternative model or you need to respect a known reset time.
- **When the box unlocks** requires a visible, empty, explicitly disabled or read-only editor at setup. Use only after seeing an actual limit and only if a fallback model is acceptable. Waits up to eight hours without a typed reset time. It cannot tell why the box unlocked. A model switch or temporary lock could trigger a send. This mode has no restart backup.

The two waiting modes check the local editor every five seconds during the wait. A relock or long gap resets the 30-second readiness check. A missing or replaced editor, ambiguous inputs, drafts, a dialog or an active reply stop the attempt. Do not interact with the tab while waiting. Reopen the extension for status or cancel. Sending requires explicit consent and uses one click at most. No repeated prompts to probe availability.

The preview does not scan banners or conversation text for quota notices, check the account balance, or establish whether the intended model has reset. Some layouts keep the input active at the limit. In that case use the time-based modes.

## Restart recovery for This chat only

This is a local backup of a schedule. It does not run while the browser is closed. Open the extension in the same chat and browser profile to review it after a refresh or restart.

1. For a no-send test, open **Diagnostics** and choose **Test restart recovery**. This saves a practice record for about ten minutes from now. Refresh the page or restart the browser, reopen that chat, then open the extension again. Look for **Practice record** with the original time. Click **Clear saved record**. Practice records cannot submit a message.
2. For a live schedule, select **Persistent Mode** before approving the send. After restarting, verify the account and conversation. If the time is still future, check the consent box and schedule again. A restored time alone never sends anything.
3. If the time passed or the extension recorded an attempt, inspect the chat before clearing the record. There is no automatic replay. An attempt is recorded before editing the message box, so even a crash before a click may leave this status.
4. The storage permission allows local records containing the chat path, timestamp and status flags. The path identifies a private conversation. No chat history, pasted notice or credentials are saved. Avoid shared browser profiles. Records expire 24 hours after their due time and are cleaned up on a subsequent popup opening. Uninstalling removes the backup. No backups are imported from older versions.

## Reset time helper

Paste just the English reset phrase into the popup. Try `resets at 9:15 PM`, `resets tomorrow at 12:01 AM` or `try again in 45 minutes`. The preview reads this field locally. It does not scan ChatGPT for notices, read the clipboard automatically or detect account eligibility. The timer starts only after you check the box and click Schedule one send.

Clock times use the PC's timezone and default to today. Relative times count from entry. The preview rounds up to the next whole minute when necessary and adds two minutes. Verify the proposed local date and time against the original notice. Use manual entry for unsupported formats. Manual times get no buffer. Time changes clear consent.

Where Web Locks are available, this version prevents two simultaneous live timers for the same conversation in the same browser storage partition. This cannot prevent duplicate sends across profiles, versions or devices. Cancel any old timers and disable previous versions before upgrading.

## Setup

1. Extract the ZIP. In chrome://extensions or edge://extensions, enable Developer mode, choose Load unpacked and select the extracted folder containing manifest.json.
2. Open an existing chat at https://chatgpt.com/c/… with a finished answer and empty draft. Click the extension and open Diagnostics and choose the 15-second test. Leave the popup open for 20 seconds. Timer success and composer readiness are reported separately. The timer test never sends a message.
3. To check the Send control, type Continue without submitting it. Choose **Check Send button**. This checks for a single enabled button without clicking. Clear the test draft before scheduling.
4. For a real attempt, select a local date and time a few minutes after the reset shown by ChatGPT. Check the consent box and choose Schedule one send. Close the popup. Keep this chat open on the same account and keep the PC awake. Do not reload, type in or click the page. To cancel use the extension icon and Cancel timer.
5. Reopen the popup for status. Check the conversation for a response. A click is not proof of delivery. An unsent draft may remain. No automatic retries.

Each timer belongs to one loaded tab. Schedule only once per conversation. Closing or refreshing destroys the timer. Browser memory management and background timer delays can prevent it from running. A delay over two minutes cancels the attempt. The preview cannot verify quota, identity, model, other-device activity, attachments in every layout or whether a reset actually occurred. Site changes can break it. It may use quota or send to a fallback model. Remove the extension when finished.

The extension requests activeTab, alarms, scripting and storage, with optional site access for background sending. It makes no external network calls of its own. It checks the current URL and local composer controls. Only the site's own Send button submits the fixed text.

## Development and tests

The Web extension workflow runs the Node suite and packages an unpacked build on changes to this directory. The workflow uses simulated browser APIs. Do not infer live quota recovery from a passing workflow.

Run `npm ci --ignore-scripts` and `npm test` from the web source directory. The suites use simulated pages, local clocks and mock Chrome APIs. For the daylight saving test, set TZ to America/New_York. No provider credentials or live prompts are required. The packaged ZIP excludes the test fixtures and npm dependencies.

### Release checks

- Schedule a no-send background test, pause before it is due, and reopen Chrome after the scheduled time. Verify **skipped while paused**.
- Resume and schedule another no-send test. Verify **test passed**.
- For an explicitly authorized live trial, use a disposable plain text chat. Verify one attempt, check the chat itself, then review the queue record.
- Treat live quota recovery as unverified until an actual account interruption and reset have been observed.
