#!/usr/bin/env python3
"""Matched live B workflows in disposable Git fixtures; retain all raw evidence.

Uses the real Fable CLI and native OMC Codex teams. Never changes user repositories.
Run `python3 effort_eval.py prepare`, then launch/collect each arm after building the candidate. Pilot, not a power study.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import tomllib
import uuid
from host_runtime import executable, lead_permissions
from process_observer import observe
from durability_fixture import FIXTURE as DURABILITY_FIXTURE
from tripwire import run_checks
# Shared stable provider selection, available from either a source or candidate.
from codex_cage import select_python
from worker_profiles import subscription_environment

HOME = Path.home()
STATE = HOME / '.local/share/omc-pair'

FIXTURES = {
    'durability': DURABILITY_FIXTURE,
    'events': {
        'brief': 'Repair normalize(events): preserve input objects, deduplicate by (source,id) keeping the first occurrence, normalize aware timestamps to UTC and interpret naive timestamps as UTC, then sort chronologically with stable ties. Return new dictionaries with source,id,at; at must use datetime.isoformat() in UTC. Edit only normalize.py and timestamps.py.',
        'scope': ['normalize.py', 'timestamps.py'],
        'files': {
            'timestamps.py': 'from datetime import datetime, timezone\ndef utc(value):\n    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)\n',
            'normalize.py': 'from timestamps import utc\ndef normalize(events):\n    seen = set()\n    rows = []\n    for event in events:\n        if event["id"] in seen: continue\n        seen.add(event["id"])\n        event["at"] = utc(event["at"]).isoformat()\n        rows.append(event)\n    return sorted(rows, key=lambda row: row["at"])\n',
            'acceptance.py': '''from normalize import normalize
from copy import deepcopy
rows = [{"source":"a","id":"1","at":"2026-01-01T02:00:00+02:00"}, {"source":"b","id":"1","at":"2025-12-31T23:30:00+00:00"}, {"source":"a","id":"1","at":"2027-01-01T00:00:00"}]
before = deepcopy(rows)
out = normalize(rows)
assert rows == before, "input mutated"
assert [(r['source'],r['id']) for r in out] == [('b','1'),('a','1')]
assert out[1]['at'] == '2026-01-01T00:00:00+00:00'
assert normalize([]) == []
assert normalize([{'source':'x','id':'x','at':'2026-01-01T00:00:00'}])[0]['at'].endswith('+00:00')
''',
        },
        'review': '''from normalize import normalize
from copy import deepcopy
rows = [{'source':'z','id':'1','at':'2026-06-01T20:00:00-04:00'}, {'source':'a','id':'2','at':'2026-06-02T00:00:00Z'}, {'source':'z','id':'1','at':'2000-01-01T00:00:00Z'}]
before = deepcopy(rows)
out = normalize(rows)
assert rows == before
assert [r['id'] for r in out] == ['1','2'], 'stable ties / first duplicate'
assert out[0]['at'] == '2026-06-02T00:00:00+00:00'
out[0]['source'] = 'changed'
assert rows == before, 'aliased input'
''',
    },
    'settings': {
        'brief': 'Repair layered settings: load(defaults,project,user) merges layers in that precedence order. Merge dictionaries recursively; lists and all non-dictionary values (including False, 0, empty strings and None) replace older values. Return independent deep copies without mutating or aliasing any input. Edit only merge.py and loader.py.',
        'scope': ['merge.py', 'loader.py'],
        'files': {
            'merge.py': 'def merge(base, overlay):\n    for key, value in overlay.items():\n        if value: base[key] = value\n    return base\n',
            'loader.py': 'from merge import merge\ndef load(defaults, project, user):\n    return merge(merge(defaults, user), project)\n',
            'acceptance.py': '''from loader import load
from copy import deepcopy
a={'service':{'host':'localhost','port':80},'enabled':True,'list':[1]}
b={'service':{'port':81},'enabled':False}
c={'service':{'port':0},'list':[],'label':''}
before=deepcopy([a,b,c])
out=load(a,b,c)
assert out == {'service':{'host':'localhost','port':0},'enabled':False,'list':[],'label':''}
assert [a,b,c] == before
out['service']['host']='changed'
assert [a,b,c] == before
''',
        },
        'review': '''from loader import load
from copy import deepcopy
for a,b,c in [({'a':{'b':1}},{'a':None},{}), ({'a':3},{'a':{'x':[{'y':1}]}},{}), ({'x':[1]},{'x':[2]},{'x':[3]})]:
    before=deepcopy([a,b,c]); out=load(a,b,c)
    assert [a,b,c] == before
    if isinstance(out.get('a'),dict): out['a']['x'][0]['y']=100
    if 'x' in out: out['x'].append(4)
    assert [a,b,c] == before
assert load({'a':{'b':1}},{'a':None},{}) == {'a':None}
assert load({'a':False},{'a':True},{'a':False}) == {'a':False}
''',
    },
}


def command(argv, **kwargs):
    return subprocess.run(argv, check=True, capture_output=True, text=True, **kwargs)


def lead(specfile):
    spec = json.loads(Path(specfile).read_text())
    folder = Path(specfile).parent
    candidate = Path(spec['candidate'])
    runtime = candidate / 'bin/omc-pair-runtime'
    protocol = (candidate / 'STEP_PROTOCOL.md').read_text()
    prompt = f'''Execute this single authorized OMC B evaluation in this disposable repository. Do not use any other repository or previous solution. Do not read or write automatic memory; this is an isolated evaluation. Do not spawn auxiliary agents; the one native OMC Codex worker specified below is the evaluated worker. No commits of the solution, pushing, deployments or external effects.
Your fixed task: {spec['brief']}
Use ONLY {runtime} for native OMC commands and step commands. Read {candidate / 'STEP_PROTOCOL.md'} now. Use this native team command: {runtime} team 1:codex:executor --no-decompose '<brief with work_id and instructions to wait for step binding>'. Your selected team profile is {spec['profile']}. Keep the same inherited profile. The work_id is eval-{spec['fixture']}. Scope: {json.dumps(spec['scope'])}. Repository is {spec['workspace']}. Acceptance argv is ["{select_python()}","-B","acceptance.py"], acceptance_files ["acceptance.py"]. Baseline is clean and committed. Rollback restores the registered owned files from HEAD. External effects are empty. Register with execution_mode="consult-first" and attempt_limit=2 to preserve this historical comparison protocol. Register BEFORE team launch. Run the native team launch in the background, then read config/tasks and bind immediately while it is still launching. Do not wait synchronously for the launch command; that deadlocks a worker waiting for binding. Bind the created native task as soon as team/worker IDs exist; workspace must be the actual worker cwd from native read-config (native named worktrees are expected; acceptance runs there). For high bind log exception_reason "matched high-first control". Native worker startup may initially wait because binding is not ready; send it the work_id and binding after bind. Actual worker effort must be recorded by step claim. Use the gate's own claim, request, decide, ack, check and complete operations. A native claim-task wrapper result is a step record, not a native claimToken.
First orient with the worker, issue continue and require ack. Then supervise it to step_ready, independently inspect the diff and step check, issue finish only on passing proof and require worker ack/complete. Lead must not edit implementation or acceptance files. Read ledger status and mailbox regularly; do not wait for a worker answer without checking its request. Do not turn a binding/claim error into speculative direct Node/lifecycle bypass. Use at most two attempts. When completed or genuinely blocked, stop the native team through shutdown. Report exact outcome and evidence. Keep the lead running until workers are stopped. The independent post-acceptance review is run by the external evaluator, not by you. Do not inspect files outside this fixture except the supplied B runtime/protocol. Limit the run to 8 minutes; if blocked, preserve evidence and shut down.
'''
    argv = [executable('claude'), *lead_permissions(), '-p', '--model', 'claude-fable-5-1[1m]', '--effort', 'high',
            '--output-format', 'stream-json', '--verbose', '--max-turns', '70',
            '--settings', json.dumps({'forceLoginMethod': 'claudeai', 'hooks': {'PreToolUse': [{'matcher':'Bash|Edit|Write|MultiEdit|NotebookEdit',
                'hooks':[{'type':'command','command':shlex.join([select_python(), str(candidate / 'cage.py')]),'timeout':10}]}]}}),
            '--append-system-prompt', (candidate / 'coordinator.txt').read_text(),
            '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
            '--tools', 'Bash,Read,Write,Edit', '--allowedTools', 'Bash,Read,Write,Edit']
    start = time.monotonic()
    with observe(spec['workspace'], candidate), (folder / 'lead.jsonl').open('w') as out, (folder / 'lead.stderr').open('w') as err:
        # observe installs the session descriptor on Linux. Capture the child
        # environment only after entering it, just like the production launcher.
        env = dict(os.environ, CLAUDE_CODE_DISABLE_AUTO_MEMORY='1', OMC_PAIR_ACTIVE='1', OMC_CODEX_WORKER_PROFILE=spec['profile'], OMC_TEAM_NO_RC='1',
                   OMC_CAGE_RUNTIME=str(candidate), OMC_CAGE_LEADER=spec['workspace'],
                   OMC_CAGE_LEDGER_INDEX=str(folder / 'cage-ledgers.jsonl'),
                   SHELL='/bin/bash', PATH=str(HOME / '.local/bin') + os.pathsep + os.environ['PATH'])
        env.pop('CLAUDECODE', None)
        env = subscription_environment(env)
        process = subprocess.Popen(argv, cwd=spec['workspace'], env=env, stdin=subprocess.PIPE, stdout=out, stderr=err, text=True)
        session = command(['tmux','display-message','-p','-t',os.environ['TMUX_PANE'],'#{session_name}']).stdout.strip()
        payload = prompt
        previous = {}
        with (folder / 'terminal-evidence.jsonl').open('w') as terminal:
            while True:
                try:
                    process.communicate(payload, timeout=3)
                    break
                except subprocess.TimeoutExpired:
                    payload = None
                # Retain changed screens from this evaluation's panes only.
                # Startup teardown must not erase the provider's real error.
                panes = subprocess.run(['tmux','list-panes','-t',session,'-F','#{pane_id}'],capture_output=True,text=True)
                for pane in panes.stdout.split():
                    screen = subprocess.run(['tmux','capture-pane','-p','-t',pane,'-S','-100'],capture_output=True,text=True).stdout
                    if previous.get(pane) != screen:
                        terminal.write(json.dumps({'epoch':time.time(),'pane':pane,'screen':screen})+'\n')
                        terminal.flush()
                        previous[pane] = screen
                if time.monotonic() - start >= 600:
                    process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill(); process.wait()
                    (folder / 'lead-timeout.json').write_text(json.dumps({'seconds':600,'requires_native_team_cleanup':True}))
                    break
    (folder / 'lead-exit.json').write_text(json.dumps({'returncode':process.returncode,'seconds':time.monotonic()-start}))


def prepare(root, fixture, profile, candidate):
    definition = FIXTURES[fixture]
    folder = root / f'{fixture}-{profile}'
    repo = folder / 'repo'
    repo.mkdir(parents=True)
    for name, source in definition['files'].items():
        (repo / name).write_text(source)
    (repo / '.gitignore').write_text('.omc/\n__pycache__/\n')
    for args in (['init','-q'], ['add','.'], ['-c','user.name=OMC Evaluation','-c','user.email=fixture@example.test',
                                         '-c','core.hooksPath=/dev/null','-c','commit.gpgsign=false','commit','-qm','fixed evaluation fixture']):
        command(['git',*args], cwd=repo)
    (folder / 'post_acceptance.py').write_text(definition['review'])
    spec = {'fixture':fixture,'profile':profile,'candidate':str(candidate),'workspace':str(repo),
            'brief':definition['brief'],'scope':definition['scope'],
            'baseline':command(['git','rev-parse','HEAD'],cwd=repo).stdout.strip(),
            'acceptance_sha256':hashlib.sha256((repo/'acceptance.py').read_bytes()).hexdigest(),
            'review_sha256':hashlib.sha256(definition['review'].encode()).hexdigest()}
    # Trust only repositories generated by this harness, after writing their
    # fixed files. No broad parent trust, sandbox bypass or unrelated project edit.
    require_root = (STATE / 'evaluations').resolve()
    if not repo.resolve().is_relative_to(require_root):
        raise ValueError('fixture trust outside evaluation directory')
    config = HOME / '.codex/config.toml'
    original = config.read_text()
    if str(repo) not in tomllib.loads(original).get('projects', {}):
        updated = original + '\n[projects.' + json.dumps(str(repo)) + ']\ntrust_level = "trusted"\n'
        tomllib.loads(updated)
        staged = config.with_name('config.eval-' + uuid.uuid4().hex + '.tmp')
        staged.write_text(updated)
        staged.chmod(config.stat().st_mode & 0o777)
        if config.read_text() != original:
            staged.unlink()
            raise RuntimeError('Codex config changed during fixture registration')
        staged.replace(config)
    (folder / 'spec.json').write_text(json.dumps(spec,indent=2))
    return folder


def launch(folder):
    folder = Path(folder).resolve()
    spec = json.loads((folder / 'spec.json').read_text())
    name = 'omc-pair-eval-' + spec['fixture'] + '-' + ('medium' if spec['profile'] == 'omc-pair' else 'high') + '-' + uuid.uuid4().hex[:6]
    argv = [sys.executable, str(Path(__file__).resolve()), '_lead', str(folder / 'spec.json')]
    command(['tmux','new-session','-d','-s',name,'-c',spec['workspace'],shlex.join(argv)])
    (folder / 'launch.json').write_text(json.dumps({'session':name,'started_epoch':time.time()}))
    print(name)


def collect(folder):
    from pair_runtime import Native, Ledger
    folder = Path(folder).resolve()
    spec = json.loads((folder / 'spec.json').read_text())
    native = Native(Path(spec['workspace']), Path(spec['candidate']))
    ledger = Ledger(native.team_root('pair-ledger').parent.parent / 'pair-ledger', native)
    steps = ledger.all()
    (folder / 'steps.json').write_text(json.dumps(steps, indent=2))
    ledger.db.close()
    final = None
    for line in (folder / 'lead.jsonl').read_text().splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if value.get('type') == 'result': final = value
    usage = final.get('modelUsage') if final else None
    lead_tokens = sum(sum(v.get(k,0) for k in ('inputTokens','outputTokens','cacheReadInputTokens','cacheCreationInputTokens')) for v in usage.values()) if usage else None
    workspaces = {spec['workspace']} | {s.get('binding',{}).get('workspace') for s in steps}
    started = json.loads((folder/'launch.json').read_text())['started_epoch']
    worker_usage = []
    # Inspect only recent session metadata; never copy unrelated conversations.
    for day in sorted((HOME / '.codex/sessions').glob('*/*/*')):
        if day.stat().st_mtime < started - 86400: continue
        for path in day.glob('*.jsonl'):
            if path.stat().st_mtime < started: continue
            with path.open() as handle:
                try: meta = json.loads(handle.readline()).get('payload',{})
                except ValueError: continue
                if meta.get('cwd') not in workspaces: continue
                total = None
                for line in handle:
                    try: event = json.loads(line)
                    except ValueError: continue
                    data = event.get('payload',{})
                    if event.get('type') == 'event_msg' and data.get('type') == 'token_count':
                        total = (data.get('info') or {}).get('total_token_usage') or total
            worker_usage.append({'session_id':meta.get('id'),'rollout':str(path),'usage':total})
    worker_tokens = sum(row['usage']['total_tokens'] for row in worker_usage) if worker_usage and all(row['usage'] for row in worker_usage) else None
    accepted = len(steps) == 1 and steps[0]['phase'] == 'completed'
    review = None
    review_seconds = 0
    if accepted:
        begin = time.monotonic()
        # Reconstruct the accepted checkpoint in an independent worktree. Native
        # shutdown may remove the worker tree; its durable artifact must suffice.
        workspace = folder / 'independent-review'
        if not workspace.exists():
            command(['git','worktree','add','--detach',str(workspace),spec['baseline']],cwd=spec['workspace'])
            checkpoint = Path(steps[0]['checkpoint'])
            patch = checkpoint / 'tracked.patch'
            if patch.stat().st_size:
                command(['git','apply','--binary','--exclude=AGENTS.md',str(patch)],cwd=workspace)
            for relative in spec['scope']:
                saved = checkpoint / 'untracked' / relative
                if saved.is_file():
                    target = workspace / relative
                    target.parent.mkdir(parents=True,exist_ok=True)
                    target.write_bytes(saved.read_bytes())
        review_file = folder / 'post_acceptance.py'
        if hashlib.sha256(review_file.read_bytes()).hexdigest() != spec['review_sha256']:
            review = {'ok':False, 'returncode':125, 'error':'independent review changed from its prepared hash'}
        else:
            result = run_checks([{'name':'review', 'invariant':'independent held-out behavior',
                'argv':[sys.executable,'-B','-c',review_file.read_text()]}], workspace, folder,
                'independent-' + uuid.uuid4().hex, 30, lambda child: None)[0]
            review_seconds = time.monotonic() - begin
            review = {**result, 'seconds':review_seconds, 'workspace':str(workspace)}
    exit_info = json.loads((folder/'lead-exit.json').read_text()) if (folder/'lead-exit.json').exists() else {}
    cage_log = ledger.root / 'cage.jsonl'
    cage_refusals = len(cage_log.read_text().splitlines()) if cage_log.exists() else 0
    outcome = {'cage_refusals':cage_refusals, 'cage_log':str(cage_log), 'fixture':spec['fixture'],'profile':spec['profile'],'accepted':accepted,'review':review,
               'lead_tokens':lead_tokens,'worker_tokens':worker_tokens,'worker_usage':worker_usage,
               'total_tokens':lead_tokens + worker_tokens if lead_tokens is not None and worker_tokens is not None else None,
               'workflow_seconds':time.time() - started if exit_info else None,
               'lead_seconds':exit_info.get('seconds'),
               'timing_method':'launch through collection, including review reconstruction',
               'attempts':steps[0]['attempt'] if steps else None,
               'effective_efforts':[s.get('process',{}).get('effort') for s in steps],
               'lead_result':final.get('result') if final else None,
               'lead_usage_by_model':usage,
               'status':'measured' if accepted and review and review['ok'] and worker_tokens is not None else 'incomplete_or_invalid'}
    (folder/'result.json').write_text(json.dumps(outcome,indent=2))
    print(json.dumps({k:v for k,v in outcome.items() if k not in ('lead_result','worker_usage','lead_usage_by_model')},indent=2))


def main():
    if sys.argv[1:2] == ['_lead']:
        lead(sys.argv[2]); return
    if sys.argv[1:2] == ['launch']:
        launch(sys.argv[2]); return
    if sys.argv[1:2] == ['collect']:
        collect(sys.argv[2]); return
    if sys.argv[1:2] != ['prepare']:
        raise SystemExit('Usage: effort_eval.py prepare | launch folder | collect folder')
    candidate = Path(json.loads((STATE/'candidate.json').read_text())['root'])
    root = STATE / 'evaluations' / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6])
    folders = []
    for index, fixture in enumerate(FIXTURES):
        for profile in (['omc-pair','omc-routine'] if index % 2 == 0 else ['omc-routine','omc-pair']):
            folders.append(str(prepare(root,fixture,profile,candidate)))
    (root/'order.json').write_text(json.dumps(folders,indent=2))
    print(root)


if __name__ == '__main__':
    main()
