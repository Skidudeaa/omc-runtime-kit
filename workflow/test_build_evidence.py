import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

import build_evidence as evidence
import build_steering as steering


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.job = Path(scratch.name) / 'job'
        self.workspace = self.job / 'tree'
        self.runner = self.job / 'runner'
        self.workspace.mkdir(parents=True)
        self.runner.mkdir()
        self.metadata = {'workspace': str(self.workspace), 'owner': str(self.workspace)}
        self.launch = {'timeout_seconds': 1000, 'token_allowance': 10000}
        self.scratch = steering.prepare(self.runner, self.workspace, {'max_seconds': 1000, 'max_tokens': 10000})

    def test_local_demo_and_dedup_survive_tree_removal(self):
        from shutil import rmtree
        (self.workspace / 'index.html').write_text('<audio src="tone.wav"></audio><link href="view.css">')
        (self.workspace / 'view.css').write_text('body{background:url(shot.png)}')
        (self.workspace / 'tone.wav').write_bytes(b'audio')
        (self.workspace / 'shot.png').write_bytes(b'image')
        text = '[demo](<' + str(self.workspace / 'index.html') + '>)'
        (self.runner / 'result.json').write_text(json.dumps({'structured':{'summary':text}}))
        data = evidence.collect_attempt(self.job, self.runner, self.metadata)
        self.assertFalse(data['unresolved'])
        row = data['targets']['index.html']
        self.assertEqual(len(row['files']), 4)
        again = evidence.capture(self.job, self.workspace, ['tone.wav'])
        self.assertTrue(os.path.samefile(Path(row['bundle'])/'tone.wav', Path(again['bundle'])/'tone.wav'))
        rmtree(self.workspace)
        evidence.verify(row)
        self.assertIn(row['link'], evidence.presented(text,self.workspace,data))
        self.assertEqual((Path(row['bundle'])/'shot.png').read_bytes(),b'image')

    def test_missing_asset_then_retry_and_verify_corrupt_blob(self):
        (self.workspace/'view.html').write_text('<img src="missing.png">')
        with self.assertRaises(FileNotFoundError):
            evidence.capture(self.job,self.workspace,['view.html'])
        (self.workspace/'missing.png').write_bytes(b'png')
        saved = evidence.capture(self.job,self.workspace,['view.html'])
        f = Path(saved['bundle'])/'missing.png'
        f.chmod(0o600)
        f.write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'verification|Invalid saved'):
            evidence.verify(saved)

    def test_markdown_fragments_are_navigation_not_filenames(self):
        (self.workspace / "README.md").write_text("# Recorded")
        (self.workspace / "a#b").write_text("literal")
        (self.workspace / "#demo?%23").write_text("literal delimiters")
        text = ("[read](README.md#recorded) [code](README.md:12) [same](#here) [hash](a%23b) "
                "[demo](%23demo%3F%2523?v=2#heading)")
        data = evidence.collect_attempt(self.job, self.runner, self.metadata, result={"structured":text})
        self.assertEqual(set(data["targets"]), {"README.md", "a#b", "#demo?%23"})
        self.assertFalse(data["unresolved"])
        presented = evidence.presented(text, self.workspace, data)
        self.assertIn("README.md#recorded>", presented)
        self.assertIn("README.md:12>", presented)
        self.assertIn("[same](#here)", presented)
        self.assertIn("/a%23b>", presented)
        self.assertIn("/%23demo%3F%2523?v=2#heading>", presented)

    def test_template_static_assets_and_inline_svg_survive_retirement(self):
        for folder in ("templates", "static/css", "static/fonts"):
            (self.workspace / folder).mkdir(parents=True)
        page = "templates/page.html"
        (self.workspace / page).write_text("""<link href="{{ static_url('css/test.css') }}&v=1">
            <script src="{{ url }}"></script>""")
        (self.workspace / "static/css/test.css").write_text("""
            .a {background:url("data:image/svg+xml,%3Csvg fill='url(%23v)'%3E")}
            .b {src:url('/static/fonts/test.woff2')}""")
        with self.assertRaises(FileNotFoundError):
            evidence.capture(self.job, self.workspace, [page])
        (self.workspace / "static/fonts/test.woff2").write_bytes(b"font")
        saved = evidence.capture(self.job, self.workspace, [page])
        self.assertEqual(set(saved["files"]), {page, "static/css/test.css", "static/fonts/test.woff2"})
        self.assertEqual(saved["unrendered_template_links"], [{"source":page, "expression":"{{ url }}"}])

    def test_reject_escape_and_checkpoint_retains_measured_bytes(self):
        sensitive = self.job/'other'
        sensitive.write_text('outside')
        (self.workspace/'symlink').symlink_to(sensitive)
        os.link(sensitive,self.workspace/'hardlink')
        for path in ['symlink','hardlink','../other']:
            with self.assertRaises((OSError,ValueError)):
                evidence.capture(self.job,self.workspace,[path])
        area = self.workspace/self.scratch
        (area/'score').write_text('78 -> 0')
        (area/'publish.json').write_text(json.dumps({'finding':'fewer dropped attacks','files':[self.scratch+'/score']}))
        evidence.checkpoint(self.job,self.runner,self.metadata)
        evidence.checkpoint(self.job,self.runner,self.metadata)
        self.assertEqual(len(list((self.runner/'discoveries').glob('*.json'))),1)
        row=json.loads((self.runner/'latest-discovery.json').read_text())
        self.assertEqual(row['files'][self.scratch+'/score'],hashlib.sha256(b'78 -> 0').hexdigest())

    def test_racing_requests_cannot_double_allocate_and_solo_claims_unused_share(self):
        wins=[]
        def reserve(name):
            try:
                wins.append(steering.reserve(self.runner,name,None,None,'same decisive test'))
            except ValueError:
                pass
        threads = [threading.Thread(target=reserve,args=(str(i),)) for i in range(6)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(len(wins),1)
        self.assertEqual(steering.reserve(self.runner,wins[0]['id'],None,None,'same decisive test'),wins[0])
        self.assertEqual(steering.limits(self.runner,self.launch,800,5000),(7500,750))
        alternate=self.job/'other-runner'
        alternate.mkdir()
        steering.prepare(alternate,self.workspace,{'max_tokens':10000,'max_seconds':1000})
        self.assertEqual(steering.limits(alternate,self.launch,750,0),(10000,1000))
        with self.assertRaises(ValueError):steering.reserve(alternate,'too-late',None,None,'test')

    def test_spinning_rearms_once_at_half_but_a_recent_measurement_buys_time(self):
        launch = {'created_at':1000, 'timeout_seconds':5400}
        activity = {'commands':66,'messages':107}
        def window(elapsed, discovery=None, decision=None):
            return steering.decision_window(launch,{'elapsed_seconds':elapsed},activity,discovery,decision,'running',False)
        self.assertIsNone(window(299))
        self.assertEqual(window(305), 'first')
        self.assertEqual(window(2700),'half')
        self.assertIsNone(window(2700,{'captured_at':3650}))
        self.assertIsNone(window(2700,decision={'action':'continue'}))

    def test_cited_source_directory_preserves_children(self):
        src=self.workspace/'src'
        src.mkdir()
        (src/'player.py').write_text('play()')
        saved=evidence.capture(self.job,self.workspace,['src'])
        self.assertEqual((Path(saved['bundle'])/'src/player.py').read_text(),'play()')

    def test_missing_published_file_survives_with_its_original_provenance(self):
        score = self.workspace / 'score.txt'
        score.write_text('78 -> 0')
        publish = self.workspace / self.scratch / 'publish.json'
        publish.write_text(json.dumps({'finding': 'zero dropped attacks', 'files': ['score.txt']}))
        evidence.checkpoint(self.job, self.runner, self.metadata)
        score.unlink()
        result = {'structured': '[result](score.txt) [outside](../private)'}
        index = evidence.collect_attempt(self.job, self.runner, self.metadata, result=result)
        saved = index['targets']['score.txt']
        self.assertEqual(saved['provenance'], 'earlier worker publication')
        self.assertEqual(Path(saved['link']).read_text(), '78 -> 0')
        self.assertEqual(list(index['unresolved']), ['../private'])

    def test_failed_rival_admission_returns_the_reservation(self):
        from unittest import mock
        import build_worker
        owner = self.job / 'owner'
        owner.mkdir()
        (owner / 'source.py').write_text('value = 1\n')
        jobs = self.job / 'jobs'
        with mock.patch.object(build_worker, 'jobs_root', return_value=jobs), \
             mock.patch.object(build_worker.build_storage, 'configuration', return_value=None), \
             mock.patch.object(build_worker.runner, 'start') as provider:
            def admit(directory, **request):
                if directory.parent.name == 'unlaunched':
                    raise ValueError('fixture preflight failure')
                (directory / 'launch.json').write_text(json.dumps({
                    'token_allowance': request['token_allowance'],
                    'timeout_seconds': request['timeout_seconds'], 'created_at': 1}))
            provider.side_effect = admit
            primary = build_worker.start({'id':'primary','workspace':str(owner),'objective':'test',
                                          'scope':['source.py']}, None)
            args = {'id':primary['id'], 'attempt':1, 'new_id':'unlaunched', 'target':'decisive test'}
            with self.assertRaisesRegex(ValueError, 'fixture preflight'):
                build_worker.control('race',args)
            with self.assertRaisesRegex(ValueError, 'returned its reservation'):
                build_worker.control('push', {'id':'unlaunched','target':'reuse'})
            self.assertEqual(steering.read(jobs / 'primary/runner/race-budget.json')['state'], 'available')
            args['new_id'] = 'admitted'
            child = build_worker.control('race',args)
            self.assertEqual(child['budget_parent_attempt'], 1)
            self.assertEqual(build_worker.control('race',args)['id'], 'admitted')
            self.assertEqual(provider.call_count, 3)

    def test_next_attempt_can_read_and_edit_prior_measurement_without_changing_archive(self):
        score = self.workspace / 'report.txt'
        score.write_bytes(b'four configurations: 0,0,0,0')
        saved = evidence.capture(self.job, self.workspace, ['report.txt'])
        saved['finding'] = 'no dropped attacks'
        next_area = self.workspace / 'next'
        next_area.mkdir()
        carried = evidence.carry_publication(saved, next_area)
        copy = self.workspace / carried['directory'] / 'report.txt'
        self.assertEqual(copy.read_bytes(), score.read_bytes())
        copy.write_text('next experiment')
        evidence.verify(saved)

    def test_half_token_budget_and_funded_rival_decision(self):
        launch = {'created_at':100,'timeout_seconds':3600,'token_allowance':1000}
        state = (launch, {'elapsed_seconds':310}, {'commands':10}, None, None, 'running', False)
        self.assertEqual(steering.decision_window(*state, charged=499), 'first')
        self.assertEqual(steering.decision_window(*state, charged=500), 'half')
        self.assertIsNone(steering.decision_window(*state, charged=800, race={'state':'rival'}))
