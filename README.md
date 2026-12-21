# AfterQuota

**Pick up the next unfinished chat step when your allowance resets.**

A Python worker saves a pending step in SQLite. If both a five-hour window and a weekly window are exhausted, it waits for the later reset and checks again before sending anything. You can restart the worker during the wait.

## Try it in three seconds

Use Python 3.10+ with SQLite 3.35+. No dependencies or account needed.

```sh
python demo.py
python demo_api.py
python -m unittest -v
```

The demo compresses two quota windows into one and three seconds. Watch the worker skip the first reset and resume chat-42 at step 3.

The second demo runs a local HTTP server. Three simulated APIs reject the first request and accept the saved step after a one-second pause. No traffic leaves your machine.

## Provider support

| Integration | When AfterQuota wakes up |
| --- | --- |
| [OpenAI API](https://developers.openai.com/api/docs/guides/error-codes) · openai | rate_limit_exceeded with Retry-After |
| [Anthropic Claude](https://platform.claude.com/docs/en/api/rate-limits) · claude | rate_limit_error with Retry-After |
| [Google Gemini](https://ai.google.dev/gemini-api/docs/rate-limits) · gemini | RESOURCE_EXHAUSTED with google.rpc.RetryInfo or Retry-After |
| Codex app-server | Latest reset among exhausted windows in the selected bucket |
| Other JSON APIs · http | Explicit opt-in for temporary 429 responses with Retry-After |
| Custom integrations | Raise Blocked with one or more reset timestamps |

Use a provider key from the table in the following callback. Your app builds an authenticated urllib.request.Request and extracts final text according to the model's response format. For an existing HTTP client, call check_response(provider, status, headers, decoded_json) before interpreting the response. Use non-streaming requests and disable overlapping retry loops.

```python
from providers import send_json

def step(key, saved):
    request = build_request(saved)  # Include saved chat history or a thread ID
    result = send_json(saved["provider"], request)
    return extract_final_text(result)
```

The HTTP adapters handle refused API calls. They cannot inspect personal ChatGPT, Claude.ai or Gemini web sessions. A retry delay is the earliest next attempt, and capacity may still be unavailable. Only use the generic adapter when your provider documents this behavior. Calls with no reliable delay require review. Tests use synthetic data.

## Add it to a chat app

Copy afterquota.py into your project. Provide a function that reads fresh quota information and sends one pending step. Here, client is your application's client and reset times are Unix seconds.

```python
from afterquota import Queue, Blocked

queue = Queue("private.db")
# Once per logical step, in your application
queue.submit("outline-3", {"thread": "chat-42", "next": "Draft section 3"})

def step(key, saved):
    resets = client.exhausted_window_reset_times()
    if resets:
        raise Blocked(*resets)
    return client.send_text(saved["thread"], saved["next"])

# In a separate long-running worker, open the same database and run this
queue.run(step)
```

Use queue.get("outline-3") for status or queue.cancel("outline-3") while waiting. An existing scheduler can call queue.tick(step) once per invocation. Only the local database is polled during a wait. Keep the worker running or arrange for it to restart. A sleeping computer catches up when awake.

For a confirmed temporary refusal with a positive Retry-After delay in seconds, raise Blocked(time.time() + delay). Never infer a reset from HTTP 429 alone. Billing failures, missing timestamps and ambiguous partial responses need review.

## Codex integration (experimental)

For an existing [Codex app-server](https://learn.chatgpt.com/docs/app-server) integration, import codex_step from codex_adapter. Use queue.run(codex_step(call, wait_for_text)). Supply an initialized JSON-RPC client function returning the result object and a listener that buffers events, waits for the matching completed turn, returns final text and raises on failure. Preserve existing approval prompts. Use the same account, provider and workspace. Pass the saved thread ID and next instruction as above. Optionally include a bucket key for a specific rateLimitsByLimitId entry. The default uses rateLimits.

This adapter checks before starting a new turn. A host that sees a quota interruption mid-task must first reconcile completed work and submit the remaining instruction. Test coverage uses simulated RPC responses. There is no browser integration or access to existing ChatGPT web chats.

## Operational limits

- Keep the database private. Checkpoints and results are plaintext. Use opaque references for sensitive content and keep credentials outside the queue.
- Each job gets four attempts by default, including quota checks. Set cap when submitting. Unknown exceptions mark the job for review and propagate to the worker supervisor.
- A crash during a call leaves the job running. Inspect the provider history before submitting a replacement under a new ID. Never blindly repeat external actions. Use provider idempotency where supported.
- One local database per account. Use trusted jobs, restrict tool permissions and check for changes to shared threads before continuing. Normal usage charges can apply.
- Contributions welcome. Add a simulated reset test and document the provider signal for each new adapter.

MIT licensed.
