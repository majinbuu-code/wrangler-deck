"""Antigravity 只读测试：用临时的假数据库和假 agy，不碰真实数据。运行：python3 tests/test_antigravity.py"""
import json, os, sqlite3, stat, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, antigravity as G

ID = lambda n: f"00000000-0000-0000-0000-{n:012d}"
USAGE = {"command": {"data": {"groups": [{"name": "Gemini Models", "buckets": [{"window": "weekly", "remaining_fraction": .87, "reset_time": "2027-01-01T07:45:52Z"}, {"window": "5h", "remaining_fraction": 1}]}, {"name": "新的一组", "buckets": [{"name": "Monthly", "remaining_fraction": 1.2, "reset_time": None}]}]}}}


class Antigravity(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root = Path(t.name); G._cache.clear()
        p = mock.patch.object(G, "DATA", self.root); p.start(); self.addCleanup(p.stop)

    def db(self, folder):
        d = self.root / folder; d.mkdir(exist_ok=True); c = sqlite3.connect(d / "conversation_summaries.db"); self.addCleanup(c.close)
        c.execute("pragma journal_mode=wal")
        c.execute("create table conversation_summaries(conversation_id, title, preview, step_count, last_modified_time, workspace_uris, parent_conversation_id)")
        c.execute("create table conversations_fts(conversation_id, chunk_index, user_body, agent_body, user_step_byte_offsets, agent_step_byte_offsets)")
        return c

    def add(self, c, n, title="", preview="", steps=3, at="2026-12-01 10:00:00+00:00", ws="", parent=""):
        c.execute("insert into conversation_summaries values(?,?,?,?,?,?,?)", (ID(n), title, preview, steps, at, ws, parent)); c.commit()

    def chunk(self, c, n, i, u, a, uo, ao):
        c.execute("insert into conversations_fts values(?,?,?,?,?,?)", (ID(n), i, u, a, json.dumps(uo).encode() if uo is not None else None, json.dumps(ao).encode() if ao is not None else None)); c.commit()

    def agy(self, status=0, usage=json.dumps(USAGE), code=0):
        f = self.root / "agy"; log = self.root / "calls"
        f.write_text(f"#!/bin/sh\necho \"$*\" >> '{log}'\nif [ $1 = login ]; then echo 'Signed in as someone@gmail.com (Google OAuth).'; exit {status}; fi\ncat <<'X'\n{usage}\nX\nexit {code}\n"); f.chmod(0o700)
        p = mock.patch.dict(os.environ, TOOLBOX_AGY=str(f)); p.start(); self.addCleanup(p.stop)
        return lambda: log.read_text().splitlines()

    def test_grouping(self):
        cli, desk = self.db("antigravity-cli"), self.db("antigravity")
        self.add(cli, 1, "甲", ws=json.dumps(["file:///w/%E9%A1%B9%E7%9B%AE"])); self.add(desk, 1, "重复"); self.add(desk, 2, preview="第一行\n 第二行", at="2026-12-02 10:00:00+00:00")
        self.add(desk, 3, "子", parent=ID(2)); self.add(desk, 4, steps=0); self.add(desk, 5, "坏", at="?", ws="{bad"); self.add(cli, 6, "家", ws=json.dumps(["file://" + str(A.HOME)]))
        r = G.sessions(); got = {g["project"]: [(s["title"], s["source"]) for s in g["sessions"]] for g in r["groups"]}
        self.assertEqual(got, {"项目": [("甲", "命令行")], "用户文件夹": [("家", "命令行")], "未归类": [("第一行 第二行", "桌面版"), ("坏", "桌面版")]})
        self.assertEqual(r["children"], 1); self.assertEqual(r["groups"][0]["project"], "未归类", "最近聊过的排最前")

    def test_messages_in_order(self):
        c = self.db("antigravity"); self.add(c, 1, "x")
        self.chunk(c, 1, -1, "", "", None, None)
        self.chunk(c, 1, 1, "再问", "答完", [[10, 0]], [[11, 0]])
        self.chunk(c, 1, 0, "你好吗\n好", "一二\n三", [[0, 0], [4, 10]], [[1, 0], [2, 7], [3, 7]])
        d = G.session(ID(1)); self.assertEqual([(m["who"], m["text"]) for m in d["messages"]], [("user", "你好吗"), ("ai", "一二\n\n三"), ("user", "好"), ("user", "再问"), ("ai", "答完")])
        self.assertEqual((d["count"], d["warnings"]), (5, []))

    def test_missing_text(self):
        c = self.db("antigravity"); self.add(c, 1, "x"); self.add(c, 2, "y"); self.chunk(c, 2, 0, "a", "b", None, None); c.execute("update conversations_fts set user_step_byte_offsets='{'"); c.commit()
        self.assertTrue(G.session(ID(1))["warnings"]); self.assertTrue(G.session(ID(2))["warnings"])
        for bad in ("", None, "../x", ID(9)):
            with self.assertRaises(LookupError): G.session(bad)

    def test_closed_app_and_no_writes(self):
        c = self.db("antigravity"); self.add(c, 1, "x"); c.close(); d = self.root / "antigravity"
        before = {f.name: f.read_bytes() for f in d.iterdir()}; self.assertEqual(list(before), ["conversation_summaries.db"])
        d.chmod(stat.S_IRUSR | stat.S_IXUSR); self.addCleanup(d.chmod, 0o700)
        self.assertEqual(G.sessions()["groups"][0]["sessions"][0]["title"], "x"); self.assertEqual({f.name: f.read_bytes() for f in d.iterdir()}, before)

    def test_not_installed(self):
        with self.assertRaises(LookupError): G.sessions()

    def test_quota(self):
        calls = self.agy(); a = G.account(); text = json.dumps(a, ensure_ascii=False)
        self.assertNotIn("someone@", text); self.assertIn("@gmail.com", text)
        self.assertEqual([g["name"] for g in a["groups"]], ["Gemini 模型", "新的一组"])
        self.assertEqual([(l["label"], l["used"], bool(l["resets"])) for g in a["groups"] for l in g["limits"]], [("5 小时", 0, False), ("7 天", 13, True), ("Monthly", 0, False)])
        G.account(); self.assertEqual(calls(), ["login --status", "usage --json"], "一分钟内不重复查询"); G.account(True); self.assertEqual(len(calls()), 4)

    def test_quota_problems(self):
        calls = self.agy(status=1); self.assertEqual(G.account(), {"signedIn": False}); self.assertEqual(calls(), ["login --status"])
        for kw in (dict(code=1), dict(usage="oops"), dict(usage='{"command":{}}'), dict(usage='{"command":{"data":{"groups":[]}}}')):
            self.agy(**kw)
            with self.assertRaises(A.AccountError): G.account()
        self.assertEqual(G._cache, {}, "失败的结果不缓存")


if __name__ == "__main__":
    unittest.main()
