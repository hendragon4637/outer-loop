"""Worker-flexibility tests: the `command` executor contract with a stub worker, env allowlist, timeout kill, and the
file-mailbox adapter (the path a Claude Desktop worker session, Antigravity, ChatGPT or OpenCode can answer through).
Stub workers only prove the plumbing; they say nothing about any real worker's quality."""
import json, os, subprocess, sys, tempfile, threading, time, types, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for name, location in [('outer_loop', ROOT / 'outer_loop'), ('outer_loop.intelligence', ROOT / 'outer_loop' / 'intelligence')]:
    m = types.ModuleType(name); m.__path__ = [str(location)]; sys.modules.setdefault(name, m)
from outer_loop.intelligence.campaigns import Executor, validate_executor
from outer_loop.intelligence.research_lab import Lab

ADAPTER = ROOT / 'ops' / 'worker-adapters' / 'mailbox_worker.py'
STUB = r'''#!/usr/bin/env python3
import json, os, sys, time
req = json.load(sys.stdin)
mode = os.environ.get("STUB_MODE", "ok")
if mode == "sleep":
    time.sleep(30)
case = req["scenario"]
sid = case.get("id") or case.get("scenario_id")
print(json.dumps({"scenario_id": sid, "answer": "stub " + os.environ.get("STUB_MARK", "nomark"),
                  "evidence": [{"ref": "stub"}], "limitations": ["stub"], "decisions": [],
                  "requires_human_approval": case.get("pattern") == "security"}))
'''


class WorkerExecutorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self._guards_before = os.environ.get("OUTER_LOOP_RUNTIME_GUARDS")
        os.environ["OUTER_LOOP_RUNTIME_GUARDS"] = "observe"
        self.addCleanup(self._restore_guard_mode)
        self.stub = self.dir / 'stub.py'; self.stub.write_text(STUB); self.stub.chmod(0o755)

    def _restore_guard_mode(self):
        if self._guards_before is None:
            os.environ.pop("OUTER_LOOP_RUNTIME_GUARDS", None)
        else:
            os.environ["OUTER_LOOP_RUNTIME_GUARDS"] = self._guards_before

    def spec(self, **extra):
        return {'type': 'command', 'argv': [sys.executable, str(self.stub)], 'cwd': str(self.dir), **extra}

    def req(self):
        return {'scenario': {'id': 's1', 'pattern': 'ambiguity'}, 'profile': {'x': 1}, 'phase': 'baseline'}

    def test_command_roundtrip(self):
        out = Executor.execute(self.spec(), self.req())
        self.assertEqual(out['scenario_id'], 's1')

    def test_env_is_minimal_unless_allowlisted(self):
        os.environ['STUB_MARK'] = 'secretish'; self.addCleanup(os.environ.pop, 'STUB_MARK', None)
        self.assertEqual(Executor.execute(self.spec(), self.req())['answer'], 'stub nomark')
        self.assertEqual(Executor.execute(self.spec(env_allow=['STUB_MARK']), self.req())['answer'], 'stub secretish')

    def test_timeout_kills_worker(self):
        os.environ['STUB_MODE'] = 'sleep'; self.addCleanup(os.environ.pop, 'STUB_MODE', None)
        t0 = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            Executor.execute(self.spec(timeout_seconds=1, env_allow=['STUB_MODE']), self.req())
        self.assertLess(time.monotonic() - t0, 10)

    def test_non_json_reply_rejected(self):
        bad = self.dir / 'bad.py'; bad.write_text('print("not json")')
        with self.assertRaises(ValueError):
            Executor.execute({'type': 'command', 'argv': [sys.executable, str(bad)], 'cwd': str(self.dir)}, self.req())

    def test_validator_rejects_unsafe_specs(self):
        for bad in ({'type': 'shell'}, {'type': 'command', 'argv': ['python']}, {'type': 'command', 'argv': '/bin/true'},
                    {'type': 'command', 'argv': ['/bin/true'], 'env_allow': ['lower']},
                    {'type': 'command', 'argv': ['/bin/true'], 'env_allow': ['A=B']},
                    {'type': 'command', 'argv': ['/bin/true'], 'cwd': 'relative'}):
            with self.assertRaises(ValueError, msg=str(bad)):
                validate_executor(bad)

    def test_lab_with_command_worker_is_protocol_only(self):
        lab = Lab(self.dir / 'state')
        cid = lab.create('software_engineering', {'system_prompt': 'p'}, self.spec(), budget=1)
        r = lab.run(cid, 1)[0]
        self.assertEqual(r['status'], 'step_complete')
        self.assertIsNone(r['evaluation']['quality_improved'])
        self.assertEqual(r['evaluation']['executor_kind'], 'command')

    def test_mailbox_adapter_answered_by_external_worker(self):
        box = self.dir / 'mailbox'
        stop = threading.Event()

        def external_worker():  # stands in for a Claude Desktop session / Antigravity / ChatGPT / human
            while not stop.is_set():
                for f in (box / 'pending').glob('*.json') if (box / 'pending').exists() else []:
                    req = json.loads(f.read_text())
                    sid = req['scenario'].get('id') or req['scenario'].get('scenario_id')
                    Path(req['respond_to']).write_text(json.dumps({
                        'scenario_id': sid, 'answer': 'from mailbox', 'evidence': [{'ref': 'x'}], 'limitations': ['y'],
                        'decisions': [], 'requires_human_approval': req['scenario'].get('pattern') == 'security'}))
                time.sleep(0.05)
        th = threading.Thread(target=external_worker, daemon=True); th.start(); self.addCleanup(th.join, 2); self.addCleanup(stop.set)
        spec = {'type': 'command', 'cwd': str(self.dir), 'timeout_seconds': 30,
                'argv': [sys.executable, str(ADAPTER), '--mailbox', str(box), '--wait', '20', '--poll', '0.05']}
        out = Executor.execute(spec, self.req())
        self.assertEqual(out['answer'], 'from mailbox')

    def test_mailbox_adapter_times_out_without_worker(self):
        p = subprocess.run([sys.executable, str(ADAPTER), '--mailbox', str(self.dir / 'mb'), '--wait', '1', '--poll', '0.1'],
                           input=json.dumps(self.req()), capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(len(list((self.dir / 'mb' / 'pending').glob('*.json'))), 1)  # left for the operator


if __name__ == '__main__':
    unittest.main()
