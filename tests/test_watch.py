"""菜单栏额度和提醒测试：用假数据，不启动 agy。运行：python3 tests/test_watch.py"""
import sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, antigravity as G, watch as H


def lim(used, resets="12-26 05:05", label="5 小时"): return {"label": label, "used": used, "resets": resets}
def data(used, resets="12-26 05:05", email="a"):
    c = {"signedIn": True, "email": email, "limits": [lim(used, resets)], "limitsAt": "2026-12-26 00:06"}
    return {"apps": [H.row("codex", "Codex", c, [("", x) for x in c["limits"]], "")]}


class Watch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        p = mock.patch.object(A, "STORE", Path(t.name) / "s"); p.start(); self.addCleanup(p.stop); H._failed.clear()

    def titles(self, *a, **k): return [x["title"] for x in H.alerts(data(*a, **k))]

    def test_each_level_once(self):
        got = [self.titles(u) for u in (0, 79.9, 80, 85, 99.9, 100, 100)]
        self.assertEqual(got, [[], [], ["Codex 额度快用完了"], [], [], ["Codex 额度用完了"], []])

    def test_jump_to_full_sends_one(self):
        self.assertEqual(self.titles(100), ["Codex 额度用完了"]); self.assertEqual(self.titles(90), [])

    def test_again_after_reset(self):
        self.titles(90); self.assertEqual(self.titles(3), ["Codex 额度恢复了"]); self.assertEqual(self.titles(3), []); self.assertEqual(len(self.titles(85)), 1)

    def test_new_window_seen_only_when_high(self):
        self.titles(90); self.assertEqual(self.titles(90, "12-26 05:07"), []); self.assertEqual(len(self.titles(90, "12-26 10:05")), 1)

    def test_small_drop_is_not_recovery(self):
        self.titles(81); self.assertEqual([self.titles(u) for u in (79, 81, 79)], [[], [], []]); self.assertEqual(self.titles(2, "12-26 10:05"), ["Codex 额度恢复了"])

    def test_recovery_waits_for_the_other_limit(self):
        two = lambda a, b: {"apps": [H.row("codex", "Codex", {"signedIn": True, "email": "a"}, [("", lim(a)), ("", lim(b, "12-30 05:05", "7 天"))], "")]}
        H.alerts(two(100, 100)); self.assertEqual(H.alerts(two(0, 100)), [], "7 天的还没恢复，不能说可以用了"); got = H.alerts(two(0, 0)); self.assertEqual([x["body"] for x in got], ["7 天额度已经重置，可以继续用。"])

    def test_late_recovery_is_quiet(self):
        d = data(100); d["apps"][0]["limits"][0]["until"] = time.time() - H.LATE - 9; H.alerts(d); self.assertEqual(self.titles(0), [])

    def test_two_windows(self):
        g = {"signedIn": False}; main = {"signedIn": True, "email": "a", "limits": [lim(90)]}; w = lambda u, run=("ChatGPT",): {"name": "窗口 2", "account": {"email": "b"}, "running": list(run), "limits": [{**lim(u), "hint": "照现在的速度，约 01:50 用完"}]}
        with mock.patch.object(G, "account", lambda f, k: g):
            o = H.overview(lambda: main, lambda: w(85)); self.assertEqual([(a["id"], a["name"], a["bar"]) for a in o["apps"]], [("codex", "Codex", True), ("codex2", "Codex 窗口 2", True), ("antigravity", "Antigravity", True)])
            got = H.alerts(o); self.assertEqual([x["title"] for x in got], ["Codex 额度快用完了", "Codex 窗口 2 额度快用完了"]); self.assertIn("照现在的速度，约 01:50 用完。", got[1]["body"])
            self.assertEqual([x["title"] for x in H.alerts(H.overview(lambda: main, lambda: w(0)))], ["Codex 窗口 2 额度恢复了"])
            self.assertFalse(H.overview(lambda: main, lambda: w(0, ()))["apps"][1]["bar"], "没打开就不占菜单栏"); self.assertEqual(len(H.overview(lambda: main, lambda: {"name": "窗口 2", "account": None, "running": []})["apps"]), 2)
            self.assertEqual(len(H.overview(lambda: main, mock.Mock(side_effect=A.AccountError("x")))["apps"]), 2, "窗口 2 出错不影响主窗口")

    def test_account_switched_away_recovers(self):
        def full(email, until, used=100): d = data(used, email=email); d["apps"][0]["limits"][0]["until"] = until; return d
        soon = time.time() + 60; H.alerts(full("a", soon)); self.assertEqual(H.alerts(full("b", soon, 1), [{"email": "a"}]), [], "还没到时间")
        with mock.patch.object(H.time, "time", lambda: soon + 5):
            self.assertEqual([x["title"] for x in H.alerts(full("b", soon + 9999, 1), [{"email": "a"}])], ["a 的额度恢复了"]); self.assertEqual(H.alerts(full("b", soon + 9999, 1), [{"email": "a"}]), [])
        H.alerts(full("a", soon)); H.alerts(full("b", soon, 1), []); self.assertEqual(A.load_json(H.sent_file(), {}), {}, "已移除的账号不再记")

    def test_year_end(self):
        self.assertTrue(H.same_window("12-31 23:59", "01-01 00:01")); self.assertFalse(H.same_window("12-31 23:59", "01-01 05:00"))
        self.assertTrue(H.same_window("", "")); self.assertFalse(H.same_window("", "12-31 23:59")); self.assertTrue(H.same_window("02-29 10:00", "02-29 10:01"))

    def test_other_account_is_separate(self):
        self.titles(90); self.assertEqual(len(self.titles(90, email="b")), 1)

    def test_missing_data_keeps_record(self):
        self.titles(90); H.alerts({"apps": [H.row("codex", "Codex", {"signedIn": False}, [], "")]}); self.assertEqual(self.titles(90), [])

    def test_quiet_does_not_write(self):
        self.titles(10); self.assertFalse(H.sent_file().exists())

    def test_damaged_record(self):
        A.folder(); H.sent_file().write_text("[1"); self.assertEqual(len(self.titles(90)), 1)
        H.sent_file().write_text('{"codex|a||5 小时": 3}'); self.assertEqual(len(self.titles(90)), 1)

    def test_body_and_spare(self):
        saved = [{"email": "b", "limits": [lim(27.4), lim(10)]}, {"email": "c", "limits": [lim(50)]}, {"email": "d"}, {"email": "e", "broken": True, "limits": [lim(0)]}]
        self.assertEqual(H.alerts(data(82.6), saved)[0]["body"], "5 小时额度已用 82%，12-26 05:05 重置。b 上次记录还剩 73%，可以换过去。")
        self.assertEqual(H.spare([{"email": "c", "limits": [lim(95)]}]), "")

    def test_overview(self):
        g = {"signedIn": True, "email": "g", "at": "14:41", "groups": [{"name": "Gemini 模型", "limits": [lim(5), lim(16, label="7 天")]}]}
        with mock.patch.object(G, "account", lambda f, k: g):
            o = H.overview(lambda: {"signedIn": True, "email": "c"})
        self.assertEqual([(a["used"], a["note"]) for a in o["apps"]], [(None, "还没有额度记录"), (16, "查询于 14:41")])

    def test_failure_waits_before_retry(self):
        n = []
        def bad(f, k): n.append(1); raise A.AccountError("查询超时")
        with mock.patch.object(G, "account", bad):
            self.assertEqual(H.antigravity()["error"], "查询超时"); H.antigravity(); self.assertEqual(len(n), 1)
            H.antigravity(True); self.assertEqual(len(n), 2)
            H._failed["t"] -= 301; H.antigravity(); self.assertEqual(len(n), 3)


if __name__ == "__main__":
    unittest.main()
