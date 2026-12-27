"""Antigravity 换号测试：用真正的 security 命令，但只操作临时建的假钥匙串和假文件。运行：python3 tests/test_antigravity_accounts.py"""
import json, os, sqlite3, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, antigravity as G, antigravity_accounts as X


def fake(name, n=1, **kw):
    return json.dumps({"token": {"access_token": f"at-{name}-{n}", "token_type": "Bearer", "refresh_token": f"rt-{name}-{n}", "expiry": "2026-12-25T00:00:00Z"}, "auth_method": "consumer", "id_token_email": name + "@example.com", **kw})


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root = r = Path(t.name)
        for d in ("home", "profile", "gemini"): (r / d).mkdir()
        self.kc = str(r / "钥匙 串.keychain-db"); self.sec("create-keychain", "-p", "x", self.kc); self.sec("unlock-keychain", "-p", "x", self.kc)
        self.addCleanup(lambda: self.sec("delete-keychain", self.kc))
        for o, k, v in ((X, "KEYCHAIN", self.kc), (X, "PROFILE", r / "profile"), (A, "STORE", r / "store"), (G, "DATA", r / "gemini"), (X, "running", lambda: [])):
            p = mock.patch.object(o, k, v); p.start(); self.addCleanup(p.stop)
        self.storage = json.dumps({"a": [1, "中"], X.NAME_KEYS[0]: "alice@example.com", "z": {"k": 1.0}}, indent=3, ensure_ascii=False)
        X.storage_file().write_text(self.storage); X.scope_file().write_bytes(b"scope-alice"); X.write_secret(fake("alice")); X._login.update(proc=None, dir=None, status="idle", message="")
        self.a, self.b = X.person("alice@example.com")["id"], X.save_profile(fake("bobby"), "bobby@example.com")["id"]

    def sec(self, *a):  # HOME 指向临时目录，不改动用户的钥匙串列表
        return subprocess.run(["/usr/bin/security", *a], env={**os.environ, "HOME": str(self.root / "home")}, capture_output=True, text=True)

    def untouched(self, n=1):
        self.assertEqual(X.read_secret(), fake("alice", n)); self.assertEqual(X.storage_file().read_text(), self.storage)
        self.assertEqual(X.scope_file().read_bytes(), b"scope-alice"); self.assertFalse(X.pending().exists())

    def fails(self, text, fn=None):
        with self.assertRaises(A.AccountError) as e: (fn or (lambda: X.switch(self.b)))()
        self.assertIn(text, str(e.exception))


class Switch(Base):
    def test_switch_and_undo(self):
        X.write_secret(fake("alice", 2))  # 令牌刚更新过
        G._cache.update(t=1); r = X.switch(self.b); self.assertEqual(r["email"], "bo•••@example.com"); self.assertEqual(X.read_secret(), fake("bobby")); self.assertEqual(G._cache, {})
        self.assertFalse(X.scope_file().exists()); d = json.loads(X.storage_file().read_text()); self.assertEqual(d, {**json.loads(self.storage), X.NAME_KEYS[0]: "bobby@example.com"})
        self.assertEqual(X.load_profile(self.a)[0], fake("alice", 2)); b = [json.loads(f.read_text()) for f in X.folder("backups").iterdir()]
        self.assertEqual([(x["slots"][X.PERSONAL], x["extras"]["scope"]) for x in b], [(fake("alice", 2), "scope-alice")]); self.assertEqual(X.overview()["previous"], self.a)
        X.undo(); self.assertEqual(X.read_secret(), fake("alice", 2)); self.assertEqual(X.storage_file().read_text(), self.storage)

    def test_private_files(self):
        X.switch(self.b)
        for p in (A.STORE / "antigravity").rglob("*"): self.assertEqual(p.stat().st_mode & 0o77, 0, p)

    def test_no_tokens_leave(self):
        X.switch(self.b); s = json.dumps([X.overview(), X.login_status(), X.state()]); self.assertNotIn("rt-", s); self.assertNotIn("at-", s); self.assertNotIn("alice@", s)

    def test_running_blocks(self):
        with mock.patch.object(X, "running", lambda: ["Antigravity"]): self.fails("请先退出：Antigravity")
        n = iter([[], ["Antigravity"]])
        with mock.patch.object(X, "running", lambda: next(n)): self.fails("请先退出")
        self.untouched()

    def test_other_storage_blocks(self):
        for f in X.OTHER_STORES + ("cache/antigravity-keyring-unavailable",):
            p = G.DATA / f; p.parent.mkdir(exist_ok=True); p.write_text(""); self.fails("别的地方"); p.unlink()
        with mock.patch.dict(os.environ, AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1"): self.fails("别的地方")
        self.untouched()

    def test_bad_inputs(self):
        for bad in (None, "", "../x", "0" * 16): self.fails("账号", lambda: X.switch(bad))
        X.save_profile(fake("alice"), "alice@example.com"); self.fails("就是这个账号", lambda: X.switch(self.a)); self.fails("还没有可以退回", X.undo)
        for text in ("{}", "x", fake("bobby", token={}), fake("carol")):
            X.save(X.profile(self.b), {"email": "bobby@example.com", "secret": text}); self.fails("")
        X.save_profile(fake("bobby", id_token="x" * 4000), "bobby@example.com"); self.fails("太长"); self.untouched()

    def test_signed_out(self):
        self.sec("delete-generic-password", "-s", "gemini", "-a", "antigravity", self.kc); self.assertIsNone(X.read_secret()); self.fails("没有登录"); self.assertIsNone(X.overview()["current"])

    def test_failure_at_each_step_rolls_back(self):
        real = X.write_secret; calls = []
        def lost(t, u): calls.append(t); len(calls) > 1 and real(t, u)      # 第一次写入没生效
        with mock.patch.object(X, "write_secret", lost): self.fails("已退回")
        self.untouched(); names = X.write_names; n = []
        def broken(v): n.append(1); names(v) if len(n) > 1 else (_ for _ in ()).throw(OSError("disk"))
        with mock.patch.object(X, "write_names", broken): self.fails("已退回")
        self.untouched()
        with mock.patch.object(X, "update_state", side_effect=OSError("disk")): self.fails("已退回")
        self.untouched()

    def test_rollback_failure_then_retry(self):
        real = X.write_secret
        def once(t, u):
            if t == fake("alice"): raise A.AccountError("钥匙串没有响应")
            real(t, u)
        with mock.patch.object(X, "write_secret", once), mock.patch.object(X, "update_state", side_effect=OSError("disk")): self.fails("自动退回也失败了")
        self.assertTrue(X.pending().exists()); X.ready(); self.untouched()

    def test_concurrent_login_is_kept(self):
        real = X.write_secret
        with mock.patch.object(X, "write_secret", lambda t, u: real(fake("carol"), u)): self.fails("为避免覆盖")
        self.assertEqual(X.read_secret(), fake("carol"))

    def test_crash_recovery(self):
        for stop in ("write_secret", "write_names", "update_state"):
            with self.subTest(stop=stop):
                orig = getattr(X, stop)
                def crash(*a, **k): orig(*a, **k); raise KeyboardInterrupt
                with mock.patch.object(X, stop, crash), mock.patch.object(X, "rollback"), mock.patch.object(Path, "unlink", lambda *a, **k: None) if stop != "write_names" else mock.patch.object(X, "ensure_stopped"):
                    with self.assertRaises(KeyboardInterrupt): X.switch(self.b)
                if stop == "write_names": X.pending().exists() or A.save_json(X.pending(), {"new": A.sha(fake("bobby").encode()), "backup": sorted(X.folder("backups").iterdir())[-1].name, "from": self.a, "to": self.b})
                self.assertTrue(X.pending().exists()); self.assertEqual(X.read_secret(), fake("bobby"))
                with mock.patch.object(X, "running", lambda: ["Antigravity"]): self.fails("上次换号没有完成", X.ready)
                X.recover(); self.untouched()

    def test_recovery_leaves_newer_login(self):
        A.save_json(X.folder() / "pending.json", {"new": "x", "backup": "none", "from": self.a, "to": self.b}); X.recover(); self.untouched()

    def test_remove_and_two_at_once(self):
        self.fails("正在使用", lambda: X.remove(self.a)); X.switch(self.b); X.remove(self.a); self.assertEqual(X.overview()["saved"], []); self.assertEqual(list(X.folder("backups").iterdir()), []); self.fails("还没有可以退回", X.undo)
        X._lock.acquire()
        try: self.fails("正在换号", lambda: X.switch(self.a))
        finally: X._lock.release()


class Unified(Base):
    """Antigravity 自己重新登录后，会改用“统一登录”的位置。"""
    def setUp(self):
        super().setUp(); self.ua = fake("alice", 5, unified=True); X.write_secret(self.ua, X.UNIFIED); X.marker().touch(); self.before = X.read_slots()

    def test_back_and_forth(self):
        self.assertEqual(X.current(), (self.ua, "alice@example.com")); X.switch(self.b)
        self.assertEqual(X.read_slots(), {X.PERSONAL: fake("bobby"), X.UNIFIED: self.ua, "unified": False}); self.assertEqual(X.load_profile(self.a)[0], self.ua)
        X.undo(); self.assertEqual(X.read_slots(), {X.PERSONAL: fake("bobby"), X.UNIFIED: self.ua, "unified": True}); self.assertEqual(X.overview()["current"]["id"], self.a)

    def test_between_two_unified(self):
        X.save_profile(fake("carol", unified=True), "carol@example.com"); c = X.person("carol@example.com")["id"]; X.switch(c)
        self.assertEqual(X.read_slots(), {**self.before, X.UNIFIED: fake("carol", unified=True)}); X.undo(); self.assertEqual(X.read_slots(), self.before)

    def test_rollback_covers_both(self):
        for target in (fake("bobby"), fake("bobby", unified=True)):
            X.save_profile(target, "bobby@example.com")
            with mock.patch.object(X, "update_state", side_effect=OSError("disk")): self.fails("已退回")
            self.assertEqual(X.read_slots(), self.before); self.assertEqual(X.scope_file().read_bytes(), b"scope-alice"); self.assertFalse(X.pending().exists())

    def test_first_unified_rolls_back_to_none(self):
        X.delete_secret(X.UNIFIED); X.marker().unlink(); before = X.read_slots(); self.assertIsNone(before[X.UNIFIED]); X.save_profile(fake("bobby", unified=True), "bobby@example.com")
        with mock.patch.object(X, "update_state", side_effect=OSError("disk")): self.fails("已退回")
        self.assertEqual(X.read_slots(), before)

    def test_crash_recovery(self):
        real = X.set_marker
        def crash(on): real(on); raise KeyboardInterrupt
        with mock.patch.object(X, "set_marker", crash), mock.patch.object(X, "rollback", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt): X.switch(self.b)
        self.assertTrue(X.pending().exists()); self.assertNotEqual(X.read_slots(), self.before); X.recover(); self.assertEqual(X.read_slots(), self.before); self.assertFalse(X.pending().exists())


class Precheck(Base):
    def test_unified_file(self):
        self.agy('[ "$AGY_UNIFIED_LOGIN" = 1 ] && cd "$HOME/.gemini/antigravity-cli" && grep -q rt-bobby antigravity-oauth-token-unified && [ -f antigravity-oauth-token-unified-session ] && [ ! -e antigravity-oauth-token ]'); X.save_profile(fake("bobby", unified=True), "bobby@example.com"); X.precheck(self.b)

    def agy(self, body):
        f = self.root / "agy"; f.write_text("#!/bin/sh\n" + body); f.chmod(0o700); p = mock.patch.dict(os.environ, TOOLBOX_AGY=str(f)); p.start(); self.addCleanup(p.stop)

    def test_uses_saved_login_in_isolation(self):
        self.agy(f'grep -q rt-bobby "$HOME/.gemini/antigravity-cli/antigravity-oauth-token" && [ "$HOME" != "{A.HOME}" ] && [ "$1" = usage ] && [ "$AGY_UNIFIED_LOGIN" = 0 ] || exit 3'); X.precheck(self.b)
        self.assertEqual(list((A.STORE / "antigravity").glob("login-*")), []); self.untouched(); self.fails("没有保存", lambda: X.precheck("0" * 16))

    def test_blocks_unusable(self):
        self.agy("echo 'Error: not eligible. Verify your account to continue.' >&2; exit 1"); self.fails("现在用不了，没有换号：Google 要求先验证", lambda: X.precheck(self.b)); self.untouched()

    def test_blocks_busy(self):
        self.agy("exit 0"); d = G.DATA / "antigravity"; d.mkdir(); c = sqlite3.connect(d / "conversation_summaries.db"); self.addCleanup(c.close)
        c.execute("create table conversation_summaries(conversation_id, status, not_fully_idle)"); c.execute("insert into conversation_summaries values('a', 'CASCADE_RUN_STATUS_IDLE', 0)"); c.commit(); X.precheck(self.b)
        c.execute("insert into conversation_summaries values('b', 'CASCADE_RUN_STATUS_RUNNING', 0)"); c.commit(); self.fails("1 个会话正在运行", lambda: X.precheck(self.b)); self.fails("正在运行", X.check_idle)


class Login(Base):
    def agy(self, body):
        f = self.root / "agy"; f.write_text("#!/bin/sh\n" + body); f.chmod(0o700); p = mock.patch.dict(os.environ, TOOLBOX_AGY=str(f), GEMINI_API_KEY="k", AGY_X="1"); p.start(); self.addCleanup(p.stop)

    def finish(self):
        end = time.time() + 8
        while (X.login_status()["status"] == "waiting" or X._login["proc"]) and time.time() < end: time.sleep(.05)
        self.assertEqual(list((A.STORE / "antigravity").glob("login-*")), []); return X.login_status()

    WRITE = '[ "$GEMINI_HOME" = "$HOME/.gemini" ] && [ "$AGY_CLI_FORCE_FILE_TOKEN_STORAGE" = 1 ] && [ "$AGY_UNIFIED_LOGIN" = 0 ] && [ -z "$GEMINI_API_KEY$AGY_X" ] || exit 9\nmkdir -p "$HOME/.gemini/antigravity-cli"; echo \'%s\' > "$HOME/.gemini/antigravity-cli/antigravity-oauth-token"\n'

    def test_add(self):
        self.agy(self.WRITE % fake("carol")); X.login_start(); self.assertEqual(self.finish()["message"], "已添加 ca•••@example.com"); self.assertEqual(len(X.overview()["saved"]), 2); self.untouched()

    def test_email_from_status(self):
        self.agy('if [ "$2" = --status ]; then echo "Signed in as carol@example.com (Google OAuth)."; exit 0; fi\n' + self.WRITE % fake("carol", id_token_email="")); X.login_start(); self.assertIn("已添加 ca", self.finish()["message"]); X.switch(X.person("carol@example.com")["id"])

    def test_same_account(self):
        self.agy(self.WRITE % fake("alice", 9)); X.login_start(); self.assertIn("不用再添加", self.finish()["message"]); self.untouched()

    def test_problems(self):
        for body, text in (("exit 1", "没有完成"), ("echo 'Error: token exchange failed: oauth2: \"invalid_grant\"'; exit 1", "重新登录一次"),
                           ("echo 'Error: Your current account is not eligible for Antigravity. Verify your account to continue.'; exit 1", "先验证这个账号"),
                           ("echo 'Error: odd thing for bob@example.com ya29.abcdefghijklmnopqrstuvwxyz123'; exit 1", "提示：odd thing for … …"), ("exit 0", "没有找到登录信息"), (self.WRITE % "{}", "不完整")):
            self.agy(body); X.login_start(); r = self.finish(); self.assertEqual(r["status"], "failed"); self.assertIn(text, r["message"])
        self.untouched()

    def test_cancel_and_link(self):
        self.agy("echo '  https://accounts.google.com/o/oauth2/auth?x=1'; exec sleep 20"); X.login_start(); end = time.time() + 5
        while not X.login_status()["url"] and time.time() < end: time.sleep(.05)
        self.assertEqual(X.login_status()["url"], "https://accounts.google.com/o/oauth2/auth?x=1"); X.login_cancel(); self.assertEqual(self.finish()["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
