"""费用测试。期望值按官方价格手算。运行：python3 tests/test_costs.py"""
import json, os, sqlite3, sys, tempfile, unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, claude_usage as K, ccswitch as X, costs as C, server as V, speed as P, stats as T

DAY = "2026-12-26"


def one(model, use, long=False, own={}, day=DAY, app="codex"): return C.report([(app, day, model, long, "项目", use)], [day], own)


class Costs(unittest.TestCase):
    def test_each_part_has_its_own_price(self):
        # 100 万输入，其中 70 万命中、10 万写入，另有 5 万输出；gpt-6.2-sol：2 / 0.1 / 2.5 / 10
        r = one("gpt-6.2-sol", [1_000_000, 700_000, 100_000, 50_000, 3]); t = r["total"]
        for got, want in zip(t["parts"], (.4, .07, .25, .5)): self.assertAlmostEqual(got, want)
        self.assertAlmostEqual(t["cost"], 1.22); self.assertEqual((t["tokens"], t["requests"]), ([200_000, 700_000, 100_000, 50_000], 3))
        self.assertAlmostEqual(t["saved"], .7 * 1.9 - .1 * .5)
        self.assertAlmostEqual(r["days"][0]["cost"], 1.22); self.assertAlmostEqual(r["projects"][0]["cost"], 1.22)

    def test_long_context_price(self):
        r = one("gpt-6.2-sol", [1_000_000, 0, 0, 100_000, 2], True)["total"]; self.assertAlmostEqual(r["cost"], 4 + 1.5); self.assertAlmostEqual(r["extra"], 5.5 - 3); self.assertEqual(r["long"], 2)
        r = one("gpt-5.4-mini", [1_000_000, 0, 0, 0, 1], True)["total"]; self.assertAlmostEqual(r["cost"], .75); self.assertEqual(r["long"], 0)

    def test_one_hour_cache_writes(self):
        # 100 万写入，其中 80 万是 1 小时档：.2 × 5 + .8 × 8
        t = one("claude-opus-5-6", [1_000_000, 0, 1_000_000, 0, 1, 800_000])["total"]; self.assertAlmostEqual(t["parts"][2], 7.4); self.assertAlmostEqual(t["cost"], 7.4); self.assertAlmostEqual(t["saved"], 4 - 7.4)
        self.assertEqual(one("claude-opus-5-6", [10, 0, 10, 0, 1, 10])["models"][0]["hourPrice"], 8)
        r = one("claude-opus-5-6", [1_000_000, 0, 1_000_000, 0, 1, 800_000], own={"claude-opus-5-6": [1, 1, 3, 1]}); self.assertAlmostEqual(r["total"]["cost"], 3); self.assertIsNone(r["models"][0]["hourPrice"])

    def test_haiku_long_and_fast(self):
        t = one("claude-haiku-5-5", [1_000_000, 0, 1_000_000, 0, 1, 1_000_000], True)["total"]; self.assertAlmostEqual(t["cost"], 1); self.assertAlmostEqual(t["extra"], .8)
        self.assertEqual((C.limit("claude-haiku-5-5-20261001"), C.limit("claude-opus-5-6"), C.limit("gpt-6.2-sol")), (100_000, 272_000, 272_000))
        t = one("claude-opus-5-6", [1_000_000, 0, 0, 0, 1], True)["total"]; self.assertAlmostEqual(t["cost"], 4); self.assertEqual(t["long"], 0)
        self.assertAlmostEqual(one("claude-opus-5-6-fast", [1_000_000, 0, 0, 1_000_000, 1])["total"]["cost"], 48)

    def test_dated_price(self):
        self.assertAlmostEqual(one("gemini-3.8-flash", [10**6, 0, 0, 0, 1], day="2026-12-31")["total"]["cost"], .75)
        self.assertAlmostEqual(one("gemini-3.8-flash", [10**6, 0, 0, 0, 1], day="2027-01-01")["total"]["cost"], 1.5)

    def test_unknown_model_is_listed_not_guessed(self):
        r = one("codex-auto-review", [5, 1, 0, 2, 1]); self.assertEqual((r["total"]["cost"], r["total"]["requests"], r["days"][0]["tokens"], r["models"][0]["price"]), (0, 1, 7, None))
        self.assertEqual(r["models"][0]["tokens"], [4, 1, 0, 2])

    def test_names(self):
        for a, b in (("Claude Opus 4.6 (Thinking)", "claude-opus-4-6"), ("claude-opus-4-6-thinking", "claude-opus-4-6"), ("Claude Opus 5.5 (Medium)", "claude-opus-5-5"), ("Gemini Hydrogen (High)", "gemini-4-hydrogen"),
                     ("Gemini 4 Carbon (Medium)", "gemini-4-carbon"), ("Gemini 3.8 Flash (High)", "gemini-3.8-flash"), ("gpt-6.2-sol", "gpt-6.2-sol"), ("claude-haiku-4-5-20251001", "claude-haiku-4-5"), ("claude-opus-5-6[1m]", "claude-opus-5-6"), ("claude-haiku-4-5-20251001-fast", "claude-haiku-4-5-fast"), ("", "未知")): self.assertEqual(C.canonical(a), b)

    def test_impossible_numbers_never_go_negative(self): self.assertTrue(all(p >= 0 for p in one("gpt-5.5", [10, 50, 50, 1, 1])["total"]["parts"]))

    def test_own_price(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, "STORE", Path(d) / "s"):
            self.assertEqual(C.custom(), {}); C.set_price("codex-auto-review", [1, 0, 1, 2]); r = one("codex-auto-review", [10**6, 0, 0, 0, 1], True, C.custom())
            self.assertAlmostEqual(r["total"]["cost"], 1); self.assertTrue(r["models"][0]["custom"]); self.assertEqual(r["total"]["long"], 0)
            for bad in ([1, 2, 3], [1, 2, 3, -1], [1, 2, 3, "4"], [1, 2, 3, float("nan")], [True] * 4, "x"):
                with self.assertRaises(A.AccountError): C.set_price("m", bad)
            with self.assertRaises(A.AccountError): C.set_price("", [1] * 4)
            C.set_price("codex-auto-review", None); self.assertEqual(C.custom(), {})
            C.custom_file().write_text('{"a": 1}')
            with self.assertRaises(A.AccountError): C.set_price("b", [1] * 4)
            self.assertEqual(C.custom_file().read_text(), '{"a": 1}')

    def test_scan_separates_long_calls_and_cache_writes(self):
        use = lambda i, c, w, o: {"input_tokens": i, "cached_input_tokens": c, "cache_write_input_tokens": w, "output_tokens": o}
        rows = [{"type": "session_meta", "payload": {"id": "a", "cwd": "/x"}}, {"type": "turn_context", "timestamp": "2026-12-26T03:59:00Z", "payload": {"model": "gpt-6.2-sol"}}]
        for total, last in ((use(1000, 200, 100, 10), use(1000, 200, 100, 10)), (use(1000, 200, 100, 10),) * 2, (use(301000, 200, 100, 30), use(300000, 0, 0, 20)), (use(50, 0, 5, 1), use(50, 0, 5, 1))):
            rows.append({"timestamp": "2026-12-26T04:00:00Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": total, "last_token_usage": last}}})
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.jsonl"; f.write_text("\n".join(map(json.dumps, rows)) + "\n"); r = V.scan_usage(str(f)); got = P.codex_file(str(f))
        self.assertEqual([(c["model"], c["input"], c["cached"], c["write"], c["output"], c["long"]) for c in got], [("gpt-6.2-sol", 1000, 200, 100, 10, False), ("gpt-6.2-sol", 300000, 0, 0, 20, True), ("gpt-6.2-sol", 50, 0, 5, 1, False)])
        self.assertEqual([sum(x) for x in zip(*r["days"].values())], [301050, 200, 31, 3])

    def test_claude_code_calls_are_counted_once(self):
        def line(i, inp, hit, w, out, hour=0, model="claude-opus-5-6", **x):
            u = {"input_tokens": inp, "cache_read_input_tokens": hit, "cache_creation_input_tokens": w, "output_tokens": out, "cache_creation": {"ephemeral_1h_input_tokens": hour}, **x}
            return json.dumps({"type": "assistant", "cwd": "/x/我的项目", "timestamp": "2026-12-26T12:00:00.000Z", "message": {"id": i, "model": model, "usage": u, "content": "秘密"}})
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=d):
            self.assertEqual(K.calls(0), ([], 0, None))
            p = Path(d) / "projects/a"; (p / "s/subagents").mkdir(parents=True)
            text = [json.dumps({"type": "user", "cwd": "/x/我的项目", "message": {"content": '"assistant" "usage"'}}), line("m1", 0, 0, 0, 0), line("m1", 2, 100, 50, 7, 50), line("m1", 2, 100, 50, 9, 50), line("m2", 1, 0, 0, 1, speed="fast"),
                    line("m3", 0, 0, 0, 0, model="<synthetic>"), '{"type":"assistant","message":{"usage"']
            (p / "one.jsonl").write_text("\n".join(text)); (p / "copy.jsonl").write_text(text[3] + "\n")
            (p / "s/subagents/x.jsonl").write_text(line("m4", 200_000, 0, 0, 1, model="claude-haiku-5-5") + "\n")
            got, failed, first = K.calls(0); self.assertEqual((failed, first), (0, "2026-12-26")); self.assertNotIn("秘密", str(got))
            self.assertEqual(sorted((r["model"], r["project"], *(r[k] for k in ("input", "cached", "write", "output", "hour"))) for r in got), [("claude-haiku-5-5", "我的项目", 200_000, 0, 0, 1, 0), ("claude-opus-5-6", "我的项目", 152, 100, 50, 9, 50), ("claude-opus-5-6-fast", "我的项目", 1, 0, 0, 1, 0)])
            with (p / "one.jsonl").open("w") as f: f.write(line("m9", 5, 0, 0, 1) + "\n")
            self.assertEqual(len(K.calls(0)[0]), 3); self.assertEqual(K.calls(9e9)[0], [])

    def test_claude_code_timing(self):
        z = lambda n: "2026-12-26T12:00:%06.3fZ" % n
        def line(at, i="m", block=0, think=None, ref="q"): return json.dumps({"type": "assistant", "timestamp": z(at), "requestRef": ref, "apiBlockIndex": block, **({"thinkingDurationMs": think} if think else {}), "message": {"id": i, "model": "claude-opus-5-6", "usage": {"input_tokens": 1, "output_tokens": 800}}})
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.jsonl"; f.write_text("\n".join([json.dumps({"type": "api-request", "id": "q", "timestamp": z(1)}), line(5, think=2000), line(11, block=1), line(20, "n", block=1, think=2000), line(30, "o", ref="没有")]))
            got = K.read(f)[0]; self.assertEqual([round(x, 3) for x in got["m"][7:]], [2, 8]); self.assertEqual((got["n"][7:], got["o"][7:]), ([None, None],) * 2)

    def test_fast_mode_and_other_tools(self):
        self.assertAlmostEqual(one("gpt-6.3-astra-fast", [10**6, 0, 0, 0, 1])["total"]["cost"], 16); self.assertAlmostEqual(one("gpt-5.5-fast", [10**6, 0, 0, 0, 1])["total"]["cost"], 12.5)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, "HOME", Path(d)), mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=d):
            self.assertEqual(X.collect(0), ([], [], {}, 0)); p = Path(d) / ".cc-switch/cc-switch.db"; p.parent.mkdir(); p.write_text("坏的" * 99); self.assertEqual(X.collect(0)[3], 1); p.unlink()
            now = datetime(2026, 12, 26, 3, 30); db = sqlite3.connect(p)
            db.execute("CREATE TABLE proxy_request_logs (created_at, app_type, model, input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens, input_token_semantics, first_token_ms, duration_ms, latency_ms, total_cost_usd)")
            db.execute("CREATE TABLE usage_daily_rollups (date, app_type, model, input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens, input_token_semantics, request_count, total_cost_usd)")
            db.execute("CREATE TABLE model_pricing (model_id, input_cost_per_million, cache_read_cost_per_million, cache_creation_cost_per_million, output_cost_per_million)"); db.execute("INSERT INTO model_pricing VALUES ('deepseek-x', '1', '0.1', '0', '2')")
            t = now.replace(hour=1).timestamp()
            for a, model, sem in (("dsh", "deepseek-x", 2), ("codex", "gpt-5.5", 1), ("claude", "claude-opus-5-6", 2), ("gemini", "神秘", 1)): db.execute("INSERT INTO proxy_request_logs VALUES (?,?,?,1000000,500000,1000000,0,?,1000,NULL,6000,'4.2')", (t, a, model, sem))
            db.execute("INSERT INTO usage_daily_rollups VALUES ('2026-12-20','dsh','deepseek-x',1000000,0,0,0,2,7,'0')"); db.commit(); db.close()
            with mock.patch.object(T.W, "collect", return_value=([], 0)), mock.patch.object(T.S, "project_namer", return_value=lambda *a: ("p",)), mock.patch.object(C, "custom", return_value={}):
                r = T.report([], "1", now=now); self.assertEqual((r["apps"], len(r["days"]), r["failed"]), ({"dsh": 1, "gemini": 1}, 4, 0)); self.assertAlmostEqual(r["total"]["cost"], 4.2); self.assertAlmostEqual(r["days"][1]["cost"], 4.2); self.assertAlmostEqual(r["total"]["parts"][3], 2)
                m = r["models"][0]; self.assertEqual((m["model"], m["tokens"], m["speed"], m["wait"]), ("deepseek-x", [10**6, 10**6, 0, 500000], None, 1.0)); self.assertEqual(r["options"], {"DeepSeek": ["deepseek-x"], "其他": ["神秘"]})
                self.assertEqual((r["logCount"], len(r["logs"]), r["total"]["requests"]), (2, 2, 2)); r = T.report([], "7", "dsh", page="99", now=now); self.assertEqual((r["total"]["requests"], r["merged"], r["page"], r["days"][0]["requests"]), (8, 7, 0, 7))
                self.assertEqual(T.report([], "1", provider="DeepSeek", now=now)["total"]["requests"], 1); self.assertEqual(T.report([], "1", model="神秘", now=now)["total"]["cost"], 0); y = T.report([], "0", now=now); self.assertEqual((len(y["days"]), y["total"]["requests"]), (24, 0))


if __name__ == "__main__":
    unittest.main()
