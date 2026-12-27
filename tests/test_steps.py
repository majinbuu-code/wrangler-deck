"""会话步骤测试：用编的记录，不读真实会话。运行：python3 tests/test_steps.py"""
import json, os, stat, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, antigravity as G, apps as P, server as V, sessions as S, steps as D

TID, OLD = "01a00000-0000-7000-8000-000000000001", "01a00000-0000-7000-8000-000000000002"


def cmd(text, code=0, out="", kinds=("unknown",), id=None, status=None):
    return {"type": "CommandExecution", "id": id or text, "command": ["/bin/zsh", "-lc", text], "parsed_cmd": [{"type": k} for k in kinds], "status": status or ("failed" if code else "completed"), "aggregated_output": out, "exit_code": code}
def edit(changes, status="completed", id="e"): return {"type": "FileChange", "id": id, "changes": changes, "status": status, "stderr": "补丁对不上" if status == "failed" else ""}
def said(who, text): return {"type": "UserMessage" if who == "user" else "AgentMessage", "id": text, "content": [{"type": "text", "text": text}]}


class Step(unittest.TestCase):
    def test_commands(self):
        x = D.step(cmd("npm test", 1, "\x1b[31m好多行\n最后的错误")); self.assertEqual((x["kind"], x["failed"], x["note"]), ("cmd", True, "好多行\n最后的错误"))
        self.assertEqual(D.step(cmd("cat a", kinds=("read", "search")))["kind"], "look"); self.assertFalse(D.step(cmd("rg x", 1, "", ("search",)))["failed"], "没有搜到不算失败"); self.assertTrue(D.step(cmd("rg x", 2, "", ("search",)))["failed"])
        self.assertEqual(D.step(cmd("a\n\nb\nc\nd\ne"))["text"], "a\nb\nc\nd\n…"); self.assertEqual(len(D.step(cmd("长" * 900))["text"]), D.LINE + 1); self.assertEqual(D.step(cmd("x", 1))["note"], "退出码 1")
        self.assertIsNone(D.step(cmd("apply_patch <<EOF"))); self.assertTrue(D.step(cmd("apply_patch <<EOF", 1))["failed"]); self.assertEqual(D.step(cmd("rm x", None, status="declined"))["note"], "没有执行")

    def test_files(self):
        x = D.step(edit({"/p/a.py": {"type": "update", "unified_diff": "--- a\n+++ b\n@@\n-1\n+2\n+3\n"}, "/p/b.py": {"type": "add", "content": "1\n2\n"}, "/q/c": {"type": "delete", "content": "x"}, "/p/d": {"type": "update", "unified_diff": "", "move_path": "/p/e"}}), "/p")
        self.assertEqual([(f["name"], f["how"], f["add"], f["del"]) for f in x["files"]], [("a.py", "修改", 2, 1), ("b.py", "新建", 2, 0), ("/q/c", "删除", 0, 0), ("e", "改名", 0, 0)]); self.assertEqual(D.short(D.HOME + "/x", "/p"), "~/x")

    def test_others(self):
        tool = {"type": "McpToolCall", "server": "s", "tool": "t", "arguments": {"title": "看看"}, "status": "completed", "result": {"content": [{"text": "坏了"}], "isError": True}}
        self.assertEqual((D.step(tool)["text"], D.step(tool)["note"]), ("s · t：看看", "坏了")); self.assertTrue(D.step({**tool, "status": "failed", "result": None, "arguments": None})["failed"])
        self.assertEqual([D.step(x)["kind"] for x in ({"type": "WebSearch", "query": "q"}, {"type": "Extension", "kind": "web.search", "action": {"url": "u"}}, {"type": "Extension", "kind": "image_gen.generation"}, {"type": "ImageView", "path": "/a"}, {"type": "SubAgentActivity", "kind": "started"}, {"type": "ContextCompaction"}, {"type": "DynamicToolCall", "tool": "x"})], ["web", "web", "draw", "image", "agent", "compact", "tool"])
        self.assertEqual([D.step(x) for x in ({"type": "Reasoning"}, {"type": "Extension", "kind": "clock.sleep"}, {"type": "SubAgentActivity", "kind": "completed"}, {"type": "以后的新类型"}, {})], [None] * 5)

    def test_words(self):
        t = lambda secs=0, **k: D.words({"count": 0, "files": 0, "failed": 0, "stopped": False, "secs": secs, **k})
        self.assertEqual([t(9), t(9, count=2), t(260, count=12, files=3, failed=1), t(3700, count=1, stopped=True)], ["", "做了 2 步，用时 9 秒", "做了 12 步，改了 3 个文件，1 步没成功，用时 4 分 20 秒", "做了 1 步，中途停止，用时 1 小时 1 分"])
        self.assertEqual(D.total({"at": 0, "ask": "[看这个](https://x.y) 好", "steps": [], "ms": 0, "stopped": False})["ask"], "看这个 好")


class Whole(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.dir = Path(t.name); self.n = 0
        for p in (mock.patch.object(A, "STORE", self.dir / "s"), mock.patch.object(V, "rollouts", lambda: [str(f) for f in self.dir.glob("rollout-*")])): p.start(); self.addCleanup(p.stop)

    def write(self, tid, items, **meta):
        at = "2026-12-26T08:00:%02dZ"; rows = [{"timestamp": at % 0, "type": "session_meta", "payload": {"id": tid, "cwd": str(self.dir), **meta}}]
        for i, x in enumerate(items):
            p = x if x.get("type", "").startswith(("task_", "turn_")) else {"type": "item_completed", "item": x}
            rows.append({"timestamp": at % (i % 60), "type": "event_msg", "payload": p})
            if x.get("type") == "AgentMessage": rows.append({"timestamp": at % (i % 60), "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": x["content"]}})
        f = self.dir / f"rollout-2026-12-26T08-00-00-{tid}.jsonl"; f.write_text("\n".join(json.dumps(r) for r in rows)); return f

    def thread(self, f, window="", cwd=None):
        row = {"rollout_path": str(f), "cwd": str(cwd or self.dir), "window": window, "archived": 0, "created_at": 1798272000, "name": None, "title": "标题", "first_user_message": "一"}
        p = mock.patch.object(S, "load_threads", lambda: {TID: row}); p.start(); self.addCleanup(p.stop)

    def talk(self):
        return self.write(TID, [said("user", "一"), cmd("ls", id="1"), cmd("ls", id="1"), said("bot", "先看看"), edit({str(self.dir / "a"): {"type": "add", "content": "x"}}), edit({str(self.dir / "a"): {"type": "update", "unified_diff": "+y"}}, id="e2"), said("bot", "好了"),
                                {"type": "task_complete", "duration_ms": 65000}, said("user", "二"), cmd("bad", 1, "错", id="2"), {"type": "turn_aborted", "duration_ms": 1000}])


class Read(Whole):
    def test_turns(self):
        self.thread(self.talk()); d = V.api_session({"id": [TID]}); self.assertEqual([m["text"] for m in d["messages"]], ["一", "先看看", "好了", "二"])
        self.assertEqual([(t["at"], t["ask"], t["count"], t["files"], t["failed"], t["secs"], t["stopped"]) for t in d["turns"]], [(0, "一", 3, 1, 0, 65, False), (3, "二", 1, 0, 1, 1, True)]); self.assertEqual([s["kind"] for s in d["turns"][0]["steps"]], ["cmd", "edit", "edit"])

    def test_messages_are_the_same_as_before(self):
        f = self.talk(); self.assertEqual(S.pick(S.read_messages(str(f), {})[0]), S.pick(S.read_messages(str(f), {}, steps=True)[0], []))

    def test_only_shown_turns_carry_steps(self):
        items = [x for i in range(150) for x in (said("user", f"问{i}"), cmd("ls", id=str(i)), said("bot", f"答{i}"))]; self.thread(self.write(TID, items))
        d = V.api_session({"id": [TID]}); self.assertEqual((d["start"], len(d["turns"]), sum("steps" in t for t in d["turns"])), (100, 150, 100)); d = V.api_session({"id": [TID], "at": ["1"]}); self.assertEqual([i for i, t in enumerate(d["turns"]) if "steps" in t], list(range(100)))

    def test_earlier_part_is_joined(self):
        self.write(OLD, [said("user", "早"), cmd("old", id="9")]); self.thread(self.write(TID, [cmd("new", id="8"), said("bot", "接着")], history_base={"thread_id": OLD, "end_ordinal_exclusive": 3}))
        d = V.api_session({"id": [TID]}); self.assertEqual([[s["text"] for s in t["steps"]] for t in d["turns"]], [["old", "new"]]); self.assertEqual(d["warnings"], [])

    def test_steps_before_the_first_message(self):
        self.thread(self.write(TID, [cmd("ls"), said("bot", "你好")])); self.assertEqual([(t["at"], t["ask"], t["count"]) for t in V.api_session({"id": [TID]})["turns"]], [(0, "", 1)])

    def test_new_format_does_not_break_reading(self):
        self.thread(self.write(TID, [said("user", "一"), {"type": "FileChange", "id": "x", "changes": ["换了写法"]}, said("bot", "好")])); d = V.api_session({"id": [TID]}); self.assertEqual((len(d["messages"]), d["warnings"]), (2, ["有的步骤没读出来"]))

    def test_export(self):
        self.thread(self.talk(), "窗口 2")
        with mock.patch.object(A, "windows", lambda: [("窗口 2", self.dir / "w2")]), mock.patch.object(S, "project_namer", lambda: lambda i, c: ("项目", None)): d = V.api_export({"id": [TID]})
        self.assertEqual(d["name"], "标题.md"); [self.assertIn(x, d["text"]) for x in ("# 标题", "*Codex 做了 3 步，改了 1 个文件，用时 1 分 5 秒*", "先看看", f"w2 codex resume {TID}")]; self.assertNotIn("错", d["text"], "命令的输出不放进导出的文档")

    def test_antigravity(self):
        with mock.patch.object(G, "session", lambda i: {"cwd": "~/p", "count": 2, "warnings": [], "source": "桌面版", "messages": [{"who": "user", "text": "问/题", "at": ""}, {"who": "ai", "text": "答", "at": ""}]}):
            self.assertEqual([(t["at"], t["ask"], t["count"]) for t in V.ag_session({"id": ["x"]})["turns"]], [(0, "问/题", 0)]); d = V.ag_export({"id": ["x"]})
        self.assertEqual(d["name"], "问 题.md"); self.assertIn("## 🤖 Antigravity\n\n答", d["text"])


class Terminal(Whole):
    def run_it(self, **k):
        seen = []
        def fake(args, **_): f = Path(args[1]); seen.append((f, f.read_text("utf-8"), stat.S_IMODE(f.stat().st_mode)))
        with mock.patch.object(P.subprocess, "run", fake): V.post_terminal({"id": TID, **k})
        return seen[0]

    def test_script(self):
        odd = self.dir / "it's $(touch 坏) 文件夹"; odd.mkdir(); self.thread(self.talk(), "窗口 2", odd)
        with mock.patch.object(A, "windows", lambda: [("窗口 2", self.dir / "w 2")]): f, text, mode = self.run_it()
        self.assertEqual((mode, f.suffix), (0o700, ".command")); (self.dir / "bin").mkdir(); fake = self.dir / "bin/codex"; fake.write_text('#!/bin/sh\necho "$PWD|$CODEX_HOME|$*"'); fake.chmod(0o755)
        out = subprocess.run(["/bin/zsh", "-f", str(f)], capture_output=True, text=True, env={"PATH": f"{self.dir}/bin:/usr/bin:/bin"}).stdout.strip()
        where, home, args = out.split("|"); self.assertEqual((os.path.realpath(where), home, args), (os.path.realpath(odd), f"{self.dir}/w 2", f"resume --no-daemon {TID}"))
        self.assertFalse(f.exists(), "用完要删掉自己"); self.assertEqual([x.name for x in odd.iterdir()], [])

    def test_problems(self):
        self.thread(self.talk(), cwd="/不存在"); self.assertRaisesRegex(A.AccountError, "已经不在", V.post_terminal, {"id": TID}); self.assertRaisesRegex(A.AccountError, "没有这个会话", V.post_terminal, {"id": "../x"}); self.assertRaises(A.AccountError, V.post_terminal, {})

    def test_open_fails(self):
        self.thread(self.talk())
        with mock.patch.object(P.subprocess, "run", side_effect=OSError): self.assertRaisesRegex(A.AccountError, "复制继续命令", V.post_terminal, {"id": TID})
        self.assertEqual(list(A.STORE.glob("*.command")), [])


if __name__ == "__main__": unittest.main()
