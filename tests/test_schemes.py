"""方案测试：用真正的 codex 和 agy 命令，但只操作临时文件夹。运行：python3 tests/test_schemes.py"""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, antigravity as G, antigravity_tools as Y, apps as P, prompts as M, schemes as Z, tools as T

CONFIG = 'model = "m" # 注释\n\n[mcp_servers.one]\ncommand = "one"\nargs = ["秘密"]\n\n[mcp_servers.two]\ncommand = "two"\nenabled = false\n'


class Schemes(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); r = Path(os.path.realpath(t.name)); exe = str(G.binary()); g = r / ".gemini"
        for p in (mock.patch.dict(os.environ, HOME=str(r), GEMINI_HOME=str(g), TOOLBOX_AGY=exe, AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1"),
                  mock.patch.object(A, "CODEX", r / "codex"), mock.patch.object(A, "STORE", r / "store"), mock.patch.object(A, "HOME", r),
                  mock.patch.object(G, "DATA", g), mock.patch.object(M, "GEMINI", g)):
            p.start(); self.addCleanup(p.stop)
        self.skill = A.CODEX / "skills/s1/SKILL.md"; self.skill.parent.mkdir(parents=True); self.skill.write_text("---\nname: x\n---\n")
        T.config_file().write_text(CONFIG); (g / "config/plugins").mkdir(parents=True)
        (g / "config/mcp_config.json").write_text(json.dumps({"mcpServers": {"web": {"serverUrl": "https://e.com"}}}))
        self.cx, self.ag = A.CODEX / "AGENTS.md", g / "GEMINI.md"
        self.cx.write_text("甲"); self.p1 = M.save(None, "一号", "甲")["id"]; self.p2 = M.save(None, "二号", "乙")["id"]

    def snap(self): return [A.read(p) for p in (T.config_file(), Y.config() / "mcp_config.json", self.cx, self.ag)]
    def row(self, name): return next(x for x in Z.overview()["schemes"] if x["name"] == name)
    def tools(self): return {(a, t["name"]): t["on"] for a in M.NAMES for t in Z.tools_now(a)}

    def fails(self, words, fn, *a):
        old = self.snap(); lib = A.read(Z.library())
        with self.assertRaises(A.AccountError) as e: fn(*a)
        self.assertIn(words, str(e.exception)); self.assertEqual((self.snap(), A.read(Z.library())), (old, lib)); self.assertNotIn("scheme", P.steps)

    def two(self):
        """方案 A 是现在的样子；B 换了两边的提示词和每一种开关。"""
        a = Z.save(None, "A", ["codex", "antigravity"])["id"]
        T.apply([{"kind": "mcp", "id": "one", "enabled": False}, {"kind": "mcp", "id": "two", "enabled": True}, {"kind": "skill", "id": str(self.skill), "enabled": False}])
        Y.apply([{"kind": "mcp", "id": "web", "enabled": False}]); M.use("codex", self.p2); M.use("antigravity", self.p2)
        return a, Z.save(None, "B", ["antigravity", "codex"])["id"]

    def test_switch_back_and_undo(self):
        before = self.snap(); a, b = self.two(); changed = self.snap()
        self.assertTrue(self.row("B")["current"]); r = self.row("A"); self.assertFalse(r["current"])
        self.assertEqual({x["text"] for x in r["lines"]}, {"提示词：二号 → 一号", "提示词：二号 → 不用提示词", "开启 MCP：one", "停用 MCP：two", "开启 技能：s1", "开启 MCP：web"})
        self.assertEqual(self.snap(), changed)                                     # 只看不改
        self.assertEqual(Z.use(a, r["ticket"])["changed"], 6); self.assertTrue(self.row("A")["current"])
        self.assertEqual(self.tools(), {("codex", "one"): True, ("codex", "two"): False, ("codex", "s1"): True, ("antigravity", "web"): True})
        self.assertEqual((self.cx.read_text(), self.ag.exists()), ("甲", False)); self.assertIn("# 注释", T.config_file().read_text()); self.assertEqual(before[2:], self.snap()[2:])
        self.assertIn("换成方案“A”", Z.overview()["undo"]); Z.undo(); self.assertTrue(self.row("B")["current"]); self.assertIsNone(Z.overview()["undo"])
        self.fails("没有可以撤销", Z.undo); self.assertEqual(Z.use(b)["changed"], 0)

    def test_failure_puts_everything_back(self):
        a, b = self.two(); Z.use(a); undo = A.read(Z.last()); state = self.tools()
        for mod, name in ((T, "apply"), (M, "choose")):
            with mock.patch.object(mod, name, side_effect=A.AccountError("坏了")): 
                with self.assertRaises(A.AccountError) as e: Z.use(b)
            self.assertIn("已恢复原样。原因：坏了", str(e.exception)); self.assertEqual((self.tools(), self.cx.read_text(), self.ag.exists(), A.read(Z.last())), (state, "甲", False, undo))

    def test_stuck_can_be_undone_later(self):
        a, b = self.two(); state = self.tools(); real, n = Y.apply, []
        def once(c, *x):
            n.append(1)
            if len(n) == 2: raise A.AccountError("忙")
            return real(c, *x)
        with mock.patch.object(Y, "apply", once), mock.patch.object(T, "apply", side_effect=A.AccountError("坏了")):
            with self.assertRaises(A.AccountError) as e: Z.use(a)
        self.assertIn("Antigravity 的开关也没能自动恢复", str(e.exception)); self.assertNotEqual(self.tools(), state); Z.undo(); self.assertEqual(self.tools(), state)

    def test_new_and_removed_tools(self):
        a, b = self.two(); T.config_file().write_text(T.config_file().read_text().replace("[mcp_servers.two]", "[mcp_servers.fresh]"))
        r = self.row("A"); self.assertEqual(r["gone"], ["two"]); self.assertEqual(Z.use(a, r["ticket"])["gone"], 1); self.assertTrue(self.tools()["codex", "fresh"])

    def test_stale_page_is_refused(self):
        a, b = self.two(); t = self.row("A")["ticket"]; T.apply([{"kind": "mcp", "id": "one", "enabled": True}]); self.fails("重新看一遍", Z.use, a, t)

    def test_unsaved_prompt_is_kept(self):
        a, b = self.two(); self.cx.write_text("手写的"); self.assertIn("还没存过的提示词", self.row("A")["lines"][0]["text"])
        self.assertEqual(Z.use(a)["kept"], ["Codex 原来的提示词"]); self.assertEqual(self.cx.read_text(), "甲"); Z.undo(); self.assertEqual(self.cx.read_text(), "手写的")
        self.cx.write_text("又一份"); self.assertEqual(len(Z.save(None, "C", ["codex"])["kept"]), 1); self.assertTrue(self.row("C")["current"]); self.assertEqual(self.cx.read_text(), "又一份")

    def test_deleted_prompt(self):
        a, b = self.two(); M.remove(self.p1); self.assertIn("已经删除", self.row("A")["problem"]); self.fails("已经删除", Z.use, a)
        Z.save(a, "A", ["codex"]); self.assertEqual((self.row("A")["problem"], list(self.row("A")["apps"])), ("", ["codex"]))

    def test_one_app_only(self):
        a, b = self.two(); c = Z.save(None, "只管 Codex", ["codex"])["id"]; Z.use(a); ag = self.snap()[1]
        with mock.patch.object(G, "run", side_effect=A.AccountError("没有 agy")):
            o = Z.overview(); self.assertIn("没有 agy", o["now"]["antigravity"]["error"]); self.assertIn("没有 agy", self.row("A")["problem"])
            self.fails("没有 agy", Z.use, b); Z.use(c)
        self.assertEqual((self.snap()[1], self.cx.read_text()), (ag, "乙"))

    def test_names_and_editing(self):
        a, b = self.two(); parts = Z.items()[0]["apps"]
        for words, args in (("名字", (None, " ", ["codex"])), ("同名", (None, "A", ["codex"])), ("至少选一个", (None, "x", [])), ("至少选一个", (None, "x", None)), ("至少选一个", (None, "x", ["别的"])),
                            ("名字", (None, 5, ["codex"])), ("同名", (a, "B")), ("不在了", ("没有", "x"))): self.fails(words, Z.save, *args)
        Z.save(a, " 新 名字 "); self.assertEqual((Z.items()[0]["name"], Z.items()[0]["apps"]), ("新 名字", parts)); old = self.snap()
        Z.remove(a); self.assertEqual([x["name"] for x in Z.items()], ["B"]); self.assertEqual(self.snap(), old)

    def test_broken_library_is_not_overwritten(self):
        for bad in ("{", "{}", '[{"id": "x"}]', '[{"id":"x","name":"y","apps":{"codex":{"tools":[{}]}}}]'):
            A.folder(); Z.library().write_text(bad); self.fails("读不懂", Z.save, None, "新", ["codex"]); self.fails("读不懂", Z.overview)

    def test_no_secrets_in_page_data(self):
        self.two(); self.assertNotIn("秘密", json.dumps(Z.overview(), ensure_ascii=False)); self.assertNotIn("e.com", Z.library().read_text())


if __name__ == "__main__":
    unittest.main()
