# AfterQuota

**Queue a chat turn once. Resume it when the provider says to try again.**

[Desktop setup](DESKTOP.md) · [Quick start](#quick-start) · [Provider support](#provider-support) · [Local sessions](SESSIONS.md) · [Codex](#continue-a-local-codex-thread) · [Worker guide](#run-the-worker) · [Web RC2](web/) · [Reminder only](extension/) · [Contributing](CONTRIBUTING.md)

**Web 1.0 RC2 · Desktop RC5 · Python 1.0.0rc7** · Python 3.10+ · SQLite 3.35+ · MIT

A long wait should survive a reboot. AfterQuota records an unfinished text request in SQLite, waits for an explicit reset signal and tries the same request again. If the service may already have processed it, the worker stops for review.

## Browser extension

[AfterQuota Web RC2](web/) can schedule one **Continue** attempt in a supported ChatGPT conversation or reopen a ChatGPT, Claude or Gemini tab. The optional background queue survives browser restarts. Pause waiting jobs, cancel an individual schedule or review an uncertain send before trying again.

[Download the web extension from Releases](https://github.com/colemains/afterquota/releases). Extract the AfterQuota-Web ZIP and load the folder containing manifest.json. Try **ChatGPT · check editor only** to verify background readiness without sending a message. The optional lock wait rechecks the same hidden editor for up to 30 minutes.

From a checkout with Node.js 24+, run `npm --prefix web run build`. Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked** and select `web/dist`. Start with **Queue → Test recovery · no send**. See the [browser guide](web/README.md) for permissions, limits and testing.

A timer or enabled message box cannot confirm a quota reset. A fallback model may respond. Use a private browser profile and [review the security notes](SECURITY.md) before enabling a background send.

## Desktop

[Download a portable build](https://github.com/colemains/afterquota/releases/tag/v1.0.0-rc.5) for Windows, Apple silicon or Linux, or install in a virtual environment and run `afterquota desktop`. Check available integrations, queue a prompt, see the next attempt in local time, cancel a waiting job or read a result. Login startup is optional. [Windows, macOS and Linux instructions](DESKTOP.md).

**Testing RC7 on PC?** [Install from source](DESKTOP.md#install-from-source) for the new [Watch Codex](DESKTOP.md#watch-a-codex-project) button and sign-in checks. Try a two-turn context test with [Claude Code](SESSIONS.md#check-claude-code-continuity) or [Google Antigravity](SESSIONS.md#check-google-antigravity-continuity). The RC5 downloads predate these features.

## Quick start

Try a three-second simulated reset with no credentials or external dependencies.

```sh
git clone https://github.com/colemains/afterquota.git
cd afterquota
python demo.py
```

```text
0.0s  Checking quota for draft
waiting
3.0s  Checking quota for draft
Resumed chat-42 at step 3
```

Run `python demo_api.py` for three simulated services over loopback. Each rejects the initial request and accepts the saved turn on retry.

## Provider support

| Surface | What resumes | Signal |
| --- | --- | --- |
| OpenAI Chat Completions | Text and submitted history | rate_limit_exceeded + Retry-After |
| Anthropic Claude Messages | Text and submitted history | rate_limit_error + Retry-After |
| Google Gemini generateContent | Text and submitted history | RESOURCE_EXHAUSTED + RetryInfo or Retry-After |
| Codex app-server | Follow-up on a stored local thread | Latest exhausted window, then fresh usage permission |
| [Claude Code](SESSIONS.md) | One restricted text follow-up | Explicit time or optional StopFailure + status line |
| [Gemini CLI](SESSIONS.md) | One plan-mode follow-up | Explicit time, eligible accounts only |
| [Antigravity CLI](SESSIONS.md) | Experimental conversation follow-up | Explicit time, ID checked after dispatch |
| Other JSON APIs | Your callback | Opt-in HTTP 429 + Retry-After or explicit Unix timestamp |
| ChatGPT web | One opt-in text follow-up or tab return | Scheduled time or editor readiness in [Web RC2](web/) |
| Claude.ai and Gemini web | Tab return only | Scheduled time in [Web RC2](web/) |
| [Reminder-only companion](extension/) | One saved ChatGPT, Claude or Gemini URL | Scheduled time |

The first three integrations use official SDKs. API keys and billing are separate from signing in to a chat website. A host must record unfinished work before AfterQuota can resume it. No automatic recovery of interrupted streams, partially completed tool calls or hidden conversation state.

**Using an existing coding session?** See [local session setup](SESSIONS.md) for CLI examples, automatic Claude Code scheduling and limitations. Codex has a [separate account-aware workflow](#continue-a-local-codex-thread).

## Run the worker

Install in an activated virtual environment. Replace `all` with `openai`, `claude` or `gemini` for one provider.

```sh
python -m pip install ".[all]"
afterquota demo first-run
afterquota worker
```

Leave the worker running. In another terminal with the same environment, run `afterquota result first-run`. Use Ctrl+C to stop an idle worker. Restart it to process overdue jobs. The demo ID must be unique each time.

### Send a real text request

Set the matching key in the **worker's** environment. Use OPENAI_API_KEY, ANTHROPIC_API_KEY or GEMINI_API_KEY. Set MODEL in the submitting shell to a compatible model ID available to that account. Normal API costs apply. The commands below use a POSIX shell.

```sh
echo 'Draft three names for a hiking club.' | afterquota submit names claude "$MODEL"
afterquota list
afterquota result names
```

To continue an existing text conversation, supply the history in order, ending with the pending user turn. Only include content you intend to send to that provider.

```sh
afterquota submit draft gemini "$MODEL" --history <<'JSON'
[
  {"role":"user","content":"Outline a hiking guide."},
  {"role":"assistant","content":"1. Route planning. 2. Equipment."},
  {"role":"user","content":"Expand section 2 only."}
]
JSON
```

- Add `--at 2030-01-01T09:00:00-05:00` to submit for a known reset time. Use your actual date and UTC offset. The worker checks for due work once a second.
- Use `--cap 3` to bound total attempts. Default is four, including the initial call.
- Run `afterquota cancel draft` while waiting. Cancellation cannot retract an in-flight request.
- For a scheduler, run `afterquota worker --once` on a recurring timer. It handles up to one due job per invocation. Use the absolute executable path and the same user account. No startup service is installed automatically.
- Use `afterquota --db PATH COMMAND` to isolate accounts. A queued request uses the credentials available when the worker runs.

## Continue a local Codex thread

**Experimental · local Codex only.** Use a trusted project with a saved Codex thread. Install the CLI with `python -m pip install .` and have a recent signed-in Codex CLI. The app server must expose accountId and ordinaryUsageAllowed in account/rateLimits/read. No API key is needed for this path.

### Watch for the next interruption

Install from main, open a terminal in the **specific trusted project** you use with Codex and run this command before starting work. Keep the terminal open and the machine awake. Run Codex in a second terminal.

```sh
afterquota codex-watch --allow-followup
```

This opts into one automatic text follow-up, which uses account quota. The monitor checks the project's local Codex threads once per minute for eight hours. Set `--hours 1` through `--hours 24` to change the detection period. A queued job can wait longer than that for a weekly reset. No separate worker is required while the monitor runs.

- Only a new final turn marked `usageLimitExceeded` with a completion timestamp after arming is eligible. A changed account, multiple candidate threads or more than 50 recent threads requires review. Keep the original client from auto-resuming independently.
- The watcher requests metadata for the exact folder. It checks the latest turn without requesting message items. The queue saves a fixed continuation instruction and session references. It does not scan web chats.
- The worker checks the latest exhausted reset, waits five extra seconds and rechecks permission, folder and the failed turn before sending. It asks for text only and uses a read-only sandbox. Use a profile without side-effecting hooks. This cannot guarantee exactly-once delivery across independent clients.
- Ctrl+C stops detection and tries to cancel a still-waiting job. Abruptly closing the terminal can leave a job queued. Use `afterquota list`, `afterquota cancel JOB_ID` or `afterquota result JOB_ID`. A general worker can process queued jobs, including after a restart.

On Windows, AfterQuota also checks the user WinGet links directory, the native x64 or ARM64 Codex WinGet package and the user-local bin directory. The dashboard and worker use the same lookup. This does not change your system PATH. Run `afterquota doctor` to check discovery.

### Check quota without sending a prompt

Install from the main branch for this command. The RC5 downloads predate it.

```sh
afterquota codex-check
afterquota codex-check --watch
```

The first command makes one read. With `--watch`, if a window is exhausted, the process stays open until the latest reported reset and checks once more. Keep it running. Ctrl+C stops the check. It does not create a queue, open a thread or submit a turn. Only a status and, when waiting, a Unix reset time are printed.

| Status | Meaning |
| --- | --- |
| `available` | The first read allowed ordinary usage. No reset was observed. |
| `waiting` | At least one window is full. The reset time is an estimate. |
| `recovered` | The same account went from exhausted to permitted after the reported reset. This checks quota only. |
| `access_denied` | Check the signed-in Codex account and its permission to read usage. Waiting for a reset cannot fix authentication. |
| `temporarily_unavailable` | The quota read timed out or the service reported a temporary failure. |
| `local_server_unavailable` | Check the Codex installation and whether its local profile is writable. |
| `account_changed` or `unconfirmed` | Verify the account and usage permissions before continuing. |

Exit codes are 0 for available or recovered, 2 for still waiting and 1 for a failed check.

### Queue a follow-up

From the original project directory, substitute the actual thread ID for THREAD_ID. Confirm what the previous turn finished before queueing one specific read-only follow-up.

```sh
echo 'Summarize the remaining findings. Do not repeat completed steps.' | afterquota codex findings THREAD_ID
afterquota worker
```

Inspect with `afterquota list`, cancel while waiting with `afterquota cancel findings`, and read a completed reply with `afterquota result findings`. Stop older workers before upgrading. Use one private database per account and one writer per conversation.

1. Submission records the thread, current directory, account fingerprint, latest turn ID and your instruction. The latest turn must be completed or explicitly failed with usageLimitExceeded.
2. The worker reads fresh quota windows. If usage is exhausted it waits for the latest applicable reset. It sends no prompt during this wait. If already available, it can proceed immediately. Use `--at` to delay the first attempt.
   A timeout or recognized 502, 503 or 504 during the initial quota read schedules a new check after 60 seconds. Each check counts toward the four-attempt limit. An authorization failure goes to review immediately.
3. The worker requires affirmative usage permission, checks the latest turn before and after reopening the thread, and requests a read-only sandbox with shell network access disabled. It grants no interactive approvals.
4. If another turn appeared, account identity changed, approval is required or a result is ambiguous, inspect the session before starting another job. The worker never automatically repeats a started turn after an uncertain outcome.

The local Codex configuration can still enable external tools or hooks. Use a trusted profile without side-effecting integrations. The thread check is not an atomic lock against other clients. The queue allows one pending job per Codex thread in the same database. A crash can leave a running claim. Reconcile with the original thread before using a fresh database. No paid resets are redeemed. The worker checks the selected thread. Project monitoring requires a separate opt-in.

## Embed in Python

```python
from afterquota import Queue
from chat_sdk import chat_step

queue = Queue("private.db")
queue.submit("turn-42", {
    "provider": "openai",
    "model": "YOUR_MODEL_ID",
    "messages": [{"role": "user", "content": "Summarize this draft ..."}],
})
queue.tick(chat_step)  # Call from your scheduler. Submit the job only once.
```

For another provider, pass a function taking (job_id, checkpoint) and returning text. Raise `Blocked(*timestamps)` only for a confirmed safe retry using absolute Unix seconds. See [providers.py](providers.py) for HTTP handling and [codex_adapter.py](codex_adapter.py) for an experimental [Codex app-server](https://learn.chatgpt.com/docs/app-server) integration. Supply an initialized call function returning JSON-RPC results and a listener that waits for the matching completed turn. Keep the account, workspace and approval settings consistent.

## Recovery and privacy

| State | What to do |
| --- | --- |
| waiting | The job is ready or scheduled. No model calls during a wait. |
| running | A worker claimed the job. After a crash, inspect provider history before resubmitting. |
| review | Check credentials, billing, missing delays or partial work. Reconcile before using a new ID. |
| done | Read the answer with the result command. |
| cancelled | The worker skips the job. |

Job IDs prevent duplicate submissions within one database. Remote execution cannot be guaranteed exactly once. An unknown outcome stays stopped. An interrupted worker may leave a running row indefinitely. The CLI continues serving other jobs after ordinary provider errors. Embedded Queue.tick propagates those exceptions to its host.

The default database at `~/.afterquota/queue.db` holds plaintext prompts and results until removed. Use a private directory and an encrypted disk where appropriate. Never commit a database, API keys or private histories. Only use trusted local databases. See [SECURITY.md](SECURITY.md).

## Verification

The release candidate was exercised with Python 3.12, OpenAI 3.74.1, Anthropic 2.23.0 and google-genai 3.12.0 against simulated HTTP responses. Claude Code 2.1.353 and Gemini CLI 0.74.1 resumed local sessions against a loopback server. Windows trials confirmed scheduled continuation with Codex, Claude Code and Antigravity 1.6.1. The Codex and Antigravity trials used standalone test scripts. Automated Antigravity tests use simulated events. The desktop workflow exercises the reminder-only extension in Chromium against offline fixtures. The [web workflow](.github/workflows/web.yml) runs simulated extension tests and packages the build. A Windows tester confirmed scheduled ChatGPT delivery after a browser restart in Web Preview 0.9. A separate test used the real Codex 0.172.0-alpha.2 app server across process restarts with a loopback model and simulated account limits. Live subscription resets and paid API trials remain unverified. See [the test guide](CONTRIBUTING.md) for reproduction steps.

## Related projects

[Auto-Continue](https://github.com/Dhruv2mars/auto-continue) focuses on coding-agent sessions. [Claude Auto Resume](https://github.com/AvyanshKatiyar/claude-auto-resume) focuses on Claude Code. AfterQuota focuses on embedding a durable queue in Python apps that use multiple providers. These are independent projects.

[MIT license](LICENSE)
