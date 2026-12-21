"""Run a three-provider quota simulation over loopback, without keys."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.request import Request

from afterquota import Queue
from providers import send_json

errors = {
    "claude": {"type": "rate_limit_error"},
    "openai": {"code": "rate_limit_exceeded"},
    "gemini": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "1s"}]},
}


class API(BaseHTTPRequestHandler):
    def do_POST(self):
        name = self.path[1:]
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        first = name not in self.server.seen
        self.server.seen.add(name)
        self.send_response(429 if first else 200)
        if first and name != "gemini":
            self.send_header("Retry-After", "1")
        self.end_headers()
        body = {"error": errors[name]} if first else {"text": data["next"]}
        self.wfile.write(json.dumps(body).encode())


def step(provider, saved):
    request = Request(f"http://127.0.0.1:{server.server_port}/{provider}",
                      data=json.dumps(saved).encode(),
                      headers={"Content-Type": "application/json"})
    return send_json(provider, request)["text"]


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 0), API) as server, TemporaryDirectory() as tmp:
        server.seen = set()
        Thread(target=server.serve_forever, daemon=True).start()
        queue = Queue(tmp + "/jobs.db")
        for name in errors:
            queue.submit(name, {"next": "Continue section 3"})
        for _ in range(200):
            event = queue.tick(step)
            if event:
                print(event["id"], event["state"], event["answer"] or "")
            elif all(queue.get(k)["state"] == "done" for k in errors):
                break
            else:
                time.sleep(.05)
        else:
            raise RuntimeError("Demo did not finish")
        server.shutdown()
