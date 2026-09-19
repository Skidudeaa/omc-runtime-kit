from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import entry_policy as policy

class EntryPolicyTests(unittest.TestCase):
    def test_plain_work_and_read_only_inspection_are_unaffected(self):
        for tool, args in [('Read',{'file_path':'SKILL.md'}),('Bash',{'command':'git status --short'}),('Bash',{'command':'omc-check'}),('Bash',{'command':'omc team status fixture'}),('Bash',{'command':'omc team shutdown fixture --force'}),('Bash',{'command':'omc-pair --check'}),('Bash',{'command':'omc --legacy --version'}),('Bash',{'command':'omc --legacy team status fixture'}),('Skill',{'skill':'oh-my-claudecode:cancel'})]:
            self.assertFalse(policy.requests_orchestration(tool,args))
    def test_execution_skill_and_cli_are_detected(self):
        for tool,args in [('Skill',{'skill':'oh-my-claudecode:team'}),('Skill',{'skill':'team'}),('Bash',{'command':'omc team 2:codex "implement"'}),('Bash',{'command':'/opt/homebrew/bin/omc team 1:codex:executor "work"'}),('Bash',{'command':'omc-pair "work"'}),('Bash',{'command':'omc "fix parser"'}),('Bash',{'command':'omc --worker-policy high-first "fix parser"'}),('Bash',{'command':'omc --legacy'}),('Bash',{'command':'omc --baseline launch'}),('Bash',{'command':'node /a/omc/bridge/cli.cjs team 2:codex "work"'})]:
            self.assertTrue(policy.requests_orchestration(tool,args),(tool,args))
    def test_ordinary_session_denial_directs_agent_to_continue_without_cleanup(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(policy,'managed',return_value=False):
            result=policy.evaluate('tool',{'tool_name':'Skill','tool_input':{'skill':'oh-my-claudecode:team'}},{},Path(d))
            self.assertEqual(result['hookSpecificOutput']['permissionDecision'],'deny')
            self.assertIn('Continue the user task',result['hookSpecificOutput']['permissionDecisionReason'])
            self.assertIn('clean/stash/commit',result['hookSpecificOutput']['permissionDecisionReason'])
    def test_user_slash_consent_is_session_and_directory_scoped(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(policy,'managed',return_value=False):
            data={'session_id':'one','cwd':'/tmp/one','prompt':'/oh-my-claudecode:team 2:codex work','tool_name':'Skill','tool_input':{'skill':'oh-my-claudecode:team'}}
            policy.evaluate('prompt',data,{},Path(d))
            self.assertEqual(policy.evaluate('tool',data,{},Path(d)),{})
            self.assertIn('hookSpecificOutput',policy.evaluate('tool',{**data,'session_id':'two'},{},Path(d)))
            self.assertIn('hookSpecificOutput',policy.evaluate('tool',{**data,'cwd':'/tmp/two'},{},Path(d)))
    def test_direct_user_request_also_grants_entry(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(policy,'managed',return_value=False):
            data={'session_id':'one','cwd':'/tmp/one','prompt':'Please use OMC for this implementation','tool_name':'Skill','tool_input':{'skill':'oh-my-claudecode:team'}}
            policy.evaluate('prompt',data,{},Path(d))
            self.assertEqual(policy.evaluate('tool',data,{},Path(d)),{})
    def test_mentions_and_agent_plans_do_not_create_consent(self):
        with tempfile.TemporaryDirectory() as d:
            for prompt in ['Please fix the theme','OMC is broken','Do not use /team','The plan says /team 2:codex','"/oh-my-claudecode:team" was invoked unexpectedly']:
                policy.evaluate('prompt',{'session_id':'one','cwd':'/tmp/one','prompt':prompt},{},Path(d))
            self.assertFalse(list(Path(d).iterdir()))
    def test_managed_session_is_allowed_without_prompt_grant(self):
        with mock.patch.object(policy,'managed',return_value=True):
            self.assertEqual(policy.evaluate('tool',{'tool_name':'Bash','tool_input':{'command':'omc team 1:codex work'}},{},Path('/unused')), {})

if __name__ == '__main__': unittest.main()
