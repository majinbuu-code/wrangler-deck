"""另开窗口的测试：只用临时目录、假账号和测试自己编译的假应用，不碰真实 Codex。运行：python3 tests/test_windows.py"""
import json, os, shutil, signal, sqlite3, stat, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
os.environ.pop("TOOLBOX_WINDOW", None)
import accounts as A
import apps as P
import server
import sessions as S
import stats as U
import windows as E
from test_accounts import fake

FAKE = Path(tempfile.mkdtemp()) / "app"


def setUpModule():
    # 系统自带的程序不让看环境变量，所以自己编译一个只会等待的程序
    src = FAKE.with_suffix(".c"); src.write_text("#include <unistd.h>\nint main(){for(;;)pause();}")
    subprocess.run(["/usr/bin/cc", "-o", str(FAKE), str(src)], check=True)


def tearDownModule(): shutil.rmtree(FAKE.parent)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root = Path(os.path.realpath(t.name)); self.app = str(self.root / "ChatGPT.app"); self.procs = []
        self.main, self.dir = self.root / ".codex", self.root / ".codex-2"
        for o, k, v in ((A, "HOME", self.root), (A, "CODEX", self.main), (A, "STORE", self.root / "store"), (A, "APPS", (self.app,)), (S, "CODEX", str(self.main)), (S, "HOME", str(self.root)),
                        (E, "START", 2), (E, "STEADY", .5), (P, "WAIT", 4)):
            p = mock.patch.object(o, k, v); p.start(); self.addCleanup(p.stop)
        # 这台电脑上真在运行的命令行 Codex 不算进来
        real = A.running; p = mock.patch.object(A, "running", lambda home=None: [n for n in real(home) if "终端" not in n]); p.start(); self.addCleanup(p.stop); Path(self.app).mkdir()
        (self.main / "skills/mine").mkdir(parents=True); (self.main / "skills/mine/SKILL.md").write_text("技能"); (self.main / "AGENTS.md").write_text("提示词")
        (self.main / "config.toml").write_text('model = "m"\n[mcp_servers.x.env]\nKEY = "秘密"\n'); (self.main / "auth.json").write_bytes(fake("alice")); (self.main / "sessions").mkdir()
        self.addCleanup(lambda: [p.kill() for p in self.procs if p.poll() is None])

    def start(self, home=None, path="Contents/MacOS/ChatGPT", args=(), wait=True):
        env = {"PATH": "/usr/bin"} | ({"CODEX_HOME": str(home)} if home else {})
        p = subprocess.Popen([f"{self.app}/{path}", *args], executable=str(FAKE), env=env); self.procs.append(p); threading.Thread(target=p.wait, daemon=True).start()
        end = time.time() + 3
        while wait and p.pid not in [pid for pid, _ in P.processes()] and time.time() < end: time.sleep(.02)
        time.sleep(.1); return p

    def fails(self, text, fn, *a):
        with self.assertRaises(A.AccountError) as e: fn(*a)
        self.assertIn(text, str(e.exception))

    def ready(self): E.create(); E.store(fake("bobby"))
    def snapshot(self): return {str(f.relative_to(self.main)): f.read_bytes() for f in self.main.rglob("*") if f.is_file()}


class Make(Base):
    def test_create_shares_and_copies(self):
        before = self.snapshot(); E.create()
        self.assertEqual(self.snapshot(), before, "主窗口的文件不能动"); self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [E.MARK, "AGENTS.md", "config.toml", "skills"])
        self.assertFalse((self.dir / "config.toml").is_symlink()); self.assertEqual([stat.S_IMODE(p.stat().st_mode) for p in (self.dir, self.dir / "config.toml")], [0o700, 0o600])
        (self.main / "AGENTS.md").unlink(); A.atomic_write(self.main / "AGENTS.md", "新的".encode()); self.assertEqual((self.dir / "AGENTS.md").read_text(), "新的", "换提示词后两边都要生效")
        o = E.overview(); self.assertEqual((o["home"], o["account"], o["running"], o["ownPrompt"], o["ownSkills"]), ("~/.codex-2", None, [], False, False)); self.fails("已经建好", E.create)

    def test_never_takes_over_a_folder(self):
        self.dir.mkdir(); (self.dir / "x").write_text("别人的"); self.fails("没有动它", E.create); self.assertEqual([p.name for p in self.dir.iterdir()], ["x"]); self.assertIsNone(E.overview())
        self.assertEqual([p.name for p in self.root.iterdir() if "new" in p.name], [])

    def test_refuses_keychain_and_broken_config(self):
        for text, why in (('cli_auth_credentials_store = "keyring"', "钥匙串"), ("[", "读不懂")):
            (self.main / "config.toml").write_text(text); self.fails(why, E.create); self.assertFalse(self.dir.exists())

    def test_half_way_failure_leaves_nothing(self):
        with mock.patch.object(E.os, "rename", side_effect=OSError(28, "满了")): self.fails("满了", E.create)
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".codex-")], []); E.create()

    def test_own_prompt_is_kept(self):
        self.ready(); (self.dir / "AGENTS.md").unlink(); (self.dir / "AGENTS.md").write_text("自己的"); E.share(self.dir); self.assertEqual((self.dir / "AGENTS.md").read_text(), "自己的"); self.assertTrue(E.overview()["ownPrompt"])

    def test_replaced_folder_is_not_ours(self):
        self.ready(); shutil.rmtree(self.dir); self.dir.mkdir(); (self.dir / "x").write_text("别人的"); self.assertIsNone(E.overview())
        for f in (E.remove, E.login, lambda: E.open_window(self.app)): self.fails("还没有", f)
        self.assertTrue((self.dir / "x").exists())


class Sign(Base):
    def test_store(self):
        E.create(); before = self.snapshot(); self.assertIn("bo•••@example.com", E.store(fake("bobby"))); self.assertEqual((self.dir / "auth.json").read_bytes(), fake("bobby")); self.assertEqual(self.snapshot(), before)
        self.assertEqual(stat.S_IMODE((self.dir / "auth.json").stat().st_mode), 0o600); self.assertEqual(A.overview()["saved"], [], "不能混进主窗口的账号列表"); self.assertTrue(E.overview()["since"])
        E.store(fake("carol")); self.assertEqual([a["email"] for a in A.overview()["saved"]], ["bo•••@example.com"], "换下来的账号放回列表")

    def test_use_moves_a_saved_login(self):
        E.create(); idb, idc = (A.save_profile(fake(n))["id"] for n in ("bobby", "carol")); before = self.snapshot(); self.assertEqual(E.use(idb)["email"], "bo•••@example.com")
        self.assertEqual((self.dir / "auth.json").read_bytes(), fake("bobby")); self.assertFalse(A.profile(idb).exists(), "同一份登录不能放在两个地方"); self.assertEqual(self.snapshot(), before)
        A.atomic_write(self.dir / "auth.json", fake("bobby", refresh="r9")); E.use(idc); self.assertEqual(A.profile(idb).read_bytes(), fake("bobby", refresh="r9"), "放回去的要是最新的登录"); self.assertFalse(A.profile(idc).exists())
        self.fails("没有保存", E.use, idc); self.fails("主窗口正在用", E.use, A.save_profile(fake("alice"))["id"]); self.start(self.dir); self.fails("请先关闭", E.use, idb); self.assertEqual((self.dir / "auth.json").read_bytes(), fake("carol"))

    def test_failed_use_changes_nothing(self):
        self.ready(); idc = A.save_profile(fake("carol"))["id"]; real = A.atomic_write
        def bad(path, data):
            if Path(path) == self.dir / "auth.json": raise OSError(28, "满了")
            real(path, data)
        with mock.patch.object(A, "atomic_write", bad): self.fails("满了", E.use, idc)
        self.assertEqual((self.dir / "auth.json").read_bytes(), fake("bobby")); self.assertEqual([a["id"] for a in A.overview()["saved"]], [idc])

    def test_recover_keeps_one_copy(self):
        self.ready(); idb = A.save_profile(fake("bobby"))["id"]; E.recover(); self.assertFalse(A.profile(idb).exists()); A.save_profile(fake("bobby", refresh="别的")); E.recover(); self.assertTrue(A.profile(idb).exists(), "不是同一份就不动")

    def test_same_account_and_running_refused(self):
        self.ready(); self.fails("主窗口正在用", E.store, fake("alice")); self.start(self.dir)
        for f in (E.login, lambda: E.store(fake("carol"))): self.fails("请先关闭", f)
        self.assertEqual((self.dir / "auth.json").read_bytes(), fake("bobby"))

    def test_login_goes_to_the_window(self):
        E.create(); exe = self.root / "codex"; (self.root / "a.json").write_bytes(fake("bobby")); exe.write_text(f'#!/bin/sh\ncp "{self.root}/a.json" "$CODEX_HOME/auth.json"\n'); exe.chmod(0o755)
        with mock.patch.dict(os.environ, {"TOOLBOX_CODEX": str(exe)}):
            E.login(); end = time.time() + 5
            while A.login_status()["status"] == "waiting" and time.time() < end: time.sleep(.02)
        self.assertEqual(A.login_status()["status"], "done", A.login_status()); self.assertIn("窗口 2 已登录", A.login_status()["message"]); self.assertEqual(A.identify((self.dir / "auth.json").read_bytes())["email"], "bo•••@example.com"); self.assertEqual((self.main / "auth.json").read_bytes(), fake("alice"))

    def test_page_data_has_no_secrets(self):
        self.ready(); text = json.dumps(E.overview()); [self.assertNotIn(x, text) for x in ("a-r1", "r1", "bobby@", "秘密")]


class Run(Base):
    def test_tells_windows_apart(self):
        self.ready(); m = self.start(); w = self.start(self.dir); helper = self.start(args=(f"--user-data-dir={self.dir}/window",), path="Contents/Resources/helper"); near = self.start(str(self.dir) + "0")
        self.assertEqual({p for p, _ in P.inside(self.app)}, {m.pid, near.pid}, "名字相近的文件夹不能认错"); self.assertEqual({p for p, _ in P.inside(self.app, str(self.dir))}, {w.pid, helper.pid})
        self.assertEqual((A.running(), A.running(str(self.dir))), (["ChatGPT"], ["ChatGPT"])); near.kill(); m.kill(); time.sleep(.2); self.assertEqual(A.running(), []); self.assertEqual(E.overview()["running"], ["ChatGPT"])

    def test_children_follow_their_parent(self):
        self.ready(); lines = f"10 1 /x/ChatGPT CODEX_HOME={self.dir} A=1\n11 10 /x/codex\n12 11 /bin/sh\n20 1 /x/ChatGPT A=1\n21 20 /x/codex\n30 31 a\n31 30 b\n40 1 c CODEX_HOME={self.dir}/more\n"
        with mock.patch.object(A.subprocess, "run", return_value=mock.Mock(stdout=lines.encode())): self.assertEqual(sorted(A.owners()), [10, 11, 12])
        with mock.patch.object(A.subprocess, "run", side_effect=OSError): self.fails("没能分清", A.owners)

    def test_switch_only_quits_main(self):
        self.ready(); idc = A.save_profile(fake("carol"))["id"]; m = self.start(); w = self.start(self.dir); opened = []
        with mock.patch.object(server.N, "guard"), mock.patch.object(server, "latest_limits", return_value=None), mock.patch.object(P, "open_app", lambda a: opened.append(a)):
            r = server.post_switch({"id": idc})
        self.assertTrue(r["opened"]); self.assertEqual(opened, [self.app]); self.assertEqual((self.main / "auth.json").read_bytes(), fake("carol")); time.sleep(.1)
        self.assertIsNotNone(m.poll(), "主窗口要退出"); self.assertIsNone(w.poll(), "窗口 2 不能被关掉"); self.assertEqual((self.dir / "auth.json").read_bytes(), fake("bobby"))

    def test_switch_stops_when_windows_cannot_be_told_apart(self):
        self.ready(); idc = A.save_profile(fake("carol"))["id"]; m = self.start()
        with mock.patch.object(server.N, "guard"), mock.patch.object(server, "latest_limits", return_value=None), mock.patch.object(A, "owners", side_effect=A.AccountError("没能分清")): self.fails("没能分清", server.post_switch, {"id": idc})
        self.assertIsNone(m.poll()); self.assertEqual((self.main / "auth.json").read_bytes(), fake("alice"))

    def test_close_only_quits_window(self):
        self.ready(); m = self.start(); w = self.start(self.dir); h = self.start(self.dir, "Contents/Resources/helper"); E.close(self.app); time.sleep(.1); self.assertIsNone(m.poll()); self.assertIsNotNone(w.poll()); self.assertIsNotNone(h.poll())

    def opener(self, act):
        real, calls = subprocess.run, []
        def run(cmd, **k):
            if cmd[0] != "/usr/bin/open": return real(cmd, **k)
            calls.append((cmd, k)); act(cmd); return mock.Mock(returncode=0)
        p = mock.patch.object(E.subprocess, "run", run); p.start(); self.addCleanup(p.stop); return calls

    def test_open(self):
        self.ready(); calls = self.opener(lambda c: self.start(self.dir, args=c[c.index("--args") + 1:]))
        with mock.patch.dict(os.environ, {"CODEX_HOME": "/别处", "OPENAI_API_KEY": "k"}): E.open_window(self.app)
        cmd, k = calls[0]; self.assertIn("-n", cmd); self.assertIn(f"CODEX_HOME={self.dir}", cmd); self.assertIn(f"--user-data-dir={self.dir}/window", cmd); self.assertNotIn("OPENAI_API_KEY", k["env"]); self.assertNotIn("CODEX_HOME", k["env"])
        self.fails("已经开着", E.open_window, self.app); self.assertEqual(len(calls), 1); self.fails("请先关闭", E.remove)

    def test_open_that_hands_over_is_reported(self):
        self.ready(); m = self.start(); self.opener(lambda c: threading.Timer(.2, self.start(self.dir).kill).start()); self.fails("没有打开", E.open_window, self.app); self.assertIsNone(m.poll())

    def test_open_needs_login(self):
        E.create(); calls = self.opener(lambda c: None); self.fails("还没有账号", E.open_window, self.app); self.assertEqual(calls, [])

    def test_main_reopens_beside_window(self):
        self.ready(); calls = self.opener(lambda c: None); P.open_app(self.app); w = self.start(self.dir); P.open_app(self.app); self.start(); P.open_app(self.app)
        self.assertEqual(["-n" in c for c, _ in calls], [False, True, False], "只剩窗口 2 时要指明再开一个")

    def test_one_thing_at_a_time(self):
        self.ready()
        with E._lock: self.fails("正在处理", E.close, self.app)


class Remove(Base):
    def setUp(self):
        super().setUp(); self.ready(); (self.dir / "sessions").mkdir(); (self.dir / "sessions/a.jsonl").write_text("聊天"); (self.dir / "window").mkdir(); (self.dir / "window/Cookies").write_text("网页登录")
        self.bin = self.root / "废纸篓"; self.bin.mkdir(); self.trash = self.root / "trash"; self.trash.write_text(f'#!/bin/sh\nexec mv "$1" "{self.bin}/"\n'); self.trash.chmod(0o755)
        p = mock.patch.object(E, "TRASH", str(self.trash)); p.start(); self.addCleanup(p.stop)

    def test_chats_can_be_found_again(self):
        before = self.snapshot(); r = E.remove(); out = self.bin / r["trash"]; self.assertFalse(self.dir.exists()); self.assertEqual((out / "sessions/a.jsonl").read_text(), "聊天"); self.assertFalse(r["trash"].startswith("."))
        for f in self.root.rglob("*"):
            if f.is_file() and self.bin in f.parents: self.assertNotIn(b"refresh_token", f.read_bytes(), f)
        self.assertEqual([a["email"] for a in A.overview()["saved"]], ["bo•••@example.com"], "账号放回列表"); self.assertFalse((out / "window").exists()); self.assertEqual(self.snapshot(), before, "链接指向的提示词和技能不能被删"); self.assertIsNone(E.overview()); self.assertEqual(A.windows(), []); E.create()

    def test_failure_puts_everything_back(self):
        self.trash.write_text("#!/bin/sh\nexit 1\n"); before = {str(f): f.read_bytes() for f in self.dir.rglob("*") if f.is_file()}; self.fails("没有删除", E.remove)
        self.assertEqual({str(f): f.read_bytes() for f in self.dir.rglob("*") if f.is_file()}, before); self.assertTrue(E.overview()["account"]); self.assertEqual(A.overview()["saved"], []); self.assertEqual(list(A.STORE.glob("login-*")), [])


class Together(Base):
    def setUp(self):
        super().setUp(); self.ready(); self.now = time.time(); self.ids = ["019f0000-0000-7000-8000-00000000000%d" % i for i in (1, 2)]
        for i, home in enumerate((self.main, self.dir)):
            tid = self.ids[i]; at = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(self.now)); f = home / f"sessions/rollout-x-{tid}.jsonl"; f.parent.mkdir(exist_ok=True)
            use = {"input_tokens": 100 * (i + 1), "cached_input_tokens": 0, "output_tokens": 10}
            rows = [("session_meta", {"id": tid, "cwd": "/w/站点", "timestamp": at}), ("turn_context", {"model": "gpt-5.4"}), ("event_msg", {"type": "user_message", "message": f"你好{i}"}),
                    ("event_msg", {"type": "token_count", "rate_limits": {"primary": {"window_minutes": 300, "used_percent": 10 + i, "resets_at": self.now + 999}}, "info": {"total_token_usage": use, "last_token_usage": use}})]
            f.write_text("\n".join(json.dumps({"timestamp": at, "type": k, "payload": p}, ensure_ascii=False) for k, p in rows) + "\n")
            c = sqlite3.connect(home / "state_5.sqlite"); c.execute("CREATE TABLE threads (id, rollout_path, cwd, name, title, first_user_message, updated_at, archived, tokens_used, model, thread_source, source)")
            c.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (tid, str(f), "/w/站点", f"会话{i}", "", "你好", self.now + i, 0, 1, "m", "user", "cli")); c.commit(); c.close()
        for k, v in (("CODEX", str(self.main)), ("CACHE", self.root / "cache/usage.json")): p = mock.patch.object(server, k, v); p.start(); self.addCleanup(p.stop)

    def test_sessions(self):
        g = server.api_sessions({}); self.assertEqual([x["project"] for x in g], ["站点"], "同一个文件夹归到一个项目"); self.assertEqual([(s["id"], s.get("source"), s.get("home")) for s in g[0]["sessions"]], [(self.ids[1], "窗口 2", "~/.codex-2"), (self.ids[0], None, None)])
        for i in (0, 1): self.assertEqual(server.api_session({"id": [self.ids[i]]})["messages"][0]["text"], f"你好{i}")
        self.assertEqual(set(server.session_paths()[0]), set(self.ids))

    def test_usage(self):
        u = server.api_usage({"days": ["7"]}); self.assertEqual(u["total"]["input"], 300); self.assertEqual(u["windows"], [["主窗口", 110], ["窗口 2", 210]])
        self.assertEqual([server.latest_limits(None, n)["primary"]["used_percent"] for n in ("", "窗口 2")], [10, 11], "两个窗口的额度不能串"); self.assertNotIn("limits", server.api_window(), "登录之前的额度不是这个账号的"); E.keep({**E.record(), "since": None}); self.assertEqual(server.api_window()["limits"][0]["used"], 11)
        with mock.patch.object(U.K, "calls", return_value=([], 0, None)), mock.patch.object(U.W, "collect", return_value=([], 0)), mock.patch.object(U.X, "collect", return_value=([], [], {}, 0)): r = U.report(server.rollouts(), "7")
        self.assertEqual(sorted((w["name"], w["requests"]) for w in r["windows"]), [("主窗口", 1), ("窗口 2", 1)]); self.assertEqual(sorted(x["window"] for x in r["logs"]), ["", "窗口 2"])

    def test_new_window_without_tables(self):
        (self.dir / "state_5.sqlite").unlink(); sqlite3.connect(self.dir / "state_5.sqlite").close()
        with mock.patch.object(sys, "stderr"): self.assertEqual(set(S.load_threads()), {self.ids[0]})

    def test_gone_after_removal(self):
        A.save_json(E.book(), []); u = server.api_usage({}); self.assertEqual((u["windows"], u["total"]["input"]), ([], 100)); self.assertEqual(server.api_accounts({})["window"], None)


if __name__ == "__main__":
    unittest.main()
