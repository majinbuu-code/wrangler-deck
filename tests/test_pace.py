"""额度节奏测试：用编的数字，不读真实记录。运行：python3 tests/test_pace.py"""
import json, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import pace as T, server as V

NOW = 1_800_000_000
START = NOW - 7200                  # 5 小时周期走了 2 小时
END = START + 5 * 3600


def at(minutes, used, reset=END): return (START + minutes * 60, used, reset)
def out(points, used, now=NOW, reset=END, minutes=300):
    f = T.forecast(points, used, reset, minutes, now)
    return f and f["out"]


class Pace(unittest.TestCase):
    def test_steady_speed(self):
        pts = [at(m, m // 3) for m in range(0, 121, 3)]         # 每小时 20%，到重置刚好用不完
        self.assertEqual(out(pts, 40), 0); f = T.forecast(pts, 40, END, 300, NOW); self.assertEqual(f["elapsed"], 40.0)

    def test_burst_is_seen_early(self):
        pts = [at(m, 5) for m in range(10, 90)] + [at(90 + m, 5 + m) for m in range(31)]        # 最近半小时用了 30%
        self.assertAlmostEqual(out(pts, 35), NOW + 65 * 60, delta=130)

    def test_idle_means_enough(self): self.assertEqual(out([at(10, 60)], 60), 0)

    def test_too_early_or_too_little(self):
        self.assertIsNone(out([at(3, 9)], 9, START + 300)); self.assertIsNone(out([at(60, 4)], 4)); self.assertIsNone(out([], 50)); self.assertIsNone(out([at(5, 100)], 100))

    def test_not_running(self):
        self.assertIsNone(T.forecast([], 0, 0, 300, NOW)); self.assertIsNone(T.forecast([at(1, 9)], 9, NOW - 1, 300, NOW)); self.assertIsNone(T.forecast([], None, END, 300, NOW))

    def test_account_joined_midway(self):
        self.assertIsNone(out([at(118, 40)], 40), "刚换过来，之前用掉的 40% 不能当成刚用的")
        self.assertEqual(out([at(60, 40), at(119, 42)], 42), 0); self.assertAlmostEqual(out([at(60, 40), at(119, 70)], 70), NOW + 1800, delta=60)

    def test_other_cycle_and_order(self):
        old = [(START - 9000, 90, START - 100)]
        self.assertEqual(out(old + [at(60, 6), at(10, 5), at(119, 7)], 7), 0); self.assertEqual(T.highest(old + [at(1, 81), at(2, 79)], 79, END + 60), 81); self.assertEqual(T.highest([], 7, END), 7); self.assertEqual(T.highest([at(1, 9)], 0, 0), 0)

    def test_week(self):
        end = NOW + 4 * 86400; pts = [(NOW - h * 3600, 60 - h, end) for h in range(0, 49)]      # 一天 24%
        self.assertAlmostEqual(out(pts, 60, reset=end, minutes=10080), NOW + 40 / 24 * 86400, delta=4000); self.assertIsNone(out([(NOW - 60, 9, NOW + 6.9 * 86400)], 9, reset=NOW + 6.9 * 86400, minutes=10080))

    def test_words(self):
        day = datetime(2026, 12, 27, 1, 46).timestamp()
        self.assertEqual([T.words(None, 300), T.words(0, 300), T.words(day, 300), T.words(day, 10080)], ["", "照现在的速度，够用到重置", "照现在的速度，约 01:46 用完", "照现在的速度，约 12-27 用完"])


class Server(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.dir = Path(t.name)

    def write(self, name, rows):
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        lines = [{"timestamp": iso(START), "type": "session_meta", "payload": {"id": name, "timestamp": iso(START)}}]
        for t, limits in rows: lines.append({"timestamp": iso(t), "type": "event_msg", "payload": {"type": "token_count", "info": None, "rate_limits": limits}})
        f = self.dir / f"rollout-{name}.jsonl"; f.write_text("\n".join(json.dumps(x) for x in lines)); return str(f)

    def lim(self, used, reset=END): return {"limit_id": "codex", "primary": {"used_percent": used, "window_minutes": 300, "resets_at": reset}, "secondary": None}

    def live(self, *files):
        got = {f: V.scan_usage(f) for f in files}
        with mock.patch.object(V, "usage_files", lambda: got), mock.patch.object(V.time, "time", lambda: NOW): return V.live_limits(None)

    def test_empty_record_is_ignored(self):
        f = self.write("a", [(NOW - 60, self.lim(30)), (NOW - 30, {"limit_id": "premium", "primary": None, "secondary": None, "credits": {}})])
        self.assertEqual([x["used"] for x in self.live(f)["limits"]], [30])

    def test_sessions_are_combined(self):
        a = self.write("a", [(START + m * 60, self.lim(m // 2)) for m in range(2, 119, 2)]); b = self.write("b", [(NOW - 5, self.lim(57))]); r = V.scan_usage(a)
        self.assertEqual(len(r["points"]), 59); x = self.live(a, b)["limits"][0]
        self.assertEqual((x["used"], x["soon"], x["until"], x["elapsed"]), (59, True, END, 40.0)); self.assertIn("用完", x["hint"])

    def test_repeated_values_stored_once(self):
        self.assertEqual(len(V.scan_usage(self.write("a", [(NOW - 90 + i, self.lim(5)) for i in range(50)]))["points"]), 1)

    def test_after_reset(self):
        x = self.live(self.write("a", [(START - 9000, self.lim(88, NOW - 10))]))["limits"][0]; self.assertEqual((x["used"], x["expired"], x["hint"], x["elapsed"]), (0, True, "", None))

    def test_saved_account_has_no_forecast(self):
        with mock.patch.object(V.time, "time", lambda: NOW): x = V.show_limits({"at": "2026-12-26T08:00:00Z", **self.lim(60)})["limits"][0]
        self.assertEqual((x["hint"], x["elapsed"], x["soon"]), ("", None, False))


if __name__ == "__main__": unittest.main()
