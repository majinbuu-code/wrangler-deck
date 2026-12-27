"""体检测试：进程和软件都是编的，不碰真实的。运行：python3 tests/test_checkup.py"""
import json, os, plistlib, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import accounts as A, apps as P, checkup as K

APP, NEW = "/Applications/Codex.app", "/Applications/ChatGPT.app"
AG = "/Applications/Antigravity.app"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.dir = Path(os.path.realpath(t.name)); self.main, self.second = self.dir / ".codex", self.dir / ".codex-2"
        self.rows, self.own, self.jobs, self.runs = {}, {}, set(), []
        for o, k, v in ((A, "HOME", self.dir), (A, "CODEX", self.main), (A, "STORE", self.dir / "store"), (A, "windows", lambda: [("窗口 2", str(self.second))]), (A, "owners", lambda: self.own), (K, "table", lambda: {p: dict(r) for p, r in self.rows.items()}),
                        (K, "by_system", lambda: self.jobs), (K, "working", lambda pids: False), (K, "WAIT", 0.4), (P, "steps", {}), (P, "processes", lambda: [(p, r["path"]) for p, r in self.rows.items()]), (K, "FOLDERS", (self.dir / "Applications",))):
            p = mock.patch.object(o, k, v); p.start(); self.addCleanup(p.stop)

    def proc(self, pid, path, args="", ppid=1, tty=False, start="Sat Dec 26 10:00:00 2026", own=None):
        self.rows[pid] = {"ppid": ppid, "kb": 2048, "start": start, "tty": tty, "cmd": f"{path} {args}", "path": str(path)}
        if own: self.own[pid] = str(own)

    def service(self, home, pid=10, own=None, pack="app-server-daemon"):
        exe = home / f"packages/{pack}/releases/0.2.0-aarch64-apple-darwin/bin/codex"; self.proc(pid, exe, "app-server --listen unix:// --analytics-default-enabled --managed-daemon", own=own); self.proc(pid + 1, exe, "app-server daemon pid-update-loop", own=own); return str(exe)

    def found(self): return [(g["id"], sorted(g["procs"]), g["busy"]) for g in K.leftovers()]


class Find(Base):
    def test_service(self):
        self.service(self.main); self.service(self.second, 20, self.second, "standalone"); self.proc(12, "/usr/bin/node", "mcp.js", ppid=10)
        self.assertEqual(self.found(), [("service:", [10, 11, 12], ""), (f"service:{self.second}", [20, 21], "")]); g = K.leftovers(); self.assertEqual((g[0]["name"], g[1]["name"], g[0]["mb"], g[0]["count"]), ("Codex 后台服务", "Codex 后台服务（窗口 2）", 6, 3))

    def test_service_in_use(self):
        exe = self.service(self.main); self.proc(30, exe, "", ppid=29, tty=True, own=self.second); self.assertEqual(self.found()[0][2], "", "别的窗口的终端不算"); self.proc(31, exe, "resume --no-daemon x", ppid=29, tty=True); self.assertEqual(self.found()[0][2], "")
        self.proc(32, exe, "resume x", ppid=29, tty=True); self.assertIn("终端里的 Codex 正在用它", self.found()[0][2])

    def test_only_real_services(self):
        exe = self.main / "packages/standalone/releases/0.2.0/bin/codex"; self.proc(1000, exe, "exec 解释 --managed-daemon 是什么"); self.proc(1001, exe, "app-server --listen stdio"); self.proc(1002, "/别处/codex", "app-server --managed-daemon"); self.proc(1003, exe, "app-server --managed-daemon", ppid=5); self.assertEqual(self.found(), [])

    def test_apps(self):
        cli = NEW + "/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"; self.proc(40, NEW + "/Contents/MacOS/ChatGPT"); self.proc(41, cli, ppid=40); self.proc(42, cli); self.assertEqual(self.found(), [], "软件开着就都正常")
        del self.rows[40]; self.rows[41]["ppid"] = 1; self.proc(43, "/usr/bin/node", ppid=41); self.proc(44, self.main / "computer-use/Codex Computer Use.app/Contents/MacOS/x"); self.jobs = {42}; self.assertEqual(self.found(), [("codex-app:", [41, 43, 44], "")])
        self.proc(40, APP + "/Contents/MacOS/Codex"); self.assertEqual(self.found(), [], "旧名字的主程序也算")

    def test_each_window_alone(self):
        cli = NEW + "/Contents/Resources/codex"; self.proc(40, NEW + "/Contents/MacOS/ChatGPT"); self.proc(50, cli, own=self.second); self.assertEqual(self.found(), [(f"codex-app:{self.second}", [50], "")]); self.proc(51, NEW + "/Contents/MacOS/ChatGPT", own=self.second); self.assertEqual(self.found(), [])

    def test_used_by_another_program(self):
        self.proc(60, "/usr/local/bin/bot"); self.proc(61, NEW + "/Contents/Resources/codex", "exec", ppid=60); self.assertEqual(self.found(), [])

    def test_antigravity(self):
        self.proc(70, AG + "/Contents/Resources/bin/language_server", own=self.second); self.assertEqual(self.found(), [("antigravity:", [70], "")]); self.proc(71, AG + "/Contents/MacOS/Antigravity"); self.assertEqual(self.found(), [])

    def test_working(self):
        self.service(self.main)
        with mock.patch.object(K, "working", lambda pids: pids == {10, 11}): self.assertIn("正在干活", self.found()[0][2])

    def test_overview_keeps_paths_and_pids_inside(self):
        self.service(self.main)
        with mock.patch.object(K, "software", lambda: ([], [])): self.assertEqual(sorted(K.overview()["leftovers"][0]), ["busy", "count", "id", "mb", "name", "since", "why"])

    def test_account_page_names_it(self):
        out = f"10 {self.main}/packages/app-server-daemon/releases/0/bin/codex\n11 /x/codex\n"
        with mock.patch.object(A.subprocess, "run", lambda *a, **k: mock.Mock(stdout=out)), mock.patch.object(A, "owners", lambda: {}): self.assertEqual(A.running(), ["Codex 后台服务（到“体检”页一键关掉）", "终端或编辑器里的 Codex"])


class Close(Base):
    def setUp(self):
        super().setUp(); self.killed, self.stubborn = [], set()
        def kill(pid, sig): self.killed.append((pid, sig)); pid in self.stubborn or self.rows.pop(pid)
        def run(args, timeout=10, **kw): self.runs.append((args, kw.get("env", {}).get("CODEX_HOME"))); self.rows.pop(20 if "codex-2" in args[0] else 10, None); return ""
        for o, k, v in ((K.os, "kill", kill), (K, "run", run)): p = mock.patch.object(o, k, v); p.start(); self.addCleanup(p.stop)

    def test_service(self):
        a, b = self.service(self.main), self.service(self.second, 20, self.second); r = K.close([f"service:{self.second}"])
        self.assertEqual((r, self.runs, self.killed), ({"closed": ["Codex 后台服务（窗口 2）"], "left": []}, [([b, "app-server", "daemon", "stop"], str(self.second))], [(21, K.signal.SIGTERM)])); self.assertEqual(sorted(self.rows), [10, 11], "没点的不动")
        self.assertEqual(K.close(["service:"])["closed"], ["Codex 后台服务"]); self.assertEqual(self.runs[1][1], str(self.main))

    def test_busy_stays(self):
        exe = self.service(self.main); self.proc(32, exe, "", ppid=29, tty=True); r = K.close(["service:"]); self.assertEqual((r["closed"], len(r["left"]), self.runs, self.killed), ([], 1, [], []))

    def test_stubborn_is_told_not_forced(self):
        self.proc(70, AG + "/Contents/Resources/bin/language_server"); self.stubborn = {70}; r = K.close(["antigravity:"]); self.assertEqual((r["closed"], self.killed), ([], [(70, K.signal.SIGTERM)])); self.assertIn("还没有退出", r["left"][0]["why"])

    def test_reused_number_is_not_touched(self):
        self.proc(70, AG + "/x"); procs = K.leftovers()[0]["procs"]; self.proc(70, "/别的程序"); self.assertEqual(K.still(procs), []); self.proc(70, AG + "/x", start="Sat Dec 26 11:00:00 2026"); self.assertEqual(K.still(procs), [])

    def test_already_gone_and_bad_input(self):
        self.assertEqual(K.close(["service:"]), {"closed": [], "left": []}); [self.assertRaises(ValueError, K.close, x) for x in (None, [], "service:", [1])]
        P.steps["codex"] = "正在换号"; self.assertRaisesRegex(A.AccountError, "正在换号", K.close, ["service:"]); P.steps.clear(); self.assertFalse(K._lock.locked())


class Real(unittest.TestCase):
    def test_table_and_a_real_program(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "rollout-x.jsonl"; f.write_text("x"); p = subprocess.Popen(["/bin/sleep", "30"], stdin=open(f))
            try:
                row = K.table()[p.pid]; self.assertEqual((row["ppid"], row["path"], row["cmd"]), (os.getpid(), "/bin/sleep", "/bin/sleep 30")); time.strptime(row["start"], "%a %b %d %H:%M:%S %Y")
                self.assertTrue(K.working([p.pid])); os.utime(f, (1, 1)); self.assertFalse(K.working([p.pid])); self.assertIn(p.pid, K.family([os.getpid()], K.table()))
                procs = {p.pid: (row["start"], row["path"])}; self.assertEqual(K.still(procs), [p.pid]); p.terminate(); p.wait(); self.assertEqual(K.gone(procs, 3), [])
            finally: p.poll() is None and p.kill()

    def test_launchd(self): self.assertTrue(all(isinstance(p, int) for p in K.by_system()))


class Versions(Base):
    def app(self, name, v, bundle="com.openai.codex"):
        d = self.dir / "Applications" / f"{name}.app/Contents"; d.mkdir(parents=True); (d / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": bundle, "CFBundleShortVersionString": v})); return str(d.parent)

    def cli(self, path, v):
        f = self.dir / path; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(f"#!/bin/sh\necho 'codex-cli {v}'\n"); f.chmod(0o755); return f

    def look(self):
        with mock.patch.dict(os.environ, {"PATH": f"{self.dir}/a:{self.dir}/b:相对"}), mock.patch.object(K, "cli_copies", lambda n, real=K.cli_copies: [c for c in real(n) if c[2].startswith(str(self.dir))]): return K.software()

    def test_apps(self):
        old, new = self.app("Codex", "26.707.1"), self.app("ChatGPT", "26.1218.2"); self.app("别的", "9", "com.x"); (self.dir / "Applications/坏.app").mkdir(); self.rows[1] = {"path": old + "/Contents/MacOS/Codex"}
        soft, spare = self.look(); self.assertEqual([(s["id"], s["version"], s["copies"], s["state"]) for s in soft], [("codex-app", "26.1218.2", 2, "")]); self.assertEqual([(s["path"], s["running"], s["app"]) for s in spare], [(old, True, True)]); self.assertIn("新版是 ~/Applications/ChatGPT.app", spare[0]["why"]); self.assertIsNotNone(spare[0]["mb"])

    def test_cli(self):
        real = self.cli(".codex/packages/standalone/releases/0.10.0-aarch64-apple-darwin/bin/codex", "0.10.0"); old = self.cli(".codex/packages/standalone/releases/0.9.0-aarch64-apple-darwin/bin/codex", "0.9.0"); (self.main / "packages/standalone/current").symlink_to(real.parents[1])
        (self.dir / "a").mkdir(); (self.dir / "a/codex").symlink_to(real); (self.dir / ".local/bin").mkdir(parents=True); (self.dir / ".local/bin/codex").symlink_to(real); A.save_json(A.folder() / "versions.json", {"at": 5, "latest": {"codex": "0.10.1"}})
        soft, spare = self.look(); self.assertEqual([(s["version"], s["state"], s["copies"], s["how"]["command"]) for s in soft], [("0.10.0", "old", 1, "codex update")]); self.assertEqual([(s["path"], s["version"]) for s in spare], [(str(old.parents[1]), "0.9.0")])
        self.cli("b/codex", "0.8.0"); soft, spare = self.look(); self.assertEqual((soft[0]["version"], soft[0]["copies"], spare[0]["path"]), ("0.10.0", 2, str(self.dir / "b/codex"))); (self.main / "packages/standalone/current").unlink(); self.assertEqual(K.old_releases(), [], "认不出在用哪个，就不说哪个是旧的")

    def test_compare_and_advice(self):
        self.assertTrue(K.number("0.144.0-alpha.4") < K.number("0.180.0")); self.assertEqual(K.number("看不懂"), ()); self.assertEqual(K.advice("claude", "/opt/homebrew/Caskroom/claude-code@latest/2/claude")["command"], "brew upgrade claude-code@latest"); self.assertEqual(K.advice("codex", "/x/lib/node_modules/@openai/codex/bin/codex.js")["command"], "npm install -g @openai/codex@latest"); self.assertEqual(K.advice("antigravity", "/x")["command"], "")

    def test_look_up(self):
        seen = []
        def run(args, *a, **k): seen.append(args); c = args[-1].rsplit("/", 1)[1]; return {"codex.json": '{"version": "0.180.0"}', "antigravity.json": '{"version": "2.4,99"}', "chatgpt.json": '{"version": "<b>坏</b>"}', "claude-code.json": "[]"}.get(c, "")
        with mock.patch.object(K, "run", run): self.assertEqual(K.look_up(), {"missing": 3}, "第一次用，文件夹还没建"); A.save_json(A.STORE / "versions.json", {"at": 1, "latest": {"agy": "1.0.0"}}); K.look_up()
        self.assertEqual(K.notes()["latest"], {"agy": "1.0.0", "codex": "0.180.0", "antigravity": "2.4"}); self.assertTrue(all(a[-1].startswith("https://formulae.brew.sh/api/cask/") and not any("user" in x.lower() or "-H" == x for x in a) for a in seen))
        with mock.patch.object(K, "run", lambda *a, **k: ""): self.assertRaisesRegex(A.AccountError, "没查到", K.look_up)
        (A.STORE / "versions.json").write_text("[]"); self.assertEqual(K.notes(), {"at": None, "latest": {}})

    def test_reveal(self):
        old = self.app("Codex", "1.0"); self.app("ChatGPT", "2.0"); seen = []
        with mock.patch.object(K.subprocess, "run", side_effect=lambda a, **k: seen.append(a) or mock.Mock(returncode=0, stdout=b"")): K.reveal(old); self.assertIn(["/usr/bin/open", "-R", old], seen); self.assertRaises(A.AccountError, K.reveal, "/etc/passwd"); self.assertRaises(A.AccountError, K.reveal, None)


if __name__ == "__main__": unittest.main()
