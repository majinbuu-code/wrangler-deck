"""开关测试：在临时目录里用真正的 codex 命令改假配置，不碰真实配置。运行：python3 tests/test_tools.py"""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, tools as T

BASE = '''# 我的注释要保留
model = "m"

[[skills.config]]
path = "{s}/off/SKILL.md"
enabled = false

[mcp_servers.one]
command = "one"   # 行尾注释
args = ["--key", "秘密"]

[mcp_servers.two]
command = "two"
enabled = false

[mcp_servers."a.b c"]
command = "three"

[projects."/x"]
trust_level = "trusted"
'''


class Tools(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        root = Path(t.name).resolve()
        for k, v in (("CODEX", root / "codex"), ("STORE", root / "store")):
            p = mock.patch.object(A, k, v); p.start(); self.addCleanup(p.stop)
        self.s = A.CODEX / "skills"
        for n in ("on", "off", ".system/sys"):
            (self.s / n).mkdir(parents=True); (self.s / n / "SKILL.md").write_text("---\nname: x\n---\n")
        self.old = BASE.format(s=self.s).encode(); A.atomic_write(T.config_file(), self.old)

    def now(self): return T.config_file().read_bytes()
    def cfg(self): return T.parse(self.now())
    def mcp(self, n, on): return {"kind": "mcp", "id": n, "enabled": on}
    def skill(self, n, on): return {"kind": "skill", "id": str(self.s / n / "SKILL.md"), "enabled": on}
    def backups(self): return sorted((A.STORE / "config-backups").glob("*"))
    def fails(self, text, changes=None, same=True):
        with self.assertRaises(A.AccountError) as e: T.apply(changes or [self.mcp("one", False)])
        self.assertIn(text, str(e.exception))
        if same: self.assertEqual(self.now(), self.old)
        self.assertEqual(list(A.STORE.glob("config-*-tmp")), [])

    def test_all_kinds_and_undo(self):
        ch = [self.mcp("one", False), self.mcp("two", True), self.mcp("a.b c", False), self.skill("on", False), self.skill("off", True), self.skill(".system/sys", False)]
        self.assertEqual(T.apply(ch), {"changed": 6})
        for c in ch: self.assertEqual(T.is_on(self.cfg(), c), c["enabled"], c)
        for x in ("# 我的注释要保留", "# 行尾注释", '["--key", "秘密"]'): self.assertIn(x, self.now().decode())
        self.assertEqual(self.backups()[0].read_bytes(), self.old); self.assertEqual(T.config_file().stat().st_mode & 0o777, 0o600)
        T.undo()
        for c in ch: self.assertEqual(T.is_on(self.cfg(), c), not c["enabled"], c)
        self.assertEqual(T.without(self.cfg(), ch), T.without(T.parse(self.old), ch))
        with self.assertRaises(A.AccountError): T.undo()

    def test_undo_keeps_later_settings(self):
        T.apply([self.mcp("one", False)]); T.config_file().write_bytes(self.now() + b'\n[desktop]\nnew = 1\n')
        T.undo(); self.assertEqual(self.cfg()["desktop"], {"new": 1}); self.assertTrue(T.mcp_on(self.cfg(), "one"))

    def test_no_change_writes_nothing(self):
        self.assertEqual(T.apply([self.mcp("one", True)]), {"changed": 0}); self.assertEqual(self.now(), self.old); self.assertEqual(self.backups(), [])

    def test_bad_requests(self):
        for c in ([self.mcp("none", False)], [{"kind": "skill", "id": "/etc/passwd", "enabled": False}], [{"kind": "mcp", "id": "one", "enabled": "no"}], ["x"], [{"kind": "mcp", "id": ["one"], "enabled": True}], [{"kind": "plugin", "id": "one", "enabled": True}]): self.fails("不在了", c)
        self.fails("没有要修改", "x")

    def test_broken_config_untouched(self):
        self.old = b"[broken"; T.config_file().write_bytes(self.old); self.fails("读不懂")

    def test_side_effect_detected(self):
        with mock.patch.object(T, "edit", lambda d, c: d.replace(b'"m"', b'"other"').replace(b'command = "one"', b'enabled = false\ncommand = "one"')): self.fails("影响其他设置")
        with mock.patch.object(T, "edit", lambda d, c: d): self.fails("没有改成功")
        self.assertEqual(self.backups(), [])

    def test_name_rule_not_silently_ignored(self):
        self.old = self.old.replace(b"[mcp_servers.one]", b'[[skills.config]]\nname = "on"\nenabled = false\n\n[mcp_servers.one]'); T.config_file().write_bytes(self.old)
        self.fails("其他规则", [self.skill("on", True)])

    def test_failures_restore(self):
        for name in ("verify",):
            real = getattr(T, name); n = []
            def once(*a):
                n.append(1)
                if len(n) == 1: raise A.AccountError("x")
                return real(*a)
            with mock.patch.object(T, name, once): self.fails("已恢复")
        with mock.patch.object(A, "update_state", side_effect=OSError("disk")): self.fails("已恢复")
        with mock.patch.object(T, "backup", side_effect=OSError(28, "No space")): self.fails("没有改动")

    def test_other_program_wins(self):
        real = T.backup
        def meddle(d): real(d); T.config_file().write_bytes(self.old + b"\nx = 1\n")
        with mock.patch.object(T, "backup", meddle): self.fails("刚被", same=False)
        self.assertTrue(self.now().endswith(b"x = 1\n"))
        def after(d): T.config_file().write_bytes(b"y = 1\n"); raise A.AccountError("x")
        with mock.patch.object(T, "verify", after): self.fails("避免覆盖", same=False)
        self.assertEqual(self.now(), b"y = 1\n")

    def test_codex_crash_or_reject(self):
        exe = A.CODEX / "fake"
        for body in ("exit 1", "echo not-json", "read x; echo '{\"id\":0,\"error\":{}}'"):
            exe.write_text("#!/bin/sh\n" + body + "\n"); exe.chmod(0o755)
            with mock.patch.dict(os.environ, {"TOOLBOX_CODEX": str(exe)}): self.fails("没有改动")

    def test_symlink_refused(self):
        r = A.CODEX / "real.toml"; T.config_file().rename(r); T.config_file().symlink_to(r); self.fails("链接")

    def test_backup_limit(self):
        for i in range(12): T.apply([self.mcp("one", i % 2 == 1)])
        self.assertEqual(len(self.backups()), T.KEEP_BACKUPS)


if __name__ == "__main__":
    unittest.main()
