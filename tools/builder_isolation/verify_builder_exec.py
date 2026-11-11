#!/usr/bin/env python3
"""Tests for builder_exec.py (AQ-005 prototype). Run: python3 -I tools/builder_isolation/verify_builder_exec.py

Part A (pure Python) runs anywhere (set AQ005_REQUIRE_CONFINEMENT=1 to make a missing sandbox fail). Part B (confined exec) needs bubblewrap + `systemd-run --user`
and is skipped otherwise. Prints no secret values; the canary is random and only checked for absence.
"""
import base64
import json
import os
import struct
import zlib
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


def make_png(w=4, h=4):
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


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
                         ["builder_exec", "builder_list", "builder_read", "builder_view_image", "builder_write"])
        self.assertFalse(by[3]["result"]["isError"])
        self.assertTrue(by[4]["result"]["isError"])
        self.assertTrue(by[5]["result"]["isError"])
        self.assertTrue(by[6]["result"]["isError"])
        self.assertEqual(by[7]["error"]["code"], -32601)
        self.assertEqual(len(rs), 7 + 2)  # 7 requests with ids + parse error + invalid request; notification silent
        self.assertNotIn(self.canary, out)

    def test_lone_surrogates_refused_not_crash(self):
        for fn, args in [(be.tool_write, ("a.txt", "\ud800")), (be.tool_write, ("a\ud800.txt", "x")),
                         (be.tool_read, ("a\ud800.txt",)), (be.tool_exec, (["x\ud800"],))]:
            with self.assertRaises(be.Refused):
                fn(self.root, *args)

    def _serve(self, payload):
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "builder_exec.py"), self.root],
                           input=payload, capture_output=True, timeout=60)
        return p.returncode, [json.loads(x) for x in p.stdout.decode().splitlines()]

    def test_server_survives_malformed_requests(self):
        good = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "tools/list"}).encode() + b"\n"
        bad = [b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":[1]}\n',
               b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"builder_write","arguments":{"path":"a.txt","content":"\\ud800"}}}\n',
               b'{"jsonrpc":"2.0","id":{"x":1},"method":"tools/list"}\n',
               b'{"jsonrpc":"2.0","id":3,"method":5}\n',
               b"[" * 100000 + b"\n",
               b"\xff\xfe\x00garbage\n",
               b'{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"builder_exec","arguments":{"argv":["x\\ud800"]}}}\n',
               b"x" * (be.MAX_LINE + 5000) + b"\n"]
        rc, rs = self._serve(b"".join(bad) + good)
        self.assertEqual(rc, 0)
        self.assertEqual(rs[-1]["id"], 99)  # still alive and answering after every bad input
        self.assertEqual(len(rs[-1]["result"]["tools"]), 5)

    def test_list_edge_cases(self):
        be.tool_write(self.root, "ok.txt", "ok")
        big = os.path.join(self.root, "big.txt")
        with open(big, "wb") as f:
            f.write(b"a" * (be.MAX_FILE + 10))
        unread = os.path.join(self.root, "noperm.txt")
        with open(unread, "w") as f:
            f.write("x")
        os.chmod(unread, 0)
        entries = {x["path"]: x for x in be.tool_list(self.root)["files"]}
        self.assertEqual(entries["ok.txt"]["sha256"], be.tool_write(self.root, "ok.txt", "ok")["sha256"])
        self.assertTrue(entries["big.txt"]["oversize"])
        self.assertNotIn("sha256", entries["big.txt"])
        if os.geteuid() != 0:
            self.assertNotIn("noperm.txt", entries)
        for i in range(be.MAX_LIST + 20):
            with open(os.path.join(self.root, "m%d.txt" % i), "w") as f:
                f.write("x")
        r = be.tool_list(self.root)
        self.assertLessEqual(len(r["files"]), be.MAX_LIST)
        self.assertTrue(r["truncated"])

    def test_quota_blocks_write_and_exec(self):
        for i in range(be.EXEC_MAX_ENTRIES + 5):
            os.mkdir(os.path.join(self.root, "d%d" % i))
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "a.txt", "x")
        with self.assertRaises(be.Refused):
            be.tool_exec(self.root, ["/usr/bin/true"])

    def test_tmp_write_collision_and_no_leftovers(self):
        open(os.path.join(self.root, "a.txt.tmp-write"), "w").close()
        be.tool_write(self.root, "a.txt", "x")
        be.tool_write(self.root, "a.txt", "y")
        self.assertEqual([n for n in os.listdir(self.root) if n.startswith(".tmp-")], [])
        self.assertEqual(be.tool_read(self.root, "a.txt")["content"], "y")

    def test_view_image_returns_image_block_and_hash(self):
        png = make_png()
        with open(os.path.join(self.root, "shot.png"), "wb") as f:
            f.write(png)
        r = be.handle(self.root, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "builder_view_image", "arguments": {"path": "shot.png"}}})
        blocks = r["result"]["content"]
        self.assertFalse(r["result"]["isError"])
        self.assertEqual(blocks[0]["type"], "image")
        self.assertEqual(blocks[0]["mimeType"], "image/png")
        self.assertEqual(base64.b64decode(blocks[0]["data"]), png)
        self.assertEqual(json.loads(blocks[1]["text"])["sha256"], __import__("hashlib").sha256(png).hexdigest())

    def test_view_image_refusals(self):
        w = lambda n, b: open(os.path.join(self.root, n), "wb").write(b)
        w("fake.png", b"<html>not a png</html>")
        w("big.png", make_png() + b"0" * (be.MAX_IMAGE + 1))
        w("note.txt", b"hello")
        os.symlink(self.outside, os.path.join(self.root, "link.png"))
        for bad in ["fake.png", "big.png", "note.txt", "link.png", "missing.png", "../x.png", ".h.png"]:
            r = be.handle(self.root, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "builder_view_image", "arguments": {"path": bad}}})
            self.assertTrue(r["result"]["isError"], bad)
            self.assertNotIn("image", [b["type"] for b in r["result"]["content"]], bad)

    def test_ping_and_protocol_negotiation(self):
        self.assertEqual(be.handle(self.root, {"jsonrpc": "2.0", "id": 1, "method": "ping"})["result"], {})
        for want, got in [("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"), ("1999-01-01", "2025-06-18")]:
            r = be.handle(self.root, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                      "params": {"protocolVersion": want}})
            self.assertEqual(r["result"]["protocolVersion"], got)

    def test_real_mcp_sdk_client(self):
        try:
            import asyncio
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("mcp SDK not installed (pip install mcp in a venv to run this test)")
        png = make_png()
        with open(os.path.join(self.root, "shot.png"), "wb") as f:
            f.write(png)

        async def go():
            params = StdioServerParameters(command=sys.executable, args=["-I", os.path.join(HERE, "builder_exec.py"), self.root])
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as sess:
                    await sess.initialize()
                    names = sorted(t.name for t in (await sess.list_tools()).tools)
                    wr = await sess.call_tool("builder_write", {"path": "i.html", "content": "<p>x</p>"})
                    bad = await sess.call_tool("builder_read", {"path": "../x"})
                    img = await sess.call_tool("builder_view_image", {"path": "shot.png"})
                    await sess.send_ping()
                    return names, wr, bad, img
        names, wr, bad, img = asyncio.run(go())
        self.assertEqual(names, ["builder_exec", "builder_list", "builder_read", "builder_view_image", "builder_write"])
        self.assertFalse(wr.is_error)
        self.assertTrue(bad.is_error)
        self.assertEqual(img.content[0].type, "image")
        self.assertEqual(base64.b64decode(img.content[0].data), png)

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


class RequireConfinement(unittest.TestCase):
    """With AQ005_REQUIRE_CONFINEMENT=1 (device/CI) a missing sandbox is a failure, not a silent skip."""

    @unittest.skipUnless(os.environ.get("AQ005_REQUIRE_CONFINEMENT") == "1", "not required here")
    def test_confinement_available(self):
        self.assertTrue(CAN_CONFINE, "bubblewrap + systemd-run --user unusable: Part B cannot run")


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

    def test_huge_output_not_buffered_and_capped(self):
        import resource
        before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        r = be.tool_exec(self.root, ["/usr/bin/yes"], 5)
        after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        self.assertTrue(r["truncated"])
        self.assertLessEqual(len(r["stdout"]), be.MAX_OUT)
        self.assertLess(after - before, 100 * 1024)  # KB: server heap grew < 100 MB

    def test_single_file_size_capped(self):
        r = self.run_py("f=open('/work/fill.bin','wb')\ntry:\n f.write(b'0'*(300*1024*1024));f.flush();print('WROTE')\nexcept Exception as e:\n print('capped')", 30)
        self.assertNotIn("WROTE", r["stdout"])
        self.assertLessEqual(os.path.getsize(os.path.join(self.root, "fill.bin")), be.EXEC_FSIZE)

    def test_inode_bomb_detected_and_blocks_further_work(self):
        r = self.run_py("import os\nfor i in range(%d): os.mkdir('/work/d%%d' %% i)" % (be.EXEC_MAX_ENTRIES + 50), 40)
        self.assertTrue(r["workspace_over_quota"])
        with self.assertRaises(be.Refused):
            be.tool_exec(self.root, ["/usr/bin/true"])
        with self.assertRaises(be.Refused):
            be.tool_write(self.root, "a.txt", "x")

    def test_tmp_is_size_limited(self):
        r = self.run_py("try:\n open('/tmp/big','wb').write(b'0'*(200*1024*1024));print('WROTE')\nexcept Exception:\n print('capped')", 30)
        self.assertNotIn("WROTE", r["stdout"])

    def test_workspace_survives_for_revision(self):
        be.tool_write(self.root, "index.html", "<h1>v1</h1>")
        self.run_py("p='/work/index.html';s=open(p).read().replace('v1','v2');open(p,'w').write(s)")
        self.assertEqual(be.tool_read(self.root, "index.html")["content"], "<h1>v2</h1>")


if __name__ == "__main__":
    unittest.main(verbosity=2)
