#!/usr/bin/env python3
"""File-mailbox adapter for the research-lab / campaign `command` executor contract.

Lets ANY worker that can read and write files answer evaluation requests: a Claude Desktop worker session,
Antigravity, ChatGPT, an OpenCode run, or a human. This adapter automates nothing on the worker side.

  runner (lab/campaign)  --stdin JSON-->  mailbox_worker.py  --writes-->  <mailbox>/pending/<id>.json
  worker (any runtime)   reads pending/<id>.json, writes <mailbox>/done/<id>.json (one JSON object)
  mailbox_worker.py      --stdout JSON-->  runner

Executor config (admin-owned, absolute paths):
  {"type":"command","argv":["/usr/bin/python3","/ABS/ops/worker-adapters/mailbox_worker.py","--mailbox","/ABS/mailbox"],
   "cwd":"/ABS/mailbox","timeout_seconds":600}
Set the executor timeout_seconds a bit above --wait (default 540 s). The adapter exits non-zero on timeout, so the
runner records a failed iteration that an operator must reconcile; nothing is retried silently.
The worker must return: scenario_id, answer, evidence, limitations, decisions, requires_human_approval.
"""
import argparse, json, os, sys, time, uuid
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--mailbox', required=True)
    ap.add_argument('--wait', type=int, default=540)
    ap.add_argument('--poll', type=float, default=2.0)
    a = ap.parse_args(argv)
    box = Path(a.mailbox).resolve()
    pending, done = box / 'pending', box / 'done'
    pending.mkdir(parents=True, exist_ok=True)
    done.mkdir(parents=True, exist_ok=True)
    request = json.load(sys.stdin)
    rid = uuid.uuid4().hex
    reply = done / (rid + '.json')
    tmp = pending / (rid + '.tmp')
    tmp.write_text(json.dumps({'request_id': rid, 'respond_to': str(reply), **request}, indent=2))
    os.replace(tmp, pending / (rid + '.json'))  # atomic: a worker never sees a half-written request
    deadline = time.monotonic() + a.wait
    while time.monotonic() < deadline:
        if reply.exists():
            try:
                out = json.loads(reply.read_text())
            except ValueError:  # worker still writing: retry
                time.sleep(a.poll)
                continue
            if not isinstance(out, dict):
                print('worker reply must be a JSON object', file=sys.stderr)
                return 3
            (pending / (rid + '.json')).unlink(missing_ok=True)
            json.dump(out, sys.stdout)
            return 0
        time.sleep(a.poll)
    print(f'no worker reply for {rid} within {a.wait}s (request left in pending/)', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
