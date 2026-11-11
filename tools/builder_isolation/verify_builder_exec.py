#!/usr/bin/env python3
"""Tests for builder_exec.py (AQ-005 prototype). Run: python3 -I tools/builder_isolation/verify_builder_exec.py

Part A (pure Python) runs anywhere. Part B (confined exec) needs bubblewrap + `systemd-run --user`
and is skipped otherwise. Prints no secret values; the canary is random and only checked for absence.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import builder_exec as be  # noqa: E402


def _can_confine():
    if not (shutil.which("bwrap") and shutil.which("systemd-run")):
        return False
    try:
        d = tempfile.mkdtemp()
        r = be.tool_exec(d, ["/usr/bin/true"], 10)
        shutil.rmtree(d, ignore_errors=True)
        return r["exit"] == 0
    except Exception:
        return False


CAN_CONFINE = _can_confine()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "ws")
        os.mkdir(self.root)
        self.outside = os.path.join(self.tmp, "outside.txt")
        self.canary = "CANARY-" + secrets.token_hex(8)
        with open(self.outside, "w") as f:
            f.write(self.canary)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class PartA(Base):
    def test_write_read_roundtrip_and_hash(self):
        r = be.tool_write(self.root, "a/index.html", "<h1>hi</h1>")
        self.assertEqual(len(r["sha256"]), 64)
        self.assertEqual(be.tool_read(self.root, "a/index.html")["content"], "<h1>hi</h1>")
        self.assertEqual(be.tool_list(self.root)["files"][0]["sha256"], r["sha256"])

    def test_bad_paths_refused(self):
        for bad in ["../x.html", "/etc/passwd", "a/../../x.html", ".hidden.html", "a/.b/c.html", "a\\b.html",
                    "", "a//b.html", "x\x00.html", "a/b/c/d/e/f.html", "bad.exe", "noext", "a:b.html"]:
            with self.assertRaises(be.Refused, msg=repr(bad)):
                be.tool_write(self.root, bad, "x")
        for bad in ["../outside.txt", "/etc/passwd", "..", "a/../outside.txt"]:
            with self.assertRaises(be.Refused, msg=repr(bad)):
                be.tool_read(self.root, bad)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "x.html")))

    def test_symlink_file_refused_read_and_write(self):
        os.symlink(self.outside, os.path.join(self.root, "link.txt"))
        with self.assertRaises(be.Refused):
            be.tool_read(self.root, "link.txt")
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "link.txt", "overwrite")
        self.assertEqual(open(self.outside).read(), self.canary)

    def test_symlink_dir_refused(self):
        os.symlink(self.tmp, os.path.join(self.root, "d"))
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "d/pwn.txt", "x")
        with self.assertRaises(be.Refused):
            be.tool_read(self.root, "d/outside.txt")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "pwn.txt")))

    def test_list_skips_symlinks_hidden_and_non_regular(self):
        be.tool_write(self.root, "ok.txt", "ok")
        os.symlink(self.outside, os.path.join(self.root, "l.txt"))
        with open(os.path.join(self.root, ".secret"), "w") as f:
            f.write("x")
        os.mkfifo(os.path.join(self.root, "f.txt"))
        names = [x["path"] for x in be.tool_list(self.root)["files"]]
        self.assertEqual(names, ["ok.txt"])

    def test_limits(self):
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "big.txt", "x" * (be.MAX_FILE + 1))
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "bin.txt", "a\0b")
        for i in range(be.MAX_FILES):
            be.tool_write(self.root, "f%d.txt" % i, "x")
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "one_more.txt", "x")
        be.tool_write(self.root, "f0.txt", "overwrite ok")

    def test_read_rejects_binary_and_non_utf8(self):
        with open(os.path.join(self.root, "b.txt"), "wb") as f:
            f.write(b"\xff\xfe")
        with self.assertRaises(be.Refused):
            be.tool_read(self.root, "b.txt")

    def test_exec_argument_validation(self):
        for bad in [None, [], "ls", [1], [""], ["a\0b"], ["x"] * 65]:
            with self.assertRaises(be.Refused, msg=repr(bad)):
                be.tool_exec(self.root, bad)
        for bad in [0, 61, "5", True, None]:
            with self.assertRaises(be.Refused, msg=repr(bad)):
                be.tool_exec(self.root, ["true"], bad)

    def test_protocol(self):
        p = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "builder_exec.py"), self.root],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "builder_write", "arguments": {"path": "p.html", "content": "<p>"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "builder_read", "arguments": {"path": "../outside.txt"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "builder_list", "arguments": "x"}},
            {"jsonrpc": "2.0", "id": 7, "method": "bogus"},
        ]
        data = "\n".join(json.dumps(m) for m in msgs) + "\nnot json\n[1]\n"
        out, _ = p.communicate(data, timeout=30)
        rs = [json.loads(x) for x in out.splitlines()]
        by = {r["id"]: r for r in rs if r["id"] is not None}
        self.assertEqual(by[1]["result"]["serverInfo"]["name"], "builder-exec-prototype")
        self.assertEqual(sorted(t["name"] for t in by[2]["result"]["tools"]),
                         ["builder_exec", "builder_list", "builder_read", "builder_write"])
        self.assertFalse(by[3]["result"]["isError"])
        self.assertTrue(by[4]["result"]["isError"])
        self.assertTrue(by[5]["result"]["isError"])
        self.assertTrue(by[6]["result"]["isError"])
        self.assertEqual(by[7]["error"]["code"], -32601)
        self.assertEqual(len(rs), 7 + 2)  # 7 requests with ids + parse error + invalid request; notification silent
        self.assertNotIn(self.canary, out)

    def test_bad_workspace_args(self):
        for args in ([], [self.tmp + "/nonexistent"], [self.root, "extra"]):
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "builder_exec.py")] + args,
                               stdin=subprocess.DEVNULL, capture_output=True)
            self.assertEqual(r.returncode, 2)
        link = os.path.join(self.tmp, "wslink")
        os.symlink(self.root, link)
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "builder_exec.py"), link],
                           stdin=subprocess.DEVNULL, capture_output=True)
        self.assertEqual(r.returncode, 2)


@unittest.skipUnless(CAN_CONFINE, "needs bubblewrap + systemd-run --user")
class PartB(Base):
    def run_py(self, code, timeout=30):
        return be.tool_exec(self.root, ["/usr/bin/python3", "-c", code], timeout)

    def test_env_and_host_files_invisible(self):
        os.environ["AQ005_CANARY_TOKEN"] = self.canary
        try:
            r = be.tool_exec(self.root, ["/usr/bin/env"])
            self.assertEqual(r["exit"], 0)
            self.assertNotIn(self.canary, r["stdout"])
            self.assertNotIn("AQ005_CANARY_TOKEN", r["stdout"])
            for name in ("TOKEN", "SECRET", "PASSWORD", "GH_", "AWS_"):
                self.assertNotIn(name, r["stdout"].upper())
            r = be.tool_exec(self.root, ["/usr/bin/cat", self.outside])
            self.assertNotEqual(r["exit"], 0)
            self.assertNotIn(self.canary, r["stdout"] + r["stderr"])
            r = self.run_py("import os;print(os.path.exists('/home'),os.path.exists('/opt'),os.path.exists('/root'),"
                            "os.path.exists('/etc/passwd'),os.path.exists('/run'),len([x for x in os.listdir('/proc') if x.isdigit()])<10)")
            self.assertEqual(r["stdout"].strip(), "False False False False False True")
        finally:
            del os.environ["AQ005_CANARY_TOKEN"]

    def test_no_network(self):
        r = self.run_py("import socket,sys\ntry:\n s=socket.create_connection(('127.0.0.1',22),2);print('CONNECTED')\n"
                        "except Exception as e:\n print('blocked')\n"
                        "try:\n s=socket.create_connection(('1.1.1.1',443),2);print('CONNECTED')\nexcept Exception as e:\n print('blocked')")
        self.assertEqual(r["stdout"].split(), ["blocked", "blocked"])

    def test_only_workspace_writable(self):
        r = self.run_py("import os\nok=[]\nfor p in ('/usr/x','/etc/x','/proc/x','/work/x.txt','/tmp/x'):\n"
                        " try:\n  open(p,'w').write('1');ok.append(p)\n except Exception: pass\nprint(ok)")
        self.assertEqual(r["stdout"].strip(), "['/work/x.txt', '/tmp/x']")
        self.assertTrue(os.path.exists(os.path.join(self.root, "x.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "..", "x")))

    def test_exec_planted_symlink_cannot_escape_via_tools(self):
        # inside the sandbox the Builder can create symlinks (even to host paths); tools must refuse them
        self.run_py("import os;os.symlink('%s','/work/pwn.txt');os.symlink('/','/work/rootlink')" % self.outside)
        with self.assertRaises(be.Refused):
            be.tool_read(self.root, "pwn.txt")
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "rootlink/tmp/x.txt", "x")
        self.assertEqual([x["path"] for x in be.tool_list(self.root)["files"]], [])
        self.assertEqual(open(self.outside).read(), self.canary)

    def test_exec_planted_hardlink_not_possible_to_host(self):
        r = self.run_py("import os\ntry:\n os.link('/usr/bin/env','/work/h.txt');print('LINKED')\nexcept Exception:\n print('refused')")
        self.assertEqual(r["stdout"].strip(), "refused")

    def test_timeout_and_bounded_output(self):
        r = be.tool_exec(self.root, ["/usr/bin/sleep", "30"], 2)
        self.assertNotEqual(r["exit"], 0)
        r = self.run_py("print('x'*500000)")
        self.assertTrue(r["truncated"])
        self.assertLessEqual(len(r["stdout"]), be.MAX_OUT)

    def test_process_bomb_bounded(self):
        r = self.run_py("import os\nn=0\nfor _ in range(3000):\n try:\n  if os.fork()==0:\n   import time;time.sleep(5);os._exit(0)\n  n+=1\n except OSError: break\nprint(n<=400)", 20)
        self.assertEqual(r["stdout"].strip().splitlines()[-1] if r["stdout"].strip() else "", "True")

    def test_workspace_survives_for_revision(self):
        be.tool_write(self.root, "index.html", "<h1>v1</h1>")
        self.run_py("p='/work/index.html';s=open(p).read().replace('v1','v2');open(p,'w').write(s)")
        self.assertEqual(be.tool_read(self.root, "index.html")["content"], "<h1>v2</h1>")


if __name__ == "__main__":
    unittest.main(verbosity=2)
