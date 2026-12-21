from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import subprocess
import unittest
from unittest.mock import patch

from aq_cli import main


class Login(unittest.TestCase):
    def check(self, payload, code=0, trial=False):
        output = StringIO()
        response = subprocess.CompletedProcess([], code, payload, "private stderr")
        with patch("native_cli.executable", return_value="/local/claude"), patch(
                "native_cli.subprocess.run", return_value=response) as run, redirect_stdout(
                output), redirect_stderr(output):
            result = main(["claude-test", "--allow-two-turns"] if trial else ["claude-check"])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["/local/claude", "auth", "status"])
        self.assertNotIn("private", output.getvalue())
        return result, output.getvalue()

    def test_signed_out_never_sends(self):
        rc, msg = self.check('{"loggedIn":false,"authMethod":"none"}', 1, True)
        self.assertEqual(rc, 1)
        self.assertIn("claude auth login", msg)

    def test_signed_in_redacted(self):
        self.assertEqual(self.check('{"loggedIn":true,"email":"private"}')[0], 0)

    def test_inconclusive(self):
        for body, code in [('{"loggedIn":true}', 1), ('{"loggedIn":"true"}', 0),
                           ('private', 0), ('null', 1), ('{}', 0)]:
            self.assertEqual(self.check(body, code, True)[0], 1)
