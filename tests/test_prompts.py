"""提示词测试：只操作临时文件夹，不碰真实文件。运行：python3 tests/test_prompts.py"""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, prompts as M


class Prompts(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = Path(t.name)
        for n in ("codex", "gemini"): (d / n).mkdir()
        for o, k, v in ((A, "CODEX", d / "codex"), (A, "STORE", d / "store"), (M, "GEMINI", d / "gemini")):
            p = mock.patch.object(o, k, v); p.start(); self.addCleanup(p.stop)
        self.c, self.g = d / "codex/AGENTS.md", d / "gemini/GEMINI.md"
        self.c.write_text("原来的\n"); os.chmod(self.c, 0o644)

    def fails(self, words, fn, *a):
        with self.assertRaises(A.AccountError) as e: fn(*a)
        self.assertIn(words, str(e.exception))

    def names(self): return [x["name"] for x in M.items()]
    def backups(self): return [f.read_text() for f in sorted((A.STORE / "prompt-backups").glob("*.md"))]

    def test_overview_does_not_write(self):
        o = M.overview()
        self.assertEqual((o["items"], o["apps"]["codex"]["other"], o["apps"]["antigravity"]["other"], o["undo"]), ([], "原来的\n", None, None))
        self.assertFalse(A.STORE.exists())

    def test_use_keeps_original_and_backs_up(self):
        i = M.save(None, " 写作  助手 ", "新的\n")["id"]
        self.assertEqual(self.c.read_text(), "原来的\n")
        self.assertEqual(M.use("codex", i)["kept"], "Codex 原来的提示词")
        self.assertEqual((self.c.read_text(), self.c.stat().st_mode & 0o777), ("新的\n", 0o644))
        self.assertEqual(self.names(), ["写作 助手", "Codex 原来的提示词"])
        self.assertEqual(self.backups(), ["原来的\n"])
        self.assertEqual(M.overview()["apps"]["codex"]["using"], i)
        self.assertFalse(self.g.exists())

    def test_undo_use(self):
        i = M.save(None, "甲", "新的")["id"]; M.use("codex", i); M.undo()
        self.assertEqual((self.c.read_text(), self.names()), ("原来的\n", ["甲"]))
        self.fails("没有可以撤销", M.undo)

    def test_create_and_undo_missing_file(self):
        i = M.save(None, "甲", "新的")["id"]
        self.assertIsNone(M.use("antigravity", i)["kept"])
        self.assertEqual(self.g.read_text(), "新的")
        M.undo(); self.assertFalse(self.g.exists())

    def test_stop_and_undo(self):
        self.assertEqual(M.use("codex", None)["kept"], "Codex 原来的提示词")
        self.assertFalse(self.c.exists()); self.assertEqual(self.backups(), ["原来的\n"])
        M.undo(); self.assertEqual(self.c.read_text(), "原来的\n")

    def test_edit_in_use_updates_both_apps(self):
        i = M.save(None, "甲", "一")["id"]; M.use("codex", i); M.use("antigravity", i)
        self.assertEqual(M.save(i, "甲", "二")["apps"], ["Codex", "Antigravity"])
        self.assertEqual((self.c.read_text(), self.g.read_text()), ("二", "二"))
        M.undo()
        self.assertEqual((self.c.read_text(), self.g.read_text(), M.items()[0]["text"]), ("一", "一", "一"))

    def test_rename_does_not_touch_files(self):
        i = M.save(None, "甲", "一")["id"]; M.use("codex", i); n = len(self.backups())
        self.assertEqual(M.save(i, "乙", "一")["apps"], []); self.assertEqual(len(self.backups()), n)

    def test_changed_elsewhere_is_not_overwritten(self):
        i = M.save(None, "甲", "一")["id"]; M.use("codex", i); self.c.write_text("别处改的")
        self.fails("又被改过", M.undo)
        self.assertEqual(M.save(i, "甲", "二")["apps"], [])
        self.assertEqual((self.c.read_text(), M.overview()["apps"]["codex"]["other"]), ("别处改的", "别处改的"))

    def test_second_app_failure_rolls_back_everything(self):
        i = M.save(None, "甲", "一")["id"]; M.use("codex", i); M.use("antigravity", i); real = M.put
        def bad(app, text, mode):
            if app == "antigravity" and text == "二": raise OSError("坏了")
            real(app, text, mode)
        with mock.patch.object(M, "put", bad): self.fails("已恢复原样", M.save, i, "甲", "二")
        self.assertEqual((self.c.read_text(), self.g.read_text(), M.items()[0]["text"]), ("一", "一", "一"))
        M.undo(); self.assertFalse(self.g.exists())

    def test_library_failure_rolls_back_file(self):
        i = M.save(None, "甲", "一")["id"]; real, n = A.save_json, []
        def bad(p, v):
            n.append(p)
            if len(n) == 1: raise OSError("满了")
            real(p, v)
        with mock.patch.object(A, "save_json", bad): self.fails("已恢复原样", M.use, "codex", i)
        self.assertEqual((self.c.read_text(), self.names()), ("原来的\n", ["甲"]))

    def test_changed_during_backup(self):
        i = M.save(None, "甲", "一")["id"]; real = M.backup
        def b(app, t): real(app, t); self.c.write_text("抢先改了")
        with mock.patch.object(M, "backup", b): self.fails("刚被其他程序改过", M.use, "codex", i)
        self.assertEqual(self.c.read_text(), "抢先改了")

    def test_refuses(self):
        i = M.save(None, "甲", "一")["id"]
        for w, a in (("同名", (None, "甲", "x")), ("完全一样", (None, "乙", "一")), ("空的", (None, "乙", " \n")), ("名字", (None, " ", "x")),
                     ("名字", (None, "长" * 41, "x")), ("太长", (None, "乙", "中" * 8001)), ("不能保存", (None, "乙", "a\0")),
                     ("不能保存", (None, "乙", "\ud800")), ("空的", (None, "乙", 3)), ("不在了", ("没有", "乙", "x"))):
            self.fails(w, M.save, *a)
        self.fails("不认识", M.use, "../x", i)
        M.use("codex", i); self.fails("正在用", M.remove, i)
        self.assertEqual(M.save(None, "刚好", "中" * 8000)["apps"], [])

    def test_remove_and_undo(self):
        i = M.save(None, "甲", "一")["id"]; M.remove(i); self.assertEqual(self.names(), [])
        M.undo(); self.assertEqual(self.names(), ["甲"])

    def test_link_and_bad_encoding(self):
        i = M.save(None, "甲", "一")["id"]
        self.g.symlink_to(self.c); self.fails("链接", M.use, "antigravity", i)
        self.assertEqual(self.c.read_text(), "原来的\n")
        self.c.write_bytes(b"\xff\xfe"); self.fails("读不懂", M.use, "codex", i)
        self.assertEqual(self.c.read_bytes(), b"\xff\xfe"); self.assertIn("读不懂", M.overview()["apps"]["codex"]["error"])

    def test_damaged_library_is_kept(self):
        A.folder(); M.library().write_text("{坏"); self.fails("读不懂", M.save, None, "甲", "一")
        self.assertEqual(M.library().read_text(), "{坏")

    def test_override_warning_and_backup_limit(self):
        self.assertEqual(M.overview()["apps"]["codex"]["warning"], "")
        (A.CODEX / "AGENTS.override.md").write_text("x"); self.assertIn("override", M.overview()["apps"]["codex"]["warning"])
        with mock.patch.object(M, "KEEP_BACKUPS", 3):
            for n in range(5): M.backup("codex", str(n))
        self.assertEqual(self.backups(), ["2", "3", "4"])


if __name__ == "__main__":
    unittest.main()
