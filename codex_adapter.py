"""Adapter for an initialized Codex app-server client supplied by the host."""
from afterquota import check_windows


def codex_step(call, wait_for_text):
    def step(key, saved):
        # call(method, params) returns the unwrapped JSON-RPC result.
        limits = call("account/rateLimits/read", {})
        bucket = (limits["rateLimitsByLimitId"][saved["bucket"]]
                  if "bucket" in saved else limits["rateLimits"])
        check_windows(bucket)
        thread = saved["thread"]
        call("thread/resume", {"threadId": thread, "excludeTurns": True})
        result = call("turn/start", {
            "threadId": thread,
            "input": [{"type": "text", "text": saved["next"]}]
        })
        return wait_for_text(thread, result["turn"]["id"])
    return step
