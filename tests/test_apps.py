"""自动退出和重开的测试：只操作测试自己启动的假应用。运行：python3 tests/test_apps.py"""
import subprocess, sys, tempfile, time, unittest
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import apps as P
from accounts import AccountError


class Restart(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.app = t.name + "/假 应用.app"; self.log = []
        for k, v in (("WAIT", 2), ("open_app", lambda a: self.log.append("打开"))):
            p = mock.patch.object(P, k, v); p.start(); self.addCleanup(p.stop)

    def start(self, path="Contents/MacOS/Main", script="while :; do sleep 0.1; done"):
        p = subprocess.Popen([f"{self.app}/{path}", "-c", script], executable="/bin/sh", stderr=subprocess.DEVNULL)
        import threading; threading.Thread(target=p.wait, daemon=True).start(); self.addCleanup(lambda: p.poll() is None and p.kill())
        end = time.time() + 3
        while not any(pid == p.pid for pid, _ in P.inside(self.app)) and time.time() < end: time.sleep(.02)
        self.assertIn(p.pid, [pid for pid, _ in P.inside(self.app)]); time.sleep(.1); return p

    def go(self, change=None, check=None, others=(), broken=lambda: False):
        def default(): self.log.append(("换", len(P.inside(self.app)))); return {"id": 1}
        return P.restart_around("t", self.app, "假应用", lambda: ["假应用"] * bool(P.inside(self.app)) + list(others), change or default, check, broken)

    def fails(self, text, **kw):
        with self.assertRaises(AccountError) as e: self.go(**kw)
        self.assertIn(text, str(e.exception)); self.assertEqual(P.steps, {})

    def test_quit_switch_open(self):
        self.start(); self.start("Contents/Resources/helper"); self.assertEqual(self.go(), {"id": 1, "opened": True}); self.assertEqual(self.log, [("换", 0), "打开"], "必须全部退出后才换")

    def test_not_running(self):
        self.go(); self.assertEqual(self.log, [("换", 0), "打开"])

    def test_check_fails_before_quitting(self):
        p = self.start()
        def bad(): raise AccountError("用不了")
        self.fails("用不了", check=bad); self.fails("请先关闭：终端", others=["终端"]); self.assertIsNone(p.poll()); self.assertEqual(self.log, [])

    def test_never_force_kills(self):
        p = self.start(script="trap '' TERM; while :; do sleep 0.1; done"); self.fails("没有完全退出"); self.assertIsNone(p.poll()); self.assertEqual(self.log, [])

    def test_failed_switch_reopens(self):
        def bad(): raise AccountError("已退回")
        self.start(); self.fails("已退回", change=bad); self.assertEqual(self.log, ["打开"]); self.log.clear()
        self.fails("已退回", change=bad); self.assertEqual(self.log, [], "原来没开就不打开"); self.start(); self.fails("已退回", change=bad, broken=lambda: True); self.assertEqual(self.log, [], "没能退回时不打开")

    def test_open_failure_is_reported(self):
        with mock.patch.object(P, "open_app", side_effect=OSError): self.assertEqual(self.go()["opened"], False)

    def test_one_at_a_time(self):
        with mock.patch.dict(P.steps, t="x"):
            with self.assertRaises(AccountError): self.go()


if __name__ == "__main__":
    unittest.main()
