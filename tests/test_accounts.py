"""换号测试：只用临时目录和假账号，不碰真实登录。运行：python3 tests/test_accounts.py"""
import base64, fcntl, json, os, stat, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A


def fake(user, space="s1", refresh="r1", email=None):
    enc = lambda x: base64.urlsafe_b64encode(json.dumps(x).encode()).decode().rstrip("=")
    c = {"sub": user, "email": email or user + "@example.com", "https://api.openai.com/auth": {"chatgpt_user_id": user, "chatgpt_account_id": space, "chatgpt_plan_type": "plus"}}
    return json.dumps({"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "tokens": {"id_token": "h." + enc(c) + ".s", "access_token": "a-" + refresh, "refresh_token": refresh, "account_id": space}, "last_refresh": "2026-01-01T00:00:00Z"}).encode()


class Switch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        root = Path(t.name); (root / "codex").mkdir()
        for k, v in (("CODEX", root / "codex"), ("STORE", root / "store")):
            p = mock.patch.object(A, k, v); p.start(); self.addCleanup(p.stop)
        self.busy = mock.patch.object(A, "running", return_value=[]); self.run_mock = self.busy.start(); self.addCleanup(self.busy.stop)
        self.a, self.b = fake("alice"), fake("bobby")
        A.atomic_write(A.auth_file(), self.a)
        self.ida, self.idb = A.identify(self.a)["id"], A.save_profile(self.b)["id"]
        (A.CODEX / "sessions").mkdir(); (A.CODEX / "sessions/x.jsonl").write_text("chat")

    def now(self): return A.auth_file().read_bytes()
    def backups(self): return sorted((A.STORE / "backups").glob("*.json"))
    def fails(self, text, fn=None):
        with self.assertRaises(A.AccountError) as e: (fn or (lambda: A.switch(self.idb)))()
        self.assertIn(text, str(e.exception))

    def test_switch_backup_and_undo(self):
        A.switch(self.idb, {"at": "x"})
        self.assertEqual(self.now(), self.b)
        self.assertEqual(self.backups()[0].read_bytes(), self.a)
        self.assertEqual((A.CODEX / "sessions/x.jsonl").read_text(), "chat")
        self.assertFalse((A.STORE / "pending.json").exists())
        o = A.overview(); self.assertEqual((o["current"]["id"], o["previous"]), (self.idb, self.ida)); self.assertEqual(o["saved"][0]["limits"], {"at": "x"})
        A.undo(); self.assertEqual(self.now(), self.a)

    def test_keeps_latest_token(self):
        A.switch(self.idb); newer = fake("bobby", refresh="r2"); A.atomic_write(A.auth_file(), newer)
        A.switch(self.ida); A.switch(self.idb); self.assertEqual(self.now(), newer)

    def test_permissions(self):
        A.switch(self.idb)
        for f in [A.auth_file(), *A.STORE.rglob("*")]:
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o700 if f.is_dir() else 0o600, f)
        self.assertEqual([p for p in A.CODEX.iterdir() if p.name.startswith(".toolbox-")], [])

    def test_running_blocks(self):
        self.run_mock.return_value = ["ChatGPT"]; self.fails("请先退出"); self.assertEqual(self.now(), self.a); self.assertEqual(self.backups(), [])

    def test_started_midway_blocks(self):
        self.run_mock.side_effect = [[], ["ChatGPT"]]; self.fails("请先退出"); self.assertEqual(self.now(), self.a)

    def test_verify_failure_rolls_back(self):
        with mock.patch.object(A, "verify", side_effect=A.AccountError("x")): self.fails("已退回")
        self.assertEqual(self.now(), self.a); self.assertFalse((A.STORE / "pending.json").exists())

    def test_state_write_failure_rolls_back(self):
        with mock.patch.object(A, "update_state", side_effect=OSError("disk")): self.fails("已退回")
        self.assertEqual(self.now(), self.a)

    def test_replace_failure_keeps_old(self):
        real = os.replace
        def bad(src, dst):
            if Path(dst) == A.auth_file(): raise OSError(28, "No space")
            return real(src, dst)
        with mock.patch.object(A.os, "replace", bad): self.fails("已退回")
        self.assertEqual(self.now(), self.a); self.assertEqual([p for p in A.CODEX.iterdir() if p.name.startswith(".toolbox-")], [])

    def test_backup_failure_stops_before_change(self):
        with mock.patch.object(A, "backup", side_effect=OSError(28, "No space")): self.fails("没有改动")
        self.assertEqual(self.now(), self.a)

    def test_rollback_failure_reported(self):
        real, n = A.atomic_write, []
        def flaky(p, d):
            if Path(p) == A.auth_file():
                n.append(1)
                if len(n) == 2: raise OSError("disk")
            return real(p, d)
        with mock.patch.object(A, "atomic_write", flaky), mock.patch.object(A, "verify", side_effect=A.AccountError("x")): self.fails("自动退回也失败")
        self.assertEqual(self.backups()[0].read_bytes(), self.a)

    def test_other_program_writes_midway(self):
        other = fake("carol"); real = A.save_profile
        def meddle(d): r = real(d); A.atomic_write(A.auth_file(), other); return r
        with mock.patch.object(A, "save_profile", meddle): self.fails("其他程序改过")
        self.assertEqual(self.now(), other)

    def test_other_program_writes_after_replace(self):
        other = fake("carol")
        def meddle(*_): A.atomic_write(A.auth_file(), other); raise A.AccountError("x")
        with mock.patch.object(A, "verify", meddle): self.fails("避免覆盖")
        self.assertEqual(self.now(), other)

    def test_bad_profiles_rejected(self):
        for bad in (b"", b"{", b"{}", json.dumps({"tokens": {"id_token": "x"}}).encode()):
            A.profile(self.idb).write_bytes(bad); self.fails("不完整"); self.assertEqual(self.now(), self.a)
        A.profile(self.idb).write_bytes(fake("carol")); self.fails("对不上")
        for i in ("../../auth", "", None, "f" * 16): self.fails("没有", lambda: A.switch(i))
        self.assertEqual(self.now(), self.a)

    def test_unreadable_current_never_overwritten(self):
        A.auth_file().write_bytes(b"{broken"); self.fails("不完整"); self.assertEqual(self.now(), b"{broken")

    def test_signed_out_then_failure_returns_to_signed_out(self):
        A.auth_file().unlink()
        with mock.patch.object(A, "verify", side_effect=A.AccountError("x")): self.fails("已退回")
        self.assertFalse(A.auth_file().exists()); A.switch(self.idb); self.assertEqual(self.now(), self.b)

    def test_official_lock_respected(self):
        with open(A.CODEX / "auth.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX); self.fails("其他程序使用")
        self.assertEqual(self.now(), self.a)

    def test_keyring_and_symlink_refused(self):
        (A.CODEX / "config.toml").write_text('cli_auth_credentials_store = "keyring"'); self.fails("钥匙串"); (A.CODEX / "config.toml").unlink()
        real = A.CODEX / "real.json"; A.auth_file().rename(real); A.auth_file().symlink_to(real); self.fails("链接"); self.assertEqual(real.read_bytes(), self.a)

    def test_crash_recovery(self):
        rec = {"old": A.sha(self.a), "new": A.sha(self.b), "from": self.ida, "to": self.idb}
        A.save_json(A.STORE / "pending.json", rec); A.recover(); self.assertNotIn("active", A.state())
        A.save_profile(self.a); A.atomic_write(A.auth_file(), self.b); A.save_json(A.STORE / "pending.json", rec); A.recover()
        self.assertEqual(A.overview()["previous"], self.ida); self.assertFalse((A.STORE / "pending.json").exists())

    def test_backup_limit_and_remove(self):
        for i in range(4): A.switch(self.idb); A.switch(self.ida)
        self.assertEqual(len(self.backups()), A.KEEP_BACKUPS)
        self.fails("正在使用", lambda: A.remove(self.ida)); A.remove(self.idb)
        self.assertFalse(A.profile(self.idb).exists()); self.assertFalse(any(self.idb in f.name for f in self.backups())); self.fails("可以退回", A.undo)

    def login(self, script):
        exe = A.CODEX / "fake-codex"; exe.write_text("#!/bin/sh\n" + script); exe.chmod(0o755)
        with mock.patch.dict(os.environ, {"TOOLBOX_CODEX": str(exe)}):
            A.login_start(); yield
            for _ in range(100):
                if A.login_status()["status"] != "waiting" and not A._login["proc"]: break
                time.sleep(0.05)
        self.assertEqual(self.now(), self.a); self.assertEqual(list(A.STORE.glob("login-*")), [])
        yield A.login_status()

    def test_login_isolated(self):
        src = A.CODEX / "new.json"; src.write_bytes(fake("carol"))
        *_, r = self.login(f'cp "{src}" "$CODEX_HOME/auth.json"'); self.assertEqual(r["status"], "done"); self.assertEqual(len(A.overview()["saved"]), 2)
        src.write_bytes(fake("alice", refresh="zz")); *_, r = self.login(f'cp "{src}" "$CODEX_HOME/auth.json"'); self.assertIn("正在使用", r["message"]); self.assertEqual(len(A.overview()["saved"]), 2)
        *_, r = self.login("exit 1"); self.assertEqual(r["status"], "failed")

    def test_login_cancel(self):
        g = self.login("echo https://auth.openai.com/x?y=1; exec sleep 30"); next(g)
        for _ in range(100):
            if A.login_status()["url"]: break
            time.sleep(0.05)
        self.assertEqual(A.login_status()["url"], "https://auth.openai.com/x?y=1"); A.login_cancel(); self.assertEqual(next(g)["status"], "cancelled")

    def test_overview_has_no_secrets(self):
        A.switch(self.idb); text = json.dumps(A.overview())
        for s in ("r1", "a-r1", "id_token", "alice@", "bobby@"): self.assertNotIn(s, text)


if __name__ == "__main__":
    unittest.main()
