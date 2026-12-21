# AfterQuota desktop

Manage your own queue in a local desktop window. The app opens no listening port. Opening the window does not start a worker or change startup settings.

## Portable builds

Open the [RC5 release](https://github.com/colemains/afterquota/releases/tag/v1.0.0-rc.5) and download the archive for your platform under **Assets**. The source archives do not include the app. Compare your download with `SHA256SUMS.txt` from the same release.

- Windows PowerShell — run `Get-FileHash .\AfterQuota-1.0.0rc5-Windows-AMD64.zip`.
- macOS — run `shasum -a 256 AfterQuota-1.0.0rc5-Darwin-arm64.zip`.
- Linux — run `sha256sum AfterQuota-1.0.0rc5-Linux-x86_64.tar.gz`.

| Platform | Launch |
| --- | --- |
| Windows x64 | Extract the full ZIP and open AfterQuota.exe inside the AfterQuota folder. |
| macOS on Apple silicon | Extract the Darwin ZIP and move AfterQuota.app to Applications. |
| Linux x86-64 | Extract the tar.gz and run `./AfterQuota/AfterQuota` in a graphical session. |

These test builds have no publisher signature or Apple notarization. If your OS blocks the app, use the source installation below. Keep the extracted files together and disable login startup before moving or replacing them.

The portable app includes Python and the three API clients. Provider credentials must be available to the worker. Apps launched from a desktop icon may lack variables you set in a terminal. Use the source installation for the shell commands in this guide. Session tools and the browser companion are separate downloads.

## Watch a Codex project

With RC7 installed from source, open **Providers & startup**. Check Codex quota or verify Claude Code and Antigravity sign-in without sending prompts. On Windows the app also looks for `agy.exe` in `%LOCALAPPDATA%\agy\bin`.

1. Review pending jobs and start the worker. It processes all due jobs in this queue.
2. Choose **Watch Codex**, select one trusted project folder and approve one text follow-up. Wait for the watching message before working in that exact folder.
3. Keep the dashboard open and the PC awake. Detection runs roughly once a minute for up to eight hours. One new confirmed usage-limit failure can queue a follow-up for the reported reset. Ambiguous activity stops detection.
4. Once queued, keep the worker running through the reset. **Stop watching** ends detection only. Cancel a waiting job separately in the queue.

For an interruption that already happened, use **Recover Codex**.

## Recover a local Codex thread on PC

Use the [latest successful development build](https://github.com/colemains/afterquota/actions/workflows/portable.yml) or install from main. RC5 predates **Recover Codex**. To download a test build, sign in to GitHub, open a successful main run and select the Windows ZIP under **Artifacts**. Check the hash in the run summary.

1. On the same PC and OS profile as the original project, make sure a recent native Codex CLI is installed and signed in. Source builds can find the per-user WinGet package even when PowerShell cannot resolve `codex`. Use `afterquota doctor` and `afterquota codex-check` to check access. A signed-in account also needs permission to read quota.
2. When Codex stops at a usage limit, review any work already performed. Open **Recover Codex**, enter the saved thread ID, and select the original trusted project folder. No API key is needed. Do not paste tokens or chat text.
3. AfterQuota checks that the last turn failed at a usage limit and the account has a future reset. Review the local time and confirm one text follow-up. The fixed message asks Codex to continue without repeating completed work or using tools. Use a trusted profile without side-effecting hooks.
4. If prompted, start the worker. This processes **all due jobs** in that queue. Keep the PC awake and online. Closing the dashboard leaves the worker running. If you reboot, restart the worker or use optional login startup.
5. After the latest exhausted window plus five seconds, the worker checks usage permission, account, folder and thread again. A changed turn or uncertain response stops for review. Check **View result** and the original thread before retrying.

This is an opt-in follow-up for a local Codex thread. It does not monitor ChatGPT web or mobile sessions. Real account recovery still needs field validation.

## Install from source

Clone the repository, enter the folder and use a dedicated virtual environment with Python 3.10 or newer. Keep that environment in place if you enable startup. Tk must be available to the Python interpreter. On Debian or Ubuntu, the system package is python3-tk. Run `python -m tkinter` to check for a working graphical window.

### Windows PowerShell

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install ".[all]"
.venv\Scripts\afterquota.exe doctor
.venv\Scripts\afterquota.exe desktop
```

### macOS and Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install ".[all]"
.venv/bin/afterquota doctor
.venv/bin/afterquota desktop
```

For local CLI sessions or the no-cost demo alone, replace `".[all]"` with `.`. The setup check reports whether SDKs, environment variables and CLI executables are present. It does not transmit keys or verify authentication. Use the same account, virtual environment and database for every step.

## Your first minute

1. Use an empty queue. **Try demo** adds a local job with a five-second simulated reset. No credentials are needed.
2. Select **Start worker**. The worker processes **every due job** in the selected database. Real jobs may incur charges. A worker started in this window keeps running when you close it.
3. Select the finished row, then **View result**. The demo displays “Resumed the saved step.”
4. Open **Providers & startup** to check local tools. For real API requests, supply the provider key in the worker's environment and restart the worker. **New API request** queues a single text prompt. Specify a compatible model ID and optionally a future local time. Use the CLI for explicit UTC offsets around daylight saving transitions.
5. **Cancel job** applies only while waiting. **Stop worker** requests a graceful exit. It does not cancel an in-flight request. Inspect the original conversation if a job stays running after a crash.

For a saved conversation use the [session guide](SESSIONS.md) or [Codex instructions](README.md#continue-a-local-codex-thread). The dashboard shows these jobs alongside API requests. It never watches open chats.

## Optional login startup

Enable this only when you want the worker processing the selected database automatically after sign-in. It runs as the current OS user. No administrator rights are required. Enabling login startup affects future sign-ins. Start the current worker separately.

| Desktop | Entry |
| --- | --- |
| Windows | AfterQuota.lnk in the user's Startup folder |
| macOS | ~/Library/LaunchAgents/io.github.colemains.afterquota.plist |
| Linux with XDG autostart | afterquota.desktop under the user configuration autostart folder |

Use **Providers & startup** or run `afterquota startup enable`, `afterquota startup status` and `afterquota startup disable`. Disable before moving your environment. A conflicting entry is left untouched. Only one login entry per OS user is supported. Disabling it does not stop the current worker. Use `afterquota stop` for that.

Login environments can lack shell variables and CLI paths. No API keys are written into startup files. Confirm the login environment has the intended credentials before enabling unattended work. Do not use a shared database. This worker does not wake a sleeping device, run before sign-in or supervise its own crashes. If you use an external scheduler, avoid starting a second persistent worker.

## Troubleshooting

- **No desktop window** — Run from a graphical session and verify Tk. A headless host can use `afterquota list` and `afterquota worker`.
- **Worker unavailable** — Install the project into a virtual environment with pip. The background launcher uses isolated Python mode and cannot use packages supplied only through PYTHONPATH or the user site.
- **Wrong jobs** — Use the global option before the command, for example `afterquota --db /private/path/queue.db desktop`. The default database is ~/.afterquota/queue.db. A separate worker lock database sits beside it.
- **Review required** — Inspect account, credentials and prior activity before submitting another turn. The app does not replay an uncertain result.
