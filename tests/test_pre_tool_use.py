import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / '.codex' / 'hooks' / 'pre_tool_use.py'


def event(tool_name, tool_input):
    return {'hook_event_name': 'PreToolUse', 'tool_name': tool_name, 'tool_input': tool_input}


def invoke(payload):
    return subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps(payload),
        text=True, capture_output=True, check=True,
    )


class PreToolUseTests(unittest.TestCase):
    def assert_denies(self, payload, literal):
        result = invoke(payload)
        response = json.loads(result.stdout)['hookSpecificOutput']
        self.assertEqual(response['hookEventName'], 'PreToolUse')
        self.assertEqual(response['permissionDecision'], 'deny')
        self.assertNotIn(literal, result.stdout + result.stderr)

    def test_allows_benign_commands_and_patches(self):
        commands = {
            'Bash': {'command': 'printf "%s" "$OPENAI_API_KEY_NAME"'},
            'apply_patch': {'command': 'Document using a local credentials store'},
            'mcp__sample__inspect': {'fields': ['file', 'method']},
        }
        for name, arguments in commands.items():
            with self.subTest(tool=name):
                result = invoke(event(name, arguments))
                self.assertEqual(result.stdout, '')
                self.assertEqual(result.stderr, '')

    def test_blocks_literals_without_echoing_them(self):
        pem = '-----BEGIN ' + 'OPENSSH PRIVATE KEY' + '-----'
        github = 'gh' + 'p_' + 'A' * 36
        github_fine = 'github' + '_pat_' + 'B' * 82
        openai = 'sk' + '-proj-' + 'C' * 48
        cases = [
            (event('Bash', {'command': f'write {github}'}), github),
            (event('apply_patch', {'command': f'add {pem}'}), pem),
            (event('mcp__sample__inspect', {'options': [{'literal': openai}]}), openai),
            (event('mcp__sample__inspect', {'options': {github_fine: 1}}), github_fine),
        ]
        for index, (payload, literal) in enumerate(cases):
            with self.subTest(case=index):
                self.assert_denies(payload, literal)

    def test_denies_malformed_payload_without_echoing_it(self):
        self.assert_denies(event('Bash', {'command': ['invalid input']}), 'invalid input')
        result = subprocess.run(
            [sys.executable, str(HOOK)], input='{broken', text=True,
            capture_output=True, check=True,
        )
        self.assertEqual(json.loads(result.stdout)['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertNotIn('broken', result.stdout + result.stderr)

    def test_configured_hook_can_run_from_a_nested_directory(self):
        config = json.loads((ROOT / '.codex' / 'hooks.json').read_text(encoding='utf-8'))
        registration, = config['hooks']['PreToolUse']
        for tool in ('Bash', 'apply_patch', 'mcp__sample__inspect'):
            self.assertIsNotNone(re.fullmatch(registration['matcher'], tool))
        hook, = registration['hooks']
        with tempfile.TemporaryDirectory(prefix='hook test ') as folder:
            root = Path(folder)
            nested = root / 'nested directory'
            nested.mkdir()
            copy = root / HOOK.relative_to(ROOT)
            copy.parent.mkdir(parents=True)
            shutil.copyfile(HOOK, copy)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            result = subprocess.run(
                hook['command'], shell=True, cwd=nested,
                input=json.dumps(event('Bash', {'command': 'git status'})),
                text=True, capture_output=True, check=True,
            )
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')


if __name__ == '__main__':
    unittest.main()
