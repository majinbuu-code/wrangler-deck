"""换号：只替换 ~/.codex/auth.json，不碰会话、配置和其他文件。

顺序：确认 Codex 已退出 → 加锁 → 备份并核对 → 原子替换 → 核对 → 出错退回。
登录信息只存在本机，目录权限 700、文件权限 600；任何接口都不返回令牌。
"""
import base64, contextlib, fcntl, glob, hashlib, json, os, re, shutil, subprocess, tempfile, threading, time, tomllib
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
CODEX = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
STORE = Path(os.environ.get("TOOLBOX_STORE") or HOME / "Library/Application Support/Codex 工具箱")
KEEP_BACKUPS = 5
APPS = ("/Applications/ChatGPT.app", "/Applications/Codex.app")


class AccountError(Exception):
    """可以直接显示给用户的错误。"""


def auth_file(): return CODEX / "auth.json"
def sha(b): return hashlib.sha256(b).hexdigest() if b is not None else None
def now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ---------- 文件 ----------
def read(path):
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def atomic_write(path, data):
    """先写临时文件并落盘，再一次性替换；中途断电也只会是旧内容或新内容。"""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".toolbox-", dir=path.parent)  # mkstemp 默认 600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    d = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


def folder(name=""):
    for p in (STORE, STORE / name):
        p.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(p, 0o700)
    return STORE / name


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path, value):
    atomic_write(path, json.dumps(value, ensure_ascii=False).encode())


@contextlib.contextmanager
def locked(path, wait=5):
    """官方 Codex 写登录文件时用的是同一种文件锁（auth.lock）。"""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        end = time.time() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > end:
                    raise AccountError("登录文件正被其他程序使用，请稍后再试")
                time.sleep(0.1)
        yield
    finally:
        os.close(fd)


# ---------- 识别账号 ----------
def claims(token):
    p = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))


def mask(email):
    name, _, host = (email or "").partition("@")
    return (name[:2] + "•••" + (name[-2:] if len(name) > 6 else "") + "@" + host) if host else ""


def identify(data):
    """从登录文件内容得到账号标识。看不懂的一律拒绝，不猜。"""
    try:
        d = json.loads(data)
        t = d.get("tokens")
        if t:
            c = claims(t["id_token"])
            o = c.get("https://api.openai.com/auth") or {}
            user, space = o.get("chatgpt_user_id") or c["sub"], t.get("account_id") or o.get("chatgpt_account_id")
            if not (user and space and t["access_token"] and t["refresh_token"]):
                raise KeyError
            return {"id": sha(f"{user}|{space}".encode())[:16], "email": mask(c.get("email")), "plan": o.get("chatgpt_plan_type"), "mode": "ChatGPT 登录"}
        if d.get("OPENAI_API_KEY"):
            return {"id": sha(b"key|" + d["OPENAI_API_KEY"].encode())[:16], "email": "API Key 账号", "plan": None, "mode": "API Key"}
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        pass
    raise AccountError("登录文件的内容不完整，或格式不认识")


def current():
    data = read(auth_file())
    return (data, identify(data)) if data is not None else (None, None)


# ---------- 运行中的程序 ----------
def windows():
    """另开的 Codex 窗口：[(名字, 文件夹)]。由 windows.py 登记。"""
    rows = load_json(STORE / "windows.json", [])
    return [(w["name"], w["home"]) for w in rows if isinstance(w, dict) and w.get("name") and w.get("home")] if isinstance(rows, list) else []


def owners():
    """进程号 → 它属于哪个另开的窗口（文件夹）。没列出来的都算主窗口。

    每个进程都带着 CODEX_HOME，主程序退出后也认得出；环境变量只在内存里比对，不保存也不外传。
    """
    homes = [h for _, h in windows()]
    if not homes:
        return {}
    try:
        out = subprocess.run(["/bin/ps", "-axEww", "-o", "pid=,ppid=,command="], capture_output=True, timeout=10, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        raise AccountError("没能分清哪些程序属于哪个窗口，已停止")
    marks = [(h, re.compile(rf" CODEX_HOME={re.escape(h)}/?(?: |$)|--user-data-dir={re.escape(h)}/")) for h in homes]
    parent, own = {}, {}
    for line in out.splitlines():
        r = line.split(None, 2)
        if len(r) == 3 and r[0].isdecimal() and r[1].isdecimal():
            parent[int(r[0])] = int(r[1])
            home = next((h for h, m in marks if m.search(r[2])), None)
            if home:
                own[int(r[0])] = home
    for pid in parent:
        seen, at = [], pid
        while at in parent and at not in own and at not in seen:
            seen.append(at)
            at = parent[at]
        if at in own:
            own.update(dict.fromkeys(seen, own[at]))
    return own


def running(home=None):
    """返回仍在使用登录信息的程序，默认只看主窗口。查不出来就当作有，不冒险。"""
    try:
        out = subprocess.run(["/bin/ps", "-axo", "pid=,comm="], capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        raise AccountError("没能检查 Codex 是否在运行，已停止换号")
    names, mine = set(), owners()
    for pid, line in (r for r in (x.split(None, 1) for x in out.splitlines()) if len(r) == 2):
        if mine.get(int(pid)) != home:
            continue
        line = line.strip()
        app = next((a for a in APPS if line.startswith(a + "/")), None)
        if app:
            names.add(Path(app).stem)
        elif os.path.basename(line) == "codex":
            names.add("Codex 后台服务（到“体检”页一键关掉）" if "/app-server-daemon/" in line else "终端或编辑器里的 Codex")
    return sorted(names)


def managers():
    out = subprocess.run(["/bin/ps", "-axo", "comm="], capture_output=True, text=True, timeout=5).stdout
    return [n for n, p in (("Cockpit Tools", "/cockpit-tools"), ("CC Switch", "/cc-switch")) if any(l.strip().endswith(p) for l in out.splitlines())]


def check_supported():
    try:
        with open(CODEX / "config.toml", "rb") as f:
            mode = tomllib.load(f).get("cli_auth_credentials_store", "file")
    except FileNotFoundError:
        mode = "file"
    except (OSError, ValueError):
        raise AccountError("读不懂 Codex 的配置文件，已停止换号")
    if mode != "file":
        raise AccountError("你的 Codex 把登录信息存在钥匙串里，目前只支持存在文件里的情况")
    if auth_file().is_symlink():
        raise AccountError("登录文件是一个链接，可能由其他工具管理，已停止换号")


# ---------- 账号库 ----------
def profile(aid):
    if not re.fullmatch(r"[0-9a-f]{16}", aid or ""):
        raise AccountError("没有这个账号")
    return folder("accounts") / (aid + ".json")


def state(): return load_json(STORE / "state.json", {})


def update_state(**kw):
    folder()
    save_json(STORE / "state.json", {**state(), **kw})


def save_profile(data):
    who = identify(data)
    path = profile(who["id"])
    atomic_write(path, data)
    if read(path) != data:
        raise AccountError("保存登录信息后核对不一致")
    return who


def backup(data, aid):
    d = folder("backups")
    path = d / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{aid}.json"
    atomic_write(path, data)
    if read(path) != data:
        raise AccountError("备份后核对不一致，已停止换号")
    for old in sorted(d.glob("*.json"))[:-KEEP_BACKUPS]:
        old.unlink()
    return path


# ---------- 切换 ----------
_lock = threading.Lock()


def switch(aid, limits=None):
    if not _lock.acquire(blocking=False):
        raise AccountError("正在换号，请稍等")
    try:
        check_supported()
        folder()
        with locked(STORE / "toolbox.lock"), locked(CODEX / "auth.lock"):
            return _switch(aid, limits)
    except OSError as e:
        raise AccountError(f"读写文件失败（{e.strerror or type(e).__name__}），登录没有改动") from e
    finally:
        _lock.release()


def ensure_stopped():
    names = running()
    if names:
        raise AccountError("请先退出：" + "、".join(names))


def _switch(aid, limits):
    ensure_stopped()
    new = read(profile(aid))
    if new is None:
        raise AccountError("没有保存这个账号的登录信息")
    target = identify(new)
    if target["id"] != aid:
        raise AccountError("保存的登录信息和账号对不上，已停止换号")
    old, who = current()
    if who and who["id"] == aid:
        raise AccountError("现在用的就是这个账号")
    kept = None
    if old is not None:
        kept = backup(old, who["id"])
        save_profile(old)  # 令牌会自动更新，切走前必须保存最新的一份
    # 替换前再确认一次：这期间没有别的程序改过登录，也没有 Codex 启动
    ensure_stopped()
    if read(auth_file()) != old:
        raise AccountError("登录文件刚被其他程序改过，已停止换号")
    save_json(STORE / "pending.json", {"old": sha(old), "new": sha(new), "from": who and who["id"], "to": aid})
    try:
        atomic_write(auth_file(), new)
        verify(new, aid)
        s = state()
        seen = {**s.get("limits", {})}
        if who and limits:
            seen[who["id"]] = limits
        update_state(previous=who and who["id"], active=aid, since=now(), limits=seen)
    except BaseException as e:
        rollback(old, new)
        (STORE / "pending.json").unlink(missing_ok=True)
        if not isinstance(e, Exception):
            raise
        raise AccountError("切换没有成功，已退回原来的账号") from e
    (STORE / "pending.json").unlink(missing_ok=True)
    return {**target, "backup": bool(kept)}


def verify(data, aid):
    got = read(auth_file())
    if got != data or identify(got)["id"] != aid:
        raise AccountError("替换后核对不一致")


def rollback(old, new):
    now_data = read(auth_file())
    if now_data == old:
        return
    if now_data != new:
        raise AccountError("切换中途有其他程序改了登录文件。为避免覆盖，我没有再动它；原来的登录已在备份里")
    try:
        if old is None:
            auth_file().unlink()
        else:
            atomic_write(auth_file(), old)
        if read(auth_file()) != old:
            raise OSError("核对不一致")
    except OSError as e:
        raise AccountError("切换失败，自动退回也失败了。原来的登录已保存在备份里，请先不要打开 Codex") from e


def undo(limits=None):
    prev = state().get("previous")
    if not prev:
        raise AccountError("还没有可以退回的账号")
    return switch(prev, limits)


def recover():
    """上次切换时程序被强行关闭：文件只可能是旧的或新的，按实际内容补记录。"""
    for d in glob.glob(str(STORE / "login-*")) + glob.glob(str(STORE / "config-*-tmp")):
        shutil.rmtree(d, ignore_errors=True)
    p = load_json(STORE / "pending.json", None)
    if not p:
        return
    if sha(read(auth_file())) == p["new"]:
        update_state(previous=p["from"], active=p["to"], since=now())
    (STORE / "pending.json").unlink(missing_ok=True)


def remove(aid):
    with _lock:
        path = profile(aid)
        _, who = current()
        if who and who["id"] == aid:
            raise AccountError("这是正在使用的账号，不能移除")
        if not path.exists():
            raise AccountError("没有这个账号")
        path.unlink()
        for f in folder("backups").glob(f"*-{aid}.json"):
            f.unlink()
        s = state()
        s.get("limits", {}).pop(aid, None)
        update_state(limits=s.get("limits", {}), previous=None if s.get("previous") == aid else s.get("previous"))


# ---------- 添加账号：用官方 codex login，在独立的临时目录里登录 ----------
_login = {"proc": None, "dir": None, "status": "idle", "message": ""}
_login_lock = threading.Lock()


def codex_bin():
    for p in (os.environ.get("TOOLBOX_CODEX"), shutil.which("codex"), str(HOME / ".local/bin/codex"), "/opt/homebrew/bin/codex"):
        if p and os.access(p, os.X_OK):
            return p
    raise AccountError("没有找到 codex 命令")


def login_start(store=None):
    """store：登录成功后怎么保存，返回给用户看的话；默认加进账号列表。"""
    with _login_lock:
        if _login["proc"] and _login["proc"].poll() is None:
            return
        exe = codex_bin()
        folder()
        d = tempfile.mkdtemp(prefix="login-", dir=STORE)
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_ACCESS_TOKEN", "CODEX_API_KEY")}
        with open(os.path.join(d, "output.txt"), "wb") as out:
            proc = subprocess.Popen([exe, "login", "-c", 'cli_auth_credentials_store="file"'], env={**env, "CODEX_HOME": d},
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=d)
        _login.update(proc=proc, dir=d, status="waiting", message="")
        threading.Thread(target=login_wait, args=(proc, d, store or add), daemon=True).start()


def add(data):
    _, using = current()
    who = identify(data)
    if using and using["id"] == who["id"]:
        return "这就是正在使用的账号，不用再添加"
    save_profile(data)
    return "已添加 " + who["email"]


def login_wait(proc, d, store=add, timeout=600):
    status, message = "failed", "登录没有完成"
    try:
        code = proc.wait(timeout)
        data = read(os.path.join(d, "auth.json"))
        if code == 0 and data:
            with _lock:
                message = store(data)
            status = "done"
        elif _login["status"] == "cancelled":
            status, message = "cancelled", "已取消"
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        message = "等了 10 分钟没有完成，已停止"
    except (AccountError, OSError) as e:
        message = str(e) if isinstance(e, AccountError) else "保存登录信息失败"
    finally:
        shutil.rmtree(d, ignore_errors=True)
        with _login_lock:
            if _login["proc"] is proc:
                _login.update(status=status, message=message, proc=None, dir=None)


def login_cancel():
    with _login_lock:
        if _login["proc"] and _login["proc"].poll() is None:
            _login["status"] = "cancelled"
            _login["proc"].terminate()


def login_status():
    with _login_lock:
        url = None
        if _login["status"] == "waiting" and _login["dir"]:
            m = re.search(rb"https://auth\.openai\.com/\S+", read(os.path.join(_login["dir"], "output.txt")) or b"")
            url = m and m.group().decode("ascii", "ignore")
        return {"status": _login["status"], "message": _login["message"], "url": url}


# ---------- 给页面的信息 ----------
def overview():
    _, who = current()
    s, saved = state(), []
    for f in sorted((STORE / "accounts").glob("*.json")) if (STORE / "accounts").exists() else []:
        try:
            a = identify(f.read_bytes())
        except (AccountError, OSError):
            saved.append({"id": f.stem, "email": "登录信息已损坏", "plan": None, "broken": True})
            continue
        if not who or a["id"] != who["id"]:
            saved.append({**a, "limits": (s.get("limits") or {}).get(a["id"])})
    prev = s.get("previous")
    ids = {a["id"] for a in saved if not a.get("broken")}
    return {"current": who, "saved": saved, "previous": prev if prev in ids and who and s.get("active") == who["id"] else None,
            "since": s.get("since") if who and s.get("active") == who["id"] else None}
