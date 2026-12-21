import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from providers import Blocked, Review, check_response, send_json

CLAUDE = {"type": "rate_limit_error"}
OPENAI = {"code": "rate_limit_exceeded"}
GEMINI = {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "6.5s"}]}


class Signals(unittest.TestCase):
    def signal(self, provider, error, seconds=None, expected=105):
        headers = {} if seconds is None else {"Retry-After": seconds}
        with self.assertRaises(Blocked) as pause:
            check_response(provider, 429, headers, {"error": error}, now=100)
        self.assertEqual(pause.exception.until, expected)

    def test_claude(self):
        self.signal("claude", CLAUDE, "5")

    def test_openai(self):
        self.signal("openai", OPENAI, "5")

    def test_google(self):
        self.signal("gemini", GEMINI, expected=106.5)

    def test_later_hint(self):
        self.signal("gemini", GEMINI, "8", 108)
        self.signal("gemini", GEMINI, "3", 106.5)

    def test_http(self):
        self.signal("http", {}, "Thu, 01 Jan 1970 00:01:45 GMT")

    def test_billing(self):
        for code in ("credit_balance_exhausted", "insufficient_quota"):
            with self.assertRaises(Review):
                check_response("openai", 429, {"Retry-After": "10"},
                               {"error": {"code": code}})

    def test_bad_delay(self):
        for value in ("bad", "0", "-1"):
            with self.assertRaises(Review):
                check_response("claude", 429, {"retry-after": value},
                               {"error": CLAUDE})

    def test_unknown(self):
        with self.assertRaises(Review):
            check_response("gemini", 429, {}, {"error": {"status": "RESOURCE_EXHAUSTED"}})

    def test_auth(self):
        with self.assertRaises(Review):
            check_response("http", 401, {"Retry-After": "1"}, {})

    @patch("providers.urlopen")
    def test_transport(self, send):
        send.side_effect = HTTPError("https://example.org", 429, "slow",
                                     {"retry-after": "12"},
                                     io.BytesIO(b'{"error":{"type":"rate_limit_error"}}'))
        with self.assertRaises(Blocked):
            send_json("claude", "https://example.org")
        send.assert_called_once()
