import tempfile
from pathlib import Path
import unittest

import cage
from subscription_guard import refusal


class SubscriptionGuardTests(unittest.TestCase):
    def call(self, command, cwd=None):
        return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or Path.cwd())}

    def test_observed_curl_probe_is_denied_after_source_and_inspection(self):
        command = 'grep -n conflict app.py | head -70; cd /tmp/app && set -a && . ./.env; curl -s https://api.openai.com/v1/chat/completions -H "Authorization: Bearer $OPENAI_API_KEY"'
        self.assertIsNotNone(refusal(self.call(command)))

    def test_sdk_probe_script_is_denied_for_lead_and_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / 'openai_probe.py'
            script.write_text('from openai import OpenAI\nclient = OpenAI()\nclient.chat.completions.create(model="fixture", messages=[])\n')
            for command in [f'.venv/bin/python {script} 2>&1 | tail -2', 'python3 openai_probe.py', f'{script}']:
                data = self.call(command, root)
                self.assertIsNotNone(refusal(data))
                for worker in [False, True]:
                    result = cage.evaluate(data, [], root / 'runtime', worker)
                    self.assertEqual(result['hookSpecificOutput']['permissionDecision'], 'deny')
            self.assertIsNotNone(refusal(self.call(f'cd {root} && python3 openai_probe.py', root.parent)))

    def test_inline_python_and_curl_wrapped_in_shell_are_denied(self):
        for command in ["python3 -c 'client.responses.create(model=\"fixture\")'",
                        "grep -n parser app.py; python3 -c 'client.responses.create(model=\"fixture\")'",
                        "bash -c 'curl https://api.openai.com/v1/models'",
                        "python3 - <<'PY'\nclient.embeddings.create(input='fixture')\nPY"]:
            self.assertIsNotNone(refusal(self.call(command)))

    def test_source_inspection_and_offline_work_remain_available(self):
        for command in ["rg 'api.openai.com|responses.create' src", "grep -n 'chat.completions.create' parser.py | head -8",
                        "printf '%s' 'curl https://api.openai.com'", "python3 -m unittest", "git diff", "codex --version"]:
            self.assertIsNone(refusal(self.call(command)), command)
        self.assertIsNone(refusal({"tool_name": "Write", "tool_input": {"content": "client.responses.create()"}}))

    def test_codex_command_payload_is_supported(self):
        self.assertIsNotNone(refusal({"tool_name": "exec_command", "tool_input": {"cmd": "curl https://api.openai.com/v1/responses"}}))

    def test_direct_codex_child_cannot_bypass_managed_launch(self):
        for command in ['codex exec "review"', 'env codex -c forced_login_method="api"', 'node /opt/codex.js exec review']:
            self.assertIsNotNone(refusal(self.call(command)))
        for command in ['codex --version', 'codex login status', 'omc team 1:codex:executor work']:
            self.assertIsNone(refusal(self.call(command)))


if __name__ == '__main__':
    unittest.main()
