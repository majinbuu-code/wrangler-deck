"""体检：AI 软件的版本、重复安装和后台残留。

查看时只读，也不联网；点了“查新版本”才去问 Homebrew 的公开清单，不带任何个人信息。
关残留只发“正常退出”，不强制结束；关之前重新核对，正在干活的不关。
重复的软件和旧版本只列出来，不替用户删。
"""
import contextlib, glob, json, os, plistlib, re, signal, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import accounts as A, antigravity_accounts as X, apps as P

FOLDERS = (Path("/Applications"), A.HOME / "Applications")
APPS = (("codex-app", "Codex 桌面版", "codex", "com.openai.codex"), ("antigravity", "Antigravity", "antigravity", "com.google.antigravity"))
CLIS = (("codex", "Codex 命令行版", "codex"), ("agy", "Antigravity 命令行版", "antigravity"), ("claude", "Claude Code", "claude"))
# 最新版本从 Homebrew 的公开清单查，五个软件都有
CASKS = {"codex-app": "chatgpt", "antigravity": "antigravity", "codex": "codex", "agy": "antigravity-cli", "claude": "claude-code"}
SERVICE = re.compile(r" app-server (?:.* )?--managed-daemon\b| app-server daemon pid-update-loop\b")
WORK = re.compile(r"/rollout-[^/]*\.jsonl$|/conversations/[^/]+\.(?:db|pb)(?:-wal)?$")
QUIET = 10 * 60   # 这么久没写过会话记录，才算没在干活
WAIT = 10
_lock, _versions = threading.Lock(), {}


def run(args, timeout=10, **kw):
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **kw).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def short(path):
    home = str(A.HOME)
    return "~" + path[len(home):] if path.startswith(home + "/") else path


# ---------- 后台残留 ----------
def table():
    """进程号 → 父进程、内存、启动时间、终端、命令和程序位置。"""
    out, rows = run(["/bin/ps", "-axwwo", "pid=,ppid=,rss=,lstart=,tty=,command="], env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}), {}
    paths = dict(P.processes())
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+(\d+)\s+(\w{3} \w{3} +\d+ [\d:]{8} \d{4})\s+(\S+)\s+(.*)", line)
        if m and int(m[1]) in paths:
            rows[int(m[1])] = {"ppid": int(m[2]), "kb": int(m[3]), "start": " ".join(m[4].split()), "tty": m[5] != "??", "cmd": m[6], "path": paths[int(m[1])]}
    if not rows:
        raise A.AccountError("没能检查后台程序")
    return rows


def family(pids, rows):
    """这些程序和它们带起来的程序。"""
    kids, out, todo = {}, set(), list(pids)
    for pid, r in rows.items():
        kids.setdefault(r["ppid"], []).append(pid)
    while todo:
        pid = todo.pop()
        if pid not in out:
            out.add(pid)
            todo += kids.get(pid, [])
    return out


def working(pids):
    """它们开着的会话记录，刚刚还在写吗。"""
    for line in run(["/usr/sbin/lsof", "-a", "-p", ",".join(map(str, sorted(pids))), "-Fn"]).splitlines():
        if line[:1] == "n" and WORK.search(line):
            with contextlib.suppress(OSError):
                if time.time() - os.stat(line[1:]).st_mtime < QUIET:
                    return True
    return False


def by_system():
    """由系统按登录项管理的程序，不算残留。"""
    return {int(r[0]) for r in (x.split(None, 2) for x in run(["/bin/launchctl", "list"]).splitlines()) if len(r) == 3 and r[0].isdecimal()}


def leftovers():
    rows, own = table(), A.owners()
    homes, found = [(None, "", str(A.CODEX))] + [(h, n, h) for n, h in A.windows()], []

    def add(kind, home, name, why, pids, busy=""):
        every = family(pids, rows)
        born = min(datetime.strptime(rows[p]["start"], "%a %b %d %H:%M:%S %Y") for p in pids)
        found.append({"id": f"{kind}:{home or ''}", "kind": kind, "home": home, "name": name, "why": why, "count": len(every), "mb": round(sum(rows[p]["kb"] for p in every) / 1024),
                      "since": int(born.timestamp()), "busy": busy or ("它刚刚还在写会话记录，可能正在干活" if working(every) else ""), "procs": {p: (rows[p]["start"], rows[p]["path"]) for p in every}})

    for key, name, home in homes:
        root = os.path.realpath(home) + "/packages/"
        mine = [p for p, r in rows.items() if r["ppid"] == 1 and os.path.realpath(r["path"]).startswith(root) and SERVICE.search(r["cmd"])]
        if mine:
            used = any(r["tty"] and os.path.basename(r["path"]) == "codex" and own.get(p) == key and "--no-daemon" not in r["cmd"] for p, r in rows.items())
            add("service", key, "Codex 后台服务" + (f"（{name}）" if name else ""), "在终端里用过 Codex 后留下的，关掉终端它也不退出，会拦住换号。", mine, "终端里的 Codex 正在用它，先把那边关掉" if used else "")

    system = None
    main_of = lambda r, apps: any(os.path.dirname(r["path"]) == a + "/Contents/MacOS" for a in apps)
    groups = [("codex-app", key, "Codex 桌面版" + (f"（{name}）" if name else ""), A.APPS, () if key else (str(A.CODEX / "computer-use"),)) for key, name, _ in homes] + [("antigravity", None, "Antigravity", (X.APP,), ())]
    for kind, key, name, apps, more in groups:
        mine = {p for p, r in rows.items() if r["path"].startswith(tuple(a + "/" for a in (*apps, *more))) and (kind != "codex-app" or own.get(p) == key)}
        if not mine or any(main_of(rows[p], apps) for p in mine):
            continue                        # 软件开着，它带的程序都正常
        system = by_system() if system is None else system
        lost = [p for p in mine if rows[p]["ppid"] == 1 and p not in system]
        if lost:
            add(kind, key, name, "软件已经退出了，这些后台程序没有跟着退出。", lost)
    return found


def still(procs):
    """号码会被系统重复使用，所以连启动时间和位置一起核对。"""
    try:
        rows = table()
    except A.AccountError:
        return list(procs)
    return [p for p, mark in procs.items() if p in rows and (rows[p]["start"], rows[p]["path"]) == mark]


def gone(procs, seconds):
    end = time.time() + seconds
    while (left := still(procs)) and time.time() < end:
        time.sleep(0.3)
    return left


def close(ids):
    """关掉残留，返回关了几组、哪些没关和为什么。"""
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise ValueError
    if P.steps:
        raise A.AccountError("正在换号，请稍等")
    if not _lock.acquire(blocking=False):
        raise A.AccountError("正在关，请稍等")
    try:
        closed, left = [], []
        for g in (g for g in leftovers() if g["id"] in ids):
            if g["busy"]:
                left.append({"name": g["name"], "why": g["busy"]})
                continue
            service = next((path for p, (_, path) in g["procs"].items() if g["kind"] == "service" and os.path.basename(path) == "codex"), None)
            if service:                     # 先用 Codex 自己的关闭命令，让它自己收尾
                run([service, "app-server", "daemon", "stop"], 20, env={**os.environ, "CODEX_HOME": g["home"] or str(A.CODEX)})
                gone(g["procs"], 1)
            for pid in still(g["procs"]):
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGTERM)
            if gone(g["procs"], WAIT):
                left.append({"name": g["name"], "why": "已经请它退出，但它还没有退出，过一会儿再看"})
            else:
                closed.append(g["name"])
        return {"closed": closed, "left": left}
    finally:
        _lock.release()


# ---------- 版本和重复安装 ----------
def number(v):
    m = re.search(r"\d+(?:\.\d+)+", v or "")
    return tuple(map(int, m[0].split("."))) if m else ()


def app_copies(bundle):
    out = []
    for f in (f for d in FOLDERS for f in sorted(d.glob("*.app"))):
        with contextlib.suppress(OSError, ValueError, plistlib.InvalidFileException):
            info = plistlib.loads((f / "Contents/Info.plist").read_bytes())
            if info.get("CFBundleIdentifier") == bundle:
                out.append((str(f), str(info.get("CFBundleShortVersionString") or "")))
    return out


def cli_version(path):
    mark = (path, os.stat(path).st_mtime_ns)
    if mark not in _versions:
        m = re.search(r"\d+\.\d+\.\d+[\w.-]*", run([path, "--version"], 8))
        if not m:
            return ""
        _versions[mark] = m[0]
    return _versions[mark]


def cli_copies(name):
    home, seen = A.HOME, {}
    folders = [*os.environ.get("PATH", "").split(":"), *(str(home / d) for d in (".local/bin", ".npm-global/bin", ".bun/bin", ".volta/bin")), "/opt/homebrew/bin", "/usr/local/bin", *glob.glob(str(home / ".nvm/versions/node/*/bin"))]
    for d in filter(os.path.isabs, folders):
        f = os.path.join(d, name)
        if os.path.isfile(f) and os.access(f, os.X_OK):
            seen.setdefault(os.path.realpath(f), f)
    return [(f, cli_version(f), real) for real, f in seen.items()]


def advice(kind, real):
    if kind in ("codex-app", "antigravity"):
        return {"text": "打开软件，它会自己更新", "command": ""}
    if "/Caskroom/" in real or "/Cellar/" in real:
        name = re.search(r"/(?:Caskroom|Cellar)/([^/]+)/", real)
        return {"text": "", "command": "brew upgrade " + (name[1] if name else CASKS[kind])}
    if "/node_modules/" in real:
        return {"text": "", "command": "npm install -g " + {"codex": "@openai/codex", "claude": "@anthropic-ai/claude-code"}.get(kind, kind) + "@latest"}
    return {"text": "", "command": kind + " update"}


def old_releases():
    """Codex 升级后留下的旧版本。"""
    out = []
    for home in dict.fromkeys([str(A.CODEX), *(h for _, h in A.windows())]):
        for pack in sorted(glob.glob(glob.escape(home) + "/packages/*/releases")):
            now = os.path.realpath(os.path.join(os.path.dirname(pack), "current"))
            if os.path.isdir(now):          # 认不出正在用哪个，就都不说是旧的
                out += [d for d in sorted(glob.glob(glob.escape(pack) + "/[0-9]*")) if os.path.isdir(d) and os.path.realpath(d) != now]
    return out


def size(path):
    m = re.match(r"\d+", run(["/usr/bin/du", "-sk", path], 20))
    return round(int(m[0]) / 1024) if m else None


def notes():
    d = A.load_json(A.STORE / "versions.json", {})
    return d if isinstance(d, dict) and isinstance(d.get("latest"), dict) else {"at": None, "latest": {}}


def software():
    paths, known = [p for _, p in P.processes()], notes()
    using = lambda d: any(p.startswith(d + "/") for p in paths)
    with ThreadPoolExecutor(6) as pool:
        clis = dict(zip((k for k, *_ in CLIS), pool.map(cli_copies, (k for k, *_ in CLIS))))
        out, spare = [], []
        for kind, name, icon, *bundle in (*APPS, *CLIS):
            copies = [(p, v, p) for p, v in app_copies(bundle[0])] if bundle else clis[kind]
            if not copies:
                continue
            best = max(copies, key=lambda c: number(c[1]))
            last = known["latest"].get(kind) or ""
            state = "" if not number(last) or not number(best[1]) else "old" if number(best[1]) < number(last) else "new"
            out.append({"id": kind, "name": name, "icon": icon, "version": best[1], "path": short(best[0]), "latest": last, "state": state, "how": advice(kind, best[2]), "copies": len(copies)})
            spare += [{"path": p, "name": name, "version": v, "why": f"新版是 {short(best[0])}（{best[1]}）" if number(v) < number(best[1]) else f"和 {short(best[0])} 重复", "running": using(real) or real in paths, "app": bool(bundle)} for p, v, real in copies if p != best[0]]
        spare += [{"path": d, "name": "Codex 命令行版", "version": re.split(r"-(?=aarch64|x86_64)", os.path.basename(d))[0], "why": "升级后留下的旧版本", "running": using(d), "app": False} for d in old_releases()]
        for s, mb in zip(spare, pool.map(lambda s: size(s["path"]), spare)):
            s["mb"] = mb
    return out, spare


def overview():
    with ThreadPoolExecutor(2) as pool:
        soft, left = pool.submit(software), pool.submit(leftovers)
        (items, spare), left = soft.result(), left.result()
    return {"software": items, "spare": [{**s, "show": short(s["path"])} for s in spare], "leftovers": [{k: v for k, v in g.items() if k not in ("procs", "home", "kind")} for g in left], "checked": notes()["at"]}


def look_up():
    """联网查最新版本。"""
    def ask(cask):
        with contextlib.suppress(ValueError, AttributeError):
            v = json.loads(run(["/usr/bin/curl", "-q", "-fsS", "-m", "15", f"https://formulae.brew.sh/api/cask/{cask}.json"], 20)).get("version")
            if isinstance(v, str) and re.fullmatch(r"[\w.,+-]{1,80}", v):
                return v.split(",")[0]
    with ThreadPoolExecutor(5) as pool:
        got = {k: v for k, v in zip(CASKS, pool.map(ask, CASKS.values())) if v}
    if not got:
        raise A.AccountError("没查到，可能是网络不通，稍后再试")
    A.save_json(A.folder() / "versions.json", {"at": int(time.time()), "latest": {**notes()["latest"], **got}})
    return {"missing": len(CASKS) - len(got)}


def reveal(path):
    """在访达里选中，只认体检列出来的。"""
    if path not in [s["path"] for s in software()[1]]:
        raise A.AccountError("它已经不在了，请重新检查")
    if subprocess.run(["/usr/bin/open", "-R", path], capture_output=True, timeout=10).returncode:
        raise A.AccountError("没能打开访达")
    return {}
