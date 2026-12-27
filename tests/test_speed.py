"""速度和首字时间测试：只用临时的假记录。运行：python3 tests/test_speed.py"""
import json, os, sys, tempfile, time, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import antigravity as G, antigravity_usage as U, speed as V
from test_antigravity_usage import f, gen

T0 = int(time.time())


class Speed(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root = Path(t.name); self.lines, self.total = [], [0, 0, 0]
        for p in (mock.patch.object(G, "DATA", self.root), mock.patch.dict(V._cache, clear=True)): p.start(); self.addCleanup(p.stop)
        self.add(0, "session_meta", id="s", timestamp=self.ts(0)); self.add(0, "turn_context", model="m1")

    def ts(self, at): return datetime.fromtimestamp(T0 + at, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    def add(self, at, kind, what=None, **p): self.lines.append(json.dumps({"timestamp": self.ts(at), "type": kind, "payload": {**({"type": what} if what else {}), **p}}))
    def user(self, at): self.add(at, "response_item", "message", role="user", content="SECRET")
    def item(self, at, start, what="AgentMessage"): self.add(at, "event_msg", "item_completed", item={"type": what}, started_at_ms=int((T0 + start) * 1000)); self.add(at, "response_item", "message", role="assistant")
    def record(self, at, out): self.add(at, "token_usage_record", usage={"output_tokens": out})
    def count(self, at, out, inp=1000, cached=600):
        self.total = [a + b for a, b in zip(self.total, (inp, cached, out))]
        k = V.FIELDS; self.add(at, "event_msg", "token_count", info={"total_token_usage": dict(zip(k, self.total)), "last_token_usage": dict(zip(k, (inp, cached, out)))})
    def calls(self):
        p = self.root / "rollout-1.jsonl"; p.write_text("\n".join(self.lines) + "\n"); out, failed = V.codex([str(p)], 0); self.assertEqual(failed, 0)
        return [(c["output"], c["wait"] and round(c["wait"], 2), c["spent"] and round(c["spent"], 2)) for c in out]

    def test_simple(self):
        self.user(1); self.item(13, 3); self.record(13, 500); self.count(13.1, 500); self.assertEqual(self.calls(), [(500, 2, 10)])

    def test_tool_time_excluded(self):
        self.user(1); self.item(4, 3, "Reasoning"); self.add(5, "response_item", "function_call"); self.record(5, 300); self.add(65, "response_item", "function_call_output"); self.count(65.1, 300)
        self.item(70, 68); self.record(70, 200); self.count(70.1, 200); self.assertEqual(self.calls(), [(300, 2, 2), (200, 3, 2)])

    def test_parallel_output_does_not_move_start(self):
        self.user(1); self.item(4, 3, "Reasoning"); self.add(5, "response_item", "function_call_output"); self.record(8, 300); self.count(8, 300); self.assertEqual(self.calls(), [(300, 2, 5)])

    def test_unknown_stays_unknown(self):
        self.user(1); self.count(5, 300)                                                          # 旧版没有结束记录
        self.user(6); self.add(8, "response_item", "function_call"); self.record(8, 20); self.count(8, 20)   # 没有首字
        self.user(9); self.item(12, 10); self.record(12, 77); self.count(12, 78); self.assertEqual(self.calls(), [(300, None, None), (20, None, None), (78, None, None)])  # 对不上

    def test_aborted_request_not_carried_over(self):
        self.user(1); self.item(4, 3); self.add(5, "event_msg", "turn_aborted"); self.add(100, "event_msg", "task_started"); self.user(100); self.item(104, 101); self.record(104, 300); self.count(104, 300); self.assertEqual(self.calls(), [(300, 1, 3)])

    def test_repeated_count_ignored(self):
        self.user(1); self.item(4, 3); self.record(4, 300); self.count(4, 300); self.lines.append(self.lines[-1]); self.assertEqual(self.calls(), [(300, 2, 1)])

    def test_same_totals_as_usage_page(self):
        import server
        self.lines[0] = json.dumps({"timestamp": self.ts(0), "type": "session_meta", "payload": {"id": "s", "timestamp": self.ts(10), "subagent_history_start_ordinal": 0}})
        self.user(1); self.count(5, 300); self.user(11); self.count(15, 40); self.total = [0, 0, 0]; self.count(20, 60); p = self.root / "rollout-1.jsonl"; self.assertEqual([c[0] for c in self.calls()], [40, 60])
        d = [sum(x) for x in zip(*server.scan_usage(str(p))["days"].values())]; out, _ = V.codex([str(p)], 0); self.assertEqual(d, [sum(c[k] for c in out) for k in ("input", "cached", "output")] + [len(out)])

    def test_file_reread_only_when_changed(self):
        self.user(1); self.item(4, 3); self.record(4, 300); self.count(4, 300); self.calls()
        with mock.patch.object(V, "codex_file", side_effect=AssertionError): V.codex([str(self.root / "rollout-1.jsonl")], 0)
        self.user(5); self.item(9, 6); self.record(9, 400); self.count(9, 400); self.assertEqual(len(self.calls()), 2)

    def test_summary(self):
        c = lambda out, wait, spent: {"at": 1, "input": 10, "cached": 5, "output": out, "wait": wait, "spent": spent}
        s = V.summary("codex", [c(1000, 1, 10), c(200, 9, 10), c(199, 2, .5), c(500, None, None)]); self.assertEqual((s["speed"], s["samples"], s["wait"], s["requests"], s["input"]), (60, 2, 2, 4, 40))
        self.assertEqual(V.summary("antigravity", [c(150, 1, 1)])["speed"], 150); self.assertIsNone(V.summary("codex", [c(10, None, None)])["speed"]); self.assertIsNone(V.summary("codex", [])["wait"])

    def test_antigravity_uses_recorded_times(self):
        import sqlite3
        d = self.root / "antigravity/conversations"; d.mkdir(parents=True); c = sqlite3.connect(d / "a.db"); now = int(time.time())
        c.execute("create table steps(idx, metadata)"); c.execute("create table gen_metadata(idx, data)"); c.execute("insert into steps values(0,?)", (f(1, f(1, now)),))
        chat = f(1, b"SECRET") + f(4, f(2, 100) + f(3, 300)) + f(11, f(1, 1) + f(2, 500000000)) + f(12, f(1, 2)) + f(21, "某模型".encode()); c.execute("insert into gen_metadata values(0,?)", (f(1, chat) + f(2, b"\0"),)); c.commit(); c.close()
        r = V.report([], 1); self.assertNotIn("SECRET", json.dumps(r)); a = r["apps"][1]; self.assertEqual((a["speed"], a["wait"], r["recent"][0]["model"], r["recent"][0]["speed"]), (150, 1.5, "某模型", 150)); self.assertEqual(r["apps"][0]["requests"], 0)


if __name__ == "__main__":
    unittest.main()
