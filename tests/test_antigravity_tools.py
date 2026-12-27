"""Antigravity 工具开关测试：用真正的 agy 命令，但只操作临时文件夹。运行：python3 tests/test_antigravity_tools.py"""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, antigravity as G, antigravity_accounts as X, antigravity_tools as Y

MCP = {"mcpServers": {"a b": {"command": "/x/run", "args": ["SECRET"], "env": {"K": "SECRET"}, "zz": 1}, "web": {"serverUrl": "https://e.com/m?key=SECRET", "disabled": True}}, "other": 5}
CFG = {"plugins": {"swarm": {"enabled": True}}, "userSettings": {"x": ["中"]}}


class Tools(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); r = Path(os.path.realpath(t.name)); exe = G.binary(); self.c = r / ".gemini/config"
        for p in (mock.patch.dict(os.environ, HOME=str(r), GEMINI_HOME=str(r / ".gemini"), TOOLBOX_AGY=str(exe), AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1"),
                  mock.patch.object(A, "STORE", r / "store"), mock.patch.object(A, "HOME", r), mock.patch.object(G, "DATA", r / ".gemini")):
            p.start(); self.addCleanup(p.stop)
        d = self.c / "plugins/my-dir"; d.mkdir(parents=True); (d / "plugin.json").write_text('{"name": "nice"}')
        self.w("mcp_config.json", MCP); self.w("config.json", CFG); os.chmod(self.c / "mcp_config.json", 0o644); self.old = Y.read_files()

    def w(self, f, d): (self.c / f).write_text(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False))
    def j(self, f): return json.loads((self.c / f).read_text())
    def set(self, *cs): return Y.apply([{"kind": k, "id": i, "enabled": on} for k, i, on in cs])

    def fails(self, text, *cs, same=True):
        with self.assertRaises(A.AccountError) as e: self.set(*(cs or [("mcp", "a b", False)]))
        self.assertIn(text, str(e.exception)); self.assertEqual(list((A.STORE / "antigravity").glob("tools-*")), [])
        if same: self.assertEqual(Y.read_files(), self.old)

    def test_both_kinds_and_undo(self):
        self.assertEqual(self.set(("mcp", "a b", False), ("mcp", "web", True), ("plugin", "my-dir", False)), {"changed": 3})
        m = json.loads(json.dumps(MCP)); m["mcpServers"]["a b"]["disabled"] = True; del m["mcpServers"]["web"]["disabled"]
        self.assertEqual(self.j("mcp_config.json"), m); self.assertEqual(self.j("config.json"), {**CFG, "plugins": {**CFG["plugins"], "my-dir": {"enabled": False}}})
        self.assertEqual((self.c / "mcp_config.json").stat().st_mode & 0o777, 0o644); self.assertFalse(Y.installed()["my-dir"]["enabled"])
        b = list((A.STORE / "antigravity/config-backups").glob("*")); self.assertEqual(len(b), 1); self.assertEqual(b[0].stat().st_mode & 0o777, 0o600); self.assertEqual(json.loads(b[0].read_text())["mcp_config.json"], self.old["mcp"].decode())
        self.w("mcp_config.json", {**m, "later": 1}); self.assertEqual(Y.undo(), {"changed": 3}); self.assertEqual(self.j("mcp_config.json"), {**MCP, "later": 1}); self.assertTrue(Y.installed()["my-dir"]["enabled"])
        with self.assertRaises(A.AccountError): Y.undo()

    def test_only_touched_file_changes(self):
        self.set(("mcp", "a b", False)); self.assertEqual(Y.read_files()["plugin"], self.old["plugin"])

    def test_no_change(self):
        self.assertEqual(self.set(("mcp", "a b", True), ("plugin", "my-dir", True)), {"changed": 0}); self.assertEqual(Y.read_files(), self.old)

    def test_unknown_or_bad(self):
        for c in (("mcp", "nope", False), ("plugin", "swarm", False), ("skill", "x", False), (["mcp"], "a b", False), ("mcp", "a b", "no")): self.fails("已经不在", c)
        for v in (None, [], "x"):
            with self.assertRaises(A.AccountError): Y.apply(v)

    def test_empty_and_broken_config(self):
        self.w("mcp_config.json", ""); self.assertEqual(self.set(("plugin", "my-dir", False)), {"changed": 1}); self.assertEqual(Y.read_files()["mcp"], b"")
        for bad in ("{", "[]", '{"mcpServers": {"a b": 1}}'): self.w("mcp_config.json", bad); self.old = Y.read_files(); self.fails("读不懂")

    def test_link_refused(self):
        f = self.c / "config.json"; f.rename(self.c / "real.json"); f.symlink_to(self.c / "real.json"); self.fails("链接")

    def test_official_side_effect_blocked(self):
        real = Y.edit
        def odd(*a): n = real(*a); return {**n, "mcp": json.dumps({**json.loads(n["mcp"]), "other": 6}).encode()}
        with mock.patch.object(Y, "edit", odd): self.fails("影响其他设置")

    def test_rollback_covers_both_files(self):
        cs = [("mcp", "a b", False), ("plugin", "my-dir", False)]
        with mock.patch.object(A, "save_json", side_effect=[None, OSError("disk")]), mock.patch.object(Y, "backup"): 
            A.save_json("x", 1); self.fails("已恢复", *cs)
        real, n = Y.put, []
        def once(*a):
            n.append(1)
            if len(n) == 2: raise OSError("disk")
            real(*a)
        with mock.patch.object(Y, "put", once): self.fails("已恢复", *cs)

    def test_other_program_wins(self):
        real = Y.backup
        def late(old): real(old); self.w("config.json", {"theirs": 1})
        with mock.patch.object(Y, "backup", late): self.fails("刚被", same=False)
        self.assertEqual(self.j("config.json"), {"theirs": 1}); self.assertEqual(Y.read_files()["mcp"], self.old["mcp"])
        self.w("config.json", CFG)
        def mid(want): self.w("mcp_config.json", {"theirs": 2}); raise OSError("x")
        with mock.patch.object(Y, "verify", mid): self.fails("没有再动它", same=False)
        self.assertEqual(self.j("mcp_config.json"), {"theirs": 2})

    def test_api_hides_secrets(self):
        import server as V
        d = self.c.parent / "antigravity/builtin/plugins/swarm"; d.mkdir(parents=True); (d / "plugin.json").write_text('{"displayName": "Swarm"}')
        r = V.ag_tools({}); self.assertNotIn("SECRET", json.dumps(r)); self.assertEqual([(m["name"], m["enabled"], m["kind"], m["detail"], m["env"]) for m in r["mcp"]], [("a b", True, "本地", "run", 1), ("web", False, "远程", "e.com", 0)])
        self.assertEqual([(p["id"], p["enabled"], p.get("system")) for p in r["plugins"]], [("my-dir", True, None), ("swarm", True, True)])


if __name__ == "__main__":
    unittest.main()
