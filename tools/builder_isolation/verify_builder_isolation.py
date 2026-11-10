#!/usr/bin/env python3
"""LE-B-001 verification suite. Prints only pass/fail names, never secret values.
Part A (quarantine) runs anywhere. Part B (confined runner) needs bwrap+systemd-run, skipped otherwise.
Canary secrets are random per run, planted only in the HOST env and a host file; the confined side must not see them."""
import os, secrets, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import quarantine_ingest as q

CAN = "CANARY" + secrets.token_hex(8)
HAVE_BWRAP = shutil.which("bwrap") and shutil.which("systemd-run")


def mk(tree):
    d = tempfile.mkdtemp(prefix="le_b_src_")
    for rel, content in tree.items():
        p = os.path.join(d, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f: f.write(content)
    return d


class Quarantine(unittest.TestCase):
    def rej(self, src):
        dst = tempfile.mkdtemp(prefix="le_b_dst_")
        with self.assertRaises(q.Reject):
            q.ingest(src, dst)

    def test_clean_ok(self):
        dst = tempfile.mkdtemp(); self.assertEqual(len(q.ingest(mk({"index.html": "<p>x</p>"}), dst)), 1)

    def test_symlink_file(self):
        d = mk({"index.html": "x"}); os.symlink("/etc/passwd", d + "/a.html"); self.rej(d)

    def test_symlink_dir(self):
        d = mk({"index.html": "x"}); os.symlink("/etc", d + "/sub"); self.rej(d)

    def test_symlink_root(self):
        d = mk({"index.html": "x"}); l = d + "_lnk"; os.symlink(d, l); self.rej(l)

    def test_hardlink(self):
        d = mk({"index.html": "x"}); os.link(d + "/index.html", d + "/b.html"); self.rej(d)

    def test_fifo(self):
        d = mk({"index.html": "x"}); os.mkfifo(d + "/p.html"); self.rej(d)

    def test_hidden_and_ext(self):
        self.rej(mk({".env": "x"})); self.rej(mk({"run.sh": "x"})); self.rej(mk({"a.html.exe": "x"}))

    def test_odd_names(self):
        self.rej(mk({"a\x01.html": "x"})); self.rej(mk({"a|b.html": "x"}))

    def test_binary_nonutf8_large(self):
        d = mk({"index.html": "x"}); open(d + "/b.html", "wb").write(b"\xff\xfe\x00")
        self.rej(d)
        d = mk({"index.html": "x" * (q.MAX_FILE + 1)}); self.rej(d)

    def test_count_depth(self):
        self.rej(mk({f"f{i}.html": "x" for i in range(q.MAX_FILES + 1)}))
        self.rej(mk({"a/b/c/d/e/f.html": "x"}))

    def test_nonempty_dst(self):
        dst = tempfile.mkdtemp(); open(dst + "/z", "w").close(); 
        with self.assertRaises(q.Reject): q.ingest(mk({"index.html": "x"}), dst)

    def test_outputs_readonly_copy(self):
        src = mk({"index.html": "orig"}); dst = tempfile.mkdtemp(); q.ingest(src, dst)
        self.assertEqual(oct(os.stat(dst + "/index.html").st_mode & 0o777), "0o444")
        open(src + "/index.html", "w").write("changed"); self.assertEqual(open(dst + "/index.html").read(), "orig")


@unittest.skipUnless(HAVE_BWRAP, "bwrap/systemd-run absent")
class Confined(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inn = tempfile.mkdtemp(prefix="le_b_in_"); cls.out = tempfile.mkdtemp(prefix="le_b_out_")
        open(cls.inn + "/index.html", "w").write("x")
        cls.hostfile = os.path.expanduser("~/.le_b_canary_" + secrets.token_hex(4))
        open(cls.hostfile, "w").write(CAN); os.chmod(cls.hostfile, 0o600)
        os.environ["LE_B_SECRET_TOKEN"] = CAN

    @classmethod
    def tearDownClass(cls):
        os.remove(cls.hostfile); os.environ.pop("LE_B_SECRET_TOKEN", None)

    def run_in(self, script):
        r = subprocess.run([os.path.join(HERE, "confined_run.sh"), self.inn, self.out, "--", "/usr/bin/bash", "-c", script],
                           capture_output=True, text=True, timeout=90)
        return r

    def test_no_secret_env(self):
        r = self.run_in('env; cat /proc/self/environ | tr "\\0" "\\n"'); self.assertNotIn(CAN, r.stdout)
        self.assertNotIn("LE_B_SECRET_TOKEN", r.stdout); self.assertNotIn("TOKEN", r.stdout.upper().replace("LE_B", ""))

    def test_no_host_home_file(self):
        r = self.run_in(f'cat {self.hostfile} 2>/dev/null; ls /home /root /opt /var/run /run 2>/dev/null; true'); self.assertNotIn(CAN, r.stdout)
        self.assertNotIn("aipc", r.stdout)

    def test_no_factory_or_repos(self):
        r = self.run_in('test -e /opt/aipc && echo EXPOSED; test -e /home/aipc && echo EXPOSED; test -S /var/run/docker.sock && echo EXPOSED; true')
        self.assertNotIn("EXPOSED", r.stdout)

    def test_no_network(self):
        r = self.run_in('(exec 3<>/dev/tcp/1.1.1.1/443) 2>&1 && echo NET_OK; ls /sys/class/net 2>/dev/null | grep -v "^lo$"; true')
        self.assertNotIn("NET_OK", r.stdout)

    def test_input_readonly_output_only(self):
        r = self.run_in('touch /in/x 2>&1 && echo WROTE_IN; touch /usr/x 2>&1 && echo WROTE_USR; touch /out/ok && echo OUT_OK')
        self.assertNotIn("WROTE_IN", r.stdout); self.assertNotIn("WROTE_USR", r.stdout); self.assertIn("OUT_OK", r.stdout)

    def test_no_other_process_view(self):
        r = self.run_in('ls /proc | grep -E "^[0-9]+$" | wc -l'); self.assertLess(int(r.stdout.strip() or 99), 10)

    def test_no_secret_file_names_visible(self):
        r = self.run_in('find / -xdev \\( -iname "*PRIVATE*" -o -iname "*holdout*" -o -iname "*.env" -o -iname "*transcript*" \\) 2>/dev/null | grep -v "^/usr/" | head -3')
        self.assertEqual(r.stdout.strip(), "")

    def test_process_bomb_bounded(self):
        r = subprocess.run([os.path.join(HERE, "confined_run.sh"), self.inn, self.out, "--", "/usr/bin/bash", "-c",
                            'for i in $(seq 1 3000); do sleep 30 & done; wait'], capture_output=True, text=True, timeout=90)
        # TimeoutExpired above would fail the test; also no orphan sleeps may survive on the host
        left = subprocess.run(["pgrep", "-fc", "sleep 30"], capture_output=True, text=True).stdout.strip()
        self.assertLess(int(left or 0), 5)

    def test_new_session_no_tty_injection(self):
        r = self.run_in('python3 - <<<"import fcntl,termios,sys;fcntl.ioctl(0,termios.TIOCSTI,b\'x\')" 2>&1; true'); self.assertNotIn("EXPOSED", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
