"""A fake provider with two overlapping quota windows."""
from tempfile import TemporaryDirectory
import time
from afterquota import Queue, check_windows

start = time.time()


def chat(key, saved):
    elapsed = time.time() - start
    print(f"{elapsed:.1f}s  Checking quota for {key}", flush=True)
    check_windows({
        "primary": {"usedPercent": 100 if elapsed < 1 else 0, "resetsAt": start+1},
        "secondary": {"usedPercent": 100 if elapsed < 3 else 0, "resetsAt": start+3}
    })
    return f"Resumed {saved['thread']} at step {saved['next']}"


with TemporaryDirectory() as folder:
    queue = Queue(folder + "/demo.db")
    queue.submit("draft", {"thread": "chat-42", "next": 3})
    while True:
        event = queue.tick(chat)
        if event:
            print(event["answer"] or event["state"], flush=True)
            if event["state"] != "waiting":
                break
        time.sleep(0.1)
