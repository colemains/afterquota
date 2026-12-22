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
AFTERQUOTA_TEST_CODEX=1 python -m unittest test_session.RealServer test_recovery.RealCLI -v
```

This opt-in test uses a temporary home, a temporary project and a local streaming model stub. The real app server creates and reopens a thread. Only the quota read is simulated in the RPC client. The test verifies that history reaches the second request, the earlier reset produces no request, and the same saved instruction is rejected after the thread advances. It uses no personal thread or credentials.

The second test runs the installed Codex app server against a synthetic account and model on loopback. It delivers a real HTTP 429 locally, checks that the CLI records a usage-limit failure and advances the scheduler clock before resuming. It verifies the saved history and one follow-up. Neither test validates a live provider reset.

## Claude Code and Gemini CLI checks

With Claude Code and Gemini CLI installed on PATH, run `AFTERQUOTA_TEST_CLIS=1 python -m unittest test_native.InstalledTools -v` on Linux. The test creates a disposable home and an empty project, configures a local test endpoint with dummy API keys and grants Gemini trust only for that temporary project in the temporary profile. It creates and reopens a session with each real CLI. The Claude hook test supplies simulated events. Third-party CLI software may make unrelated background network requests. No live quota is required.

## Desktop and Chromium checks

Run `python -m unittest test_desktop -v` for isolated unit tests. Set AFTERQUOTA_TEST_LOGIN=1 after installing the package into a virtual environment to start and stop a real worker against a temporary database. The startup write test redirects the destination to a temporary folder. It does not change your login configuration.

In a graphical session set AFTERQUOTA_TEST_UI=1 to exercise Tk. For the unpacked extension install Playwright and its Chromium build, then set AFTERQUOTA_TEST_CHROMIUM=1. The test uses a fresh browser profile and intercepts HTTPS navigation with offline fixtures. It checks reminder storage, cancellation and alarm delivery without signing in. See the [desktop workflow](.github/workflows/desktop.yml).

## Rebuild the portable app

Start in a clean checkout with an empty packages directory and a new Python 3.12 virtual environment. Run on each target OS in a graphical session.

```sh
python -m pip install -r packaging-requirements.txt
python build_desktop.py
python verify_desktop.py
```

The verifier extracts the archive into a temporary folder, opens the dashboard, runs a demo worker and checks each bundled API client against a local HTTP server. A second worker process must finish the saved conversation after a simulated 429. On headless Linux, use `xvfb-run -a python verify_desktop.py`. The workflow uploads only archives that pass on their target OS.

## Web extension

Use Node.js 24 or later from the repository root.

```sh
npm --prefix web ci --ignore-scripts
npm --prefix web test
npm --prefix web run build
```

Set the environment variable `TZ` to `America/New_York` to include the daylight saving transition test. The suite simulates browser pages and extension APIs. Load `web/dist` in a disposable Chrome profile for a manual check. Follow the [Web release checks](web/README.md#release-checks) and report no-send simulations separately from observed provider behavior. Never commit browser data, account details or transcripts.
