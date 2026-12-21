# Schedule a local session

AfterQuota sends a single follow-up to an existing conversation. It uses the local CLI, account and project available to the worker. Keep the same profile signed in. Close competing clients before scheduling. Verify completed work first, especially if the session has already used tools.

## Setup

Install the provider CLI separately. Install AfterQuota from this repository in an activated Python environment with `python -m pip install .`. Use a trusted working directory, a private queue and a PATH containing the intended executables. Restart any older workers. Run `afterquota worker` under the same OS user. Work is picked up on restart if the computer was asleep.

## One scheduled follow-up

Use a full lowercase UUID from your session. Run **one** example in the original project directory. Replace SESSION_UUID and the sample time with your own future reset time including its offset. These examples use a POSIX shell.

```sh
echo "Finish the remaining explanation." | afterquota resume draft claude-code SESSION_UUID --at 2030-02-01T09:05:00-05:00
echo "Finish the remaining explanation." | afterquota resume draft gemini-cli SESSION_UUID --at 2030-02-01T09:05:00-05:00
echo "Finish the remaining explanation." | afterquota resume draft antigravity SESSION_UUID --at 2030-02-01T09:05:00-05:00
```

Inspect with `afterquota list`, cancel while queued with `afterquota cancel draft` or retrieve the response with `afterquota result draft`. Choose a new job ID for each new request. Scheduled times do not prove quota availability. On an error the job stops for review. Each CLI can have its own internal retry behavior.

| Command | Behavior and limitations |
| --- | --- |
| claude-code | Checks the saved project transcript before dispatch. Requests restricted mode, no built-in tools and no MCP tools. |
| gemini-cli | Checks the saved project transcript and requests plan mode. Requires an already trusted folder. [Google limits eligibility](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/) to supported enterprise and API-key paths. |
| antigravity | Experimental. Uses [agy headless mode](https://antigravity.google/docs/cli/headless/), default permission mode, terminal sandbox and an explicit conversation UUID. The returned ID is checked after dispatch. No preflight check for intervening turns. Use a dedicated profile with strict tool permissions. A Windows trial with CLI 1.6.1 confirmed scheduled continuation. |

Claude Code and Gemini CLI require compatible local JSONL session layouts. Their saved transcript hashes are checked again when the job is due. Changes, even benign edits to the transcript, can stop a job. This is a local check and cannot lock another client or detect every account switch. Windows command wrappers are unsupported. Use native executables or WSL. Never schedule a follow-up with untrusted project settings, permissive tool rules or side-effecting hooks.

## Check Google Antigravity continuity

Sign in with `agy login`. Run `afterquota google-check` for a sign-in check without sending a prompt. If the CLI status format is unfamiliar, check `agy login --status` locally. Keep account details private.

Run `afterquota google-test --allow-two-turns` to spend up to two prompts on a new conversation. After a READY reply, a temporary queue waits ten seconds and asks for a random code from the first turn. A pass requires the original conversation ID and the exact code in one follow-up attempt. The CLI may retain the test conversation. This exercises scheduling and context retention. It does not test a quota reset.

## Check Claude Code continuity

From a source installation, first run `afterquota doctor`. Detection confirms only that a binary exists. Run `afterquota claude-check` to check login without sending a prompt. If signed out, run `claude auth login` and repeat the check. The two-turn test also checks login first. A successful login check does not establish available quota. On Windows the resolver also looks in the user-local bin directory and WinGet links. Use a trusted Claude profile. Check billing and account settings first.

```sh
afterquota claude-test --allow-two-turns
```

This sends **two live prompts** using the configured Claude Code account. It may consume subscription usage or incur charges. It creates a temporary project, asks Claude to remember a random value, then schedules a single follow-up after ten seconds. A pass requires the matching session and value. It requests restricted mode without built-in tools or MCP. It does not share your AfterQuota queue or change hooks. Claude Code may keep its own session history. This tests continuity only. To test a subscription reset, use the hooks below when a limit occurs naturally.

## Optional automatic Claude Code follow-up

Claude Code can report both a [StopFailure event](https://code.claude.com/docs/en/hooks) and [status line rate limits](https://code.claude.com/docs/en/statusline). Enable this only where you want an unattended text continuation. It sends one fixed instruction asking the model to finish the incomplete response without taking external actions. It may consume quota or incur charges.

Example project settings for a trusted project. Merge these entries into your Claude Code settings. Use an absolute AfterQuota executable path if your environment is not on PATH. The status line entry replaces an existing status line, so compose it with your own script if needed. Do not enable it globally unless you want it for every project.

```json
{
  "statusLine": {"type": "command", "command": "afterquota claude-status"},
  "hooks": {
    "StopFailure": [{
      "matcher": "rate_limit",
      "hooks": [{"type": "command", "command": "afterquota claude-failure"}]
    }]
  }
}
```

1. A failure and a subscription window at 100% must arrive for the same session within two minutes, in either order. Missing signals, stale timestamps and exhausted spend limits cannot schedule a follow-up.
2. The worker waits until five seconds after the latest reported exhausted five-hour or seven-day reset. This is a time estimate. Provider capacity is not queried again.
3. The job ID is `claude-SESSION_UUID`. Only one automatic job can be created per session in the database, even if cancelled. Later continuations require explicit scheduling.
4. Use `afterquota list` to confirm a waiting job exists. If the CLI never reported a matching snapshot or the transcript changed, inspect the thread before scheduling manually.

The hook does not read error prose for instructions. The queue stores the local project path, session ID, transcript digest, executable path and continuation instruction. Keep the worker running and use the same database for both hooks. The native hook integration has been exercised with synthetic events and a real local Claude Code process. Live subscription failure timing remains unverified.
