# Contributing

Start small. An anonymized example of an unsupported quota response with a link to the provider documentation is useful. Strip authentication headers, organization IDs, conversation IDs and prompt content.

## Local checks

In an activated Python virtual environment, from the repository root, run

```sh
python -m pip install ".[all]"
python -m unittest discover -v
python demo.py
python demo_api.py
node --test extension/worker.test.cjs
```

Use Node.js 20+ for the last command. SDK tests substitute dummy keys and point the official libraries at a local server. No account is required.

For a new adapter include tests for a retryable refusal, an ambiguous outcome, a billing error, a restart and an eventual success. Keep credentials out of checkpoints. Do not parse natural-language model output as a reset instruction.

## Before stable 1.0

- Verify real text requests and documented temporary refusals on each provider with an authorized test account. Do not deliberately exhaust an account.
- Reload an unpacked extension in a disposable profile. Verify a scheduled return, cancellation and browser restart on all supported domains.
- Confirm Codex thread resumption in a real host, including failure after a partially completed turn.
- Test installing the built wheel and resuming an overdue job after a full machine restart on each supported OS.

Include the tested versions and any limitations in your pull request.

## Native Codex test

With a compatible Codex binary on PATH, run the following from the repository root on Linux.

```sh
AFTERQUOTA_TEST_CODEX=1 python -m unittest test_session.RealServer -v
```

This opt-in test uses a temporary home, a temporary project and a local streaming model stub. The real app server creates and reopens a thread. Only the quota read is simulated in the RPC client. The test verifies that history reaches the second request, the earlier reset produces no request, and the same saved instruction is rejected after the thread advances. It uses no personal thread or credentials.

## Claude Code and Gemini CLI checks

With Claude Code and Gemini CLI installed on PATH, run `AFTERQUOTA_TEST_CLIS=1 python -m unittest test_native.InstalledTools -v` on Linux. The test creates a disposable home and an empty project, configures a local test endpoint with dummy API keys and grants Gemini trust only for that temporary project in the temporary profile. It creates and reopens a session with each real CLI. The Claude hook test supplies simulated events. Third-party CLI software may make unrelated background network requests. No live quota is required.

## Desktop and Chromium checks

Run `python -m unittest test_desktop -v` for isolated unit tests. Set AFTERQUOTA_TEST_LOGIN=1 after installing the package into a virtual environment to start and stop a real worker against a temporary database. The startup write test redirects the destination to a temporary folder. It does not change your login configuration.

In a graphical session set AFTERQUOTA_TEST_UI=1 to exercise Tk. For the unpacked extension install Playwright and its Chromium build, then set AFTERQUOTA_TEST_CHROMIUM=1. The test uses a fresh browser profile and intercepts HTTPS navigation with offline fixtures. It checks reminder storage, cancellation and alarm delivery without signing in. See the [desktop workflow](.github/workflows/desktop.yml).
