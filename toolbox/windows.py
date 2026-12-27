"""另开一个 Codex 窗口：用独立的文件夹启动，登录、聊天记录和设置都和主窗口分开。思路参考 Cockpit Tools。

同一份登录只放在一个地方，放两处会互相顶掉：给窗口 2 用时从账号列表挪过去，不用了再放回来。
文件夹是 ~/.codex-2，里面有这里放的记号；没有记号的同名文件夹一概不碰。
提示词、技能和规则链接到主窗口，改一次两边都生效；设置在新建时复制一份。
路径要短：Codex 会在里面建本机通信用的文件，路径太长就建不了。
"""
import contextlib, os, secrets, shutil, subprocess, tempfile, threading, time, tomllib
from datetime import datetime
from pathlib import Path

import accounts as A
import apps as P
from accounts import AccountError

NAME = "窗口 2"
MARK = ".wrangler-deck"
SHARED = ("AGENTS.md", "skills", "rules")
SECRETS = ("auth.json", ".credentials.json", "window")  # window 是软件自己的数据，里面有网页登录
TRASH = "/usr/bin/trash"
START, STEADY = 20, 2.5
_lock = threading.Lock()


def home(): return Path(os.environ.get("TOOLBOX_WINDOW") or A.HOME / ".codex-2")
def book(): return A.STORE / "windows.json"
def short(path): return str(path).replace(str(A.HOME), "~", 1)


@contextlib.contextmanager
def alone():
    if not _lock.acquire(blocking=False):
        raise AccountError(NAME + " 正在处理上一个操作，请稍等")
    try:
        yield
    except (OSError, subprocess.SubprocessError) as e:
        raise AccountError(f"操作没有完成（{getattr(e, 'strerror', None) or type(e).__name__}），主窗口没有改动") from e
    finally:
        _lock.release()


def ours(d, token):
    return d.is_dir() and not d.is_symlink() and bool(token) and A.read(d / MARK) == token.encode()


def record():
    """这个窗口的记录；文件夹没了或记号对不上，就当作没有。"""
    rows = A.load_json(book(), [])
    w = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
    return w if w and ours(Path(w.get("home", "")), w.get("token")) else None


def need():
    w = record()
    if not w:
        raise AccountError("还没有" + NAME)
    return w, Path(w["home"])


def keep(w):
    A.folder()
    A.save_json(book(), [w] if w else [])


# ---------- 新建 ----------
def share(d):
    """链接到主窗口的同一份内容；窗口里已经有自己的，就不动。"""
    for name in SHARED:
        src, dst = A.CODEX / name, d / name
        if not os.path.lexists(dst) and (name == "AGENTS.md" or src.is_dir()):
            dst.symlink_to(src)


def create():
    with alone():
        if record():
            raise AccountError(NAME + " 已经建好了")
        config = A.read(A.CODEX / "config.toml")
        try:
            mode = tomllib.loads((config or b"").decode()).get("cli_auth_credentials_store", "file")
        except ValueError:
            raise AccountError("读不懂 Codex 的配置文件，没有新建窗口")
        if mode != "file":
            raise AccountError("你的 Codex 把登录信息存在钥匙串里，两个窗口会共用登录，所以不能新建")
        d = home()
        if os.path.lexists(d):
            raise AccountError(f"{short(d)} 已经存在，不是这里建的，所以没有动它")
        token = secrets.token_hex(16)
        # 先在旁边准备好，再一次性改名；中途出错不会留下半成品
        tmp = Path(tempfile.mkdtemp(prefix=".codex-new-", dir=d.parent))
        try:
            A.atomic_write(tmp / MARK, token.encode())
            if config is not None:
                A.atomic_write(tmp / "config.toml", config)
            share(tmp)
            os.rename(tmp, d)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        keep({"name": NAME, "home": str(d), "token": token, "made": A.now()})


# ---------- 账号 ----------
def give_back(data, but=None):
    """把窗口用过的登录放回账号列表；返回撤销的办法。主窗口正在用的、马上要换上的就不放。"""
    try:
        who = data and A.identify(data)
    except AccountError:
        who = None      # 已损坏，放回去也用不了
    _, using = A.current()
    if not who or who["id"] in (but, using and using["id"]):
        return lambda: None
    path = A.profile(who["id"])
    before = A.read(path)
    A.save_profile(data)
    return lambda: A.atomic_write(path, before) if before is not None else path.unlink(missing_ok=True)


def put(w, d, data):
    """换上这份登录，原来的放回账号列表。中途出错就都恢复原样。"""
    with A.locked(d / "auth.lock"):
        undo = give_back(A.read(d / "auth.json"), A.identify(data)["id"])
        try:
            A.atomic_write(d / "auth.json", data)
            if A.read(d / "auth.json") != data:
                raise AccountError("保存登录信息后核对不一致")
        except BaseException:
            undo()
            raise
    keep({**w, "since": A.now()})


def use(aid):
    """给窗口 2 用一个已经保存的账号。"""
    with A._lock, alone():
        w, d = need()
        busy(d, "换账号")
        with A.locked(A.folder() / "toolbox.lock"):
            path = A.profile(aid)
            data = A.read(path)
            if data is None:
                raise AccountError("没有保存这个账号的登录信息")
            who, (_, using) = A.identify(data), A.current()
            if who["id"] != aid:
                raise AccountError("保存的登录信息和账号对不上，没有改动")
            if using and using["id"] == aid:
                raise AccountError(f"{who['email']} 是主窗口正在用的账号，{NAME} 请选另一个")
            put(w, d, data)
            path.unlink()
    return {"email": who["email"]}


def recover():
    """上次挪到一半程序就关了：两处一模一样时，只留窗口 2 的。"""
    w = record()
    data = w and A.read(Path(w["home"]) / "auth.json")
    if data:
        with contextlib.suppress(AccountError):
            path = A.profile(A.identify(data)["id"])
            if A.read(path) == data:
                path.unlink()


def busy(d, what):
    names = A.running(str(d))
    if names:
        raise AccountError(f"{NAME} 还开着，请先关闭，再{what}")


def login():
    with alone():
        _, d = need()
        busy(d, "登录")
        A.login_start(store)


def store(data):
    """新登录的账号直接存进窗口 2，不进主窗口的账号列表。"""
    who, (_, using) = A.identify(data), A.current()
    if using and using["id"] == who["id"]:
        raise AccountError(f"{who['email']} 是主窗口正在用的账号，{NAME} 请登录另一个")
    with _lock:     # 等前一个操作做完，不能让刚完成的登录白费
        w, d = need()
        busy(d, "登录")
        put(w, d, data)
    return f"{NAME} 已登录 {who['email']}"


# ---------- 打开和关闭 ----------
def started(app, d): return [pid for pid, path in P.inside(app, str(d)) if os.path.dirname(path) == app + "/Contents/MacOS"]


def open_window(app):
    with alone():
        _, d = need()
        if A.read(d / "auth.json") is None:
            raise AccountError(NAME + " 还没有账号，请先选一个")
        if started(app, d):
            raise AccountError(NAME + " 已经开着")
        share(d)
        launch(app, d)


def launch(app, d):
    """Codex 的底层在读环境变量之前就会找已经开着的窗口，所以文件夹要用参数再说一次。"""
    data = d / "window"
    data.mkdir(mode=0o700, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CODEX_", "OPENAI_"))}
    subprocess.run(["/usr/bin/open", "-n", "-a", app, "--env", f"CODEX_HOME={d}", "--env", f"CODEX_ELECTRON_USER_DATA_PATH={data}",
                    "--args", f"--user-data-dir={data}"], check=True, timeout=15, env=env)
    end, since = time.time() + START, None
    while time.time() < end:
        # 不支持多开时，它会闪一下就把自己交给主窗口，所以要多看一会儿
        since = (since or time.time()) if started(app, d) else None
        if since and time.time() - since >= STEADY:
            return
        time.sleep(0.25)
    raise AccountError(NAME + " 没有打开，主窗口不受影响。可能是 Codex 更新后不再支持这样多开")


def close(app):
    with alone():
        _, d = need()
        P.quit_app(app, NAME, str(d), "请到那个窗口里处理后再试")


# ---------- 删除 ----------
def remove():
    """登录放回账号列表；聊天记录和设置放进废纸篓，还能找回来。"""
    with A._lock, alone():
        w, d = need()
        busy(d, "删除")
        base = f"Codex {NAME}（删除于 {datetime.now():%Y-%m-%d %H.%M.%S}）"
        out = d.parent / base   # 改成看得见的名字，不然在废纸篓里找不到
        # login- 开头的文件夹，程序下次启动时会自动清掉
        hold = Path(tempfile.mkdtemp(prefix="login-", dir=A.folder()))
        moved, undo = [], give_back(A.read(d / "auth.json"))
        try:
            for name in SECRETS:
                if os.path.lexists(d / name):
                    os.rename(d / name, hold / name)
                    moved.append(name)
            os.rename(d, out)
            try:
                subprocess.run([TRASH, str(out)], check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except BaseException:
                if out.exists():
                    os.rename(out, d)
                raise
        except BaseException as e:
            for name in moved if d.exists() else ():
                os.rename(hold / name, d / name)
            undo()
            shutil.rmtree(hold, ignore_errors=True)
            if isinstance(e, (OSError, subprocess.SubprocessError)):
                raise AccountError(f"没能放进废纸篓，{NAME} 没有删除") from e
            raise
        keep(None)
        shutil.rmtree(hold, ignore_errors=True)
        return {"trash": base}


# ---------- 给页面的信息 ----------
def shared(d): return [n for n in SHARED if (A.CODEX / n).exists() and os.path.realpath(d / n) == os.path.realpath(A.CODEX / n)]


def overview():
    w = record()
    if not w:
        return None
    d, out = Path(w["home"]), {"name": w["name"], "home": short(w["home"]), "since": w.get("since"), "account": None, "error": None}
    data = A.read(d / "auth.json")
    if data:
        try:
            out["account"] = A.identify(data)
        except AccountError as e:
            out["error"] = str(e)
    own = [n for n in SHARED if (A.CODEX / n).exists() and n not in shared(d)]
    return {**out, "running": A.running(str(d)), "ownPrompt": "AGENTS.md" in own, "ownSkills": "skills" in own}
