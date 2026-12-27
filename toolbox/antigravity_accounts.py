"""Antigravity 换号：只替换 macOS 钥匙串里的登录，不碰会话和其他设置。

Antigravity 有两个登录位置：个人登录（antigravity）和统一登录（antigravity-unified）。
~/.gemini/antigravity-unified-session 这个空文件存在时用统一登录，否则用个人登录。
账号是哪种登录，就写哪个位置，再同步这个标记；另一个位置不动。规则和 Cockpit Tools 相同。

顺序：确认 Antigravity 已退出 → 加锁 → 备份并核对 → 替换 → 读回核对 → 出错退回。
桌面版还有两处跟着账号走的小记录（credential-user-scope 和上次登录名），一起备份、一起退回。
只支持存在钥匙串里的登录。遇到存在文件里的就停下，不猜。任何接口都不返回令牌。
"""
import base64, contextlib, json, os, re, shutil, subprocess, tempfile, threading, time
from datetime import datetime
from pathlib import Path

import accounts as A
import antigravity as G
from accounts import AccountError

APP = "/Applications/Antigravity.app"
PROFILE = Path(os.environ.get("TOOLBOX_AG_PROFILE") or A.HOME / "Library/Application Support/Antigravity")
KEYCHAIN = os.environ.get("TOOLBOX_KEYCHAIN")  # 只有测试时才指定，平时用系统默认钥匙串
SERVICE, PREFIX = "gemini", "go-keyring-base64:"
PERSONAL, UNIFIED = "antigravity", "antigravity-unified"
LIMIT = 4000  # security 命令一行最多 4096 个字符，超过会被截断
NAME_KEYS = ("jetski.onboarding.lastLoginUsername", "agy.onboarding.lastLoginUsername")
CLI_TOKEN = ".gemini/antigravity-cli/antigravity-oauth-token"
# 出现这些文件，说明登录信息不只在钥匙串里
OTHER_STORES = ("jetski-standalone-oauth-token", "jetski-standalone-oauth-token-unified", "jetski-standalone-oauth-token-unified-session",
                "antigravity-cli/antigravity-oauth-token", "antigravity-cli/antigravity-oauth-token-unified", "antigravity-cli/antigravity-oauth-token-unified-session")
_lock = threading.Lock()


# ---------- 钥匙串 ----------
def security(args, text=None):
    try:
        return subprocess.run(["/usr/bin/security", *args], input=text, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        raise AccountError("钥匙串没有响应")


def read_secret(user=PERSONAL):
    """返回一个位置里的登录信息（JSON 文本）；没有时返回 None。"""
    r = security(["find-generic-password", "-s", SERVICE, "-a", user, "-w", *([KEYCHAIN] if KEYCHAIN else [])])
    if r.returncode == 44:
        return None
    value = r.stdout.strip()
    if r.returncode or not value:
        raise AccountError("没能读取钥匙串里的 Antigravity 登录")
    try:
        return base64.b64decode(value[len(PREFIX):], validate=True).decode() if value.startswith(PREFIX) else value
    except ValueError:
        raise AccountError("钥匙串里的 Antigravity 登录格式不认识")


def command_for(text, user=UNIFIED):
    line = f"add-generic-password -U -s {SERVICE} -a {user} -w {PREFIX}{base64.b64encode(text.encode()).decode()}" + (f' "{KEYCHAIN}"' if KEYCHAIN else "") + "\n"
    if len(line) > LIMIT:
        raise AccountError("登录信息太长，钥匙串命令放不下，已停止换号")
    return line


def write_secret(text, user=PERSONAL):
    security(["-i"], command_for(text, user))  # 从标准输入传，令牌不会出现在进程列表里


def delete_secret(user):
    security(["delete-generic-password", "-s", SERVICE, "-a", user, *([KEYCHAIN] if KEYCHAIN else [])])


def marker(): return G.DATA / "antigravity-unified-session"


def read_slots():
    return {PERSONAL: read_secret(PERSONAL), UNIFIED: read_secret(UNIFIED), "unified": marker().is_file()}


def active(slots): return slots[UNIFIED if slots["unified"] else PERSONAL]


def set_marker(on):
    if on and not marker().exists():
        A.atomic_write(marker(), b"")
    elif not on:
        marker().unlink(missing_ok=True)


def slot_of(text): return UNIFIED if json.loads(text).get("unified") else PERSONAL


# ---------- 识别账号 ----------
def identify(text):
    try:
        d = json.loads(text)
        email = d.get("id_token_email") or (A.claims(d["id_token"]).get("email") if d.get("id_token") else "")
        if not d["token"]["refresh_token"]:
            raise KeyError
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise AccountError("Antigravity 的登录信息不完整，或格式不认识")
    return email or ""


def person(email): return {"id": A.sha(email.strip().lower().encode())[:16], "email": A.mask(email)}


def ask_email(env=None):
    """登录信息里没写邮箱时，问官方命令。"""
    r = G.run("login", "--status", env=env)
    m = re.search(r"[\w.+-]+@[\w.-]+\w", r.stdout + r.stderr)
    if r.returncode or not m:
        raise AccountError("没能确认这是哪个 Antigravity 账号")
    return m[0]


def current():
    text = active(read_slots())
    if text is None:
        return None, None
    return text, identify(text) or ask_email()


# ---------- 运行中的程序和支持范围 ----------
def running():
    try:
        out = subprocess.run(["/bin/ps", "-axo", "comm="], capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        raise AccountError("没能检查 Antigravity 是否在运行，已停止换号")
    names = set()
    for line in map(str.strip, out.splitlines()):
        if "/Antigravity IDE.app/" in line:
            names.add("Antigravity IDE")
        elif "/Antigravity.app/" in line:
            names.add("Antigravity")
        elif os.path.basename(line) == "agy":
            names.add("命令行 agy")
    return sorted(names)


def ensure_stopped():
    names = running()
    if names:
        raise AccountError("请先退出：" + "、".join(names))


def check_supported():
    timeout = G.DATA / "cache/antigravity-keyring-unavailable"
    try:
        recent = time.time() - timeout.stat().st_mtime < 3600
    except OSError:
        recent = False
    if recent or os.environ.get("AGY_CLI_FORCE_FILE_TOKEN_STORAGE") or any(os.path.lexists(G.DATA / f) for f in OTHER_STORES):
        raise AccountError("你的 Antigravity 把登录信息存在了别的地方，目前只支持存在钥匙串里的情况")
    if any(p.is_symlink() for p in (PROFILE, scope_file(), storage_file(), marker())):
        raise AccountError("Antigravity 的设置是一个链接，可能由其他工具管理，已停止换号")


# ---------- 桌面版跟着账号走的两处小记录 ----------
def scope_file(): return PROFILE / "credential-user-scope"
def storage_file(): return PROFILE / "app_storage.json"


def read_names():
    data = A.read(storage_file())
    try:
        d = json.loads(data) if data else {}
        return {k: d[k] for k in NAME_KEYS if isinstance(d.get(k), str)}
    except (ValueError, AttributeError, TypeError):
        raise AccountError("读不懂 Antigravity 的桌面设置，已停止换号")


def write_names(names):
    """只改已有的“上次登录名”，其余内容逐字保留。"""
    if not names or read_names() == names:
        return
    old = storage_file().read_text("utf-8")
    text = old
    for k, v in names.items():
        text, n = re.subn(re.escape(json.dumps(k)) + r'(\s*:\s*)"(?:[^"\\]|\\.)*"', lambda m: json.dumps(k) + m[1] + json.dumps(v), text)
        if n != 1:
            raise AccountError("Antigravity 的桌面设置和预期不一样")
    if json.loads(text) != {**json.loads(old), **names}:
        raise AccountError("Antigravity 的桌面设置和预期不一样")
    mode = storage_file().stat().st_mode & 0o777
    A.atomic_write(storage_file(), text.encode())
    os.chmod(storage_file(), mode)


def read_extras():
    data = A.read(scope_file())
    return {"scope": data.decode("latin-1") if data is not None else None, "names": read_names()}


def write_extras(x):
    if x["scope"] is None:
        scope_file().unlink(missing_ok=True)
    elif A.read(scope_file()) != x["scope"].encode("latin-1"):
        A.atomic_write(scope_file(), x["scope"].encode("latin-1"))
    write_names(x["names"])


# ---------- 账号库 ----------
def folder(name=""):
    A.folder("antigravity")
    return A.folder("antigravity/" + name) if name else A.STORE / "antigravity"


def state(): return A.load_json(A.STORE / "antigravity/state.json", {})
def pending(): return A.STORE / "antigravity/pending.json"


def update_state(**kw):
    A.save_json(folder() / "state.json", {**state(), **kw})


def profile(aid):
    if not re.fullmatch(r"[0-9a-f]{16}", aid or ""):
        raise AccountError("没有这个账号")
    return folder("accounts") / (aid + ".json")


def save(path, value):
    data = json.dumps(value).encode()
    A.atomic_write(path, data)
    if A.read(path) != data:
        raise AccountError("保存后核对不一致，已停止")


def save_profile(text, email):
    who = person(email)
    save(profile(who["id"]), {"email": email, "secret": text})
    return who


def load_profile(aid):
    d = A.load_json(profile(aid), None)
    try:
        email = d["email"]
        inside = identify(d["secret"])
        if person(email)["id"] != aid or (inside and inside.lower() != email.lower()):
            raise KeyError
        return d["secret"], email
    except (KeyError, TypeError, AttributeError):
        raise AccountError("保存的 Antigravity 登录信息不完整，请移除后重新添加")


def backup(slots, email, extras):
    d = folder("backups")
    path = d / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{person(email)['id']}.json"
    save(path, {"email": email, "slots": slots, "extras": extras})
    for old in sorted(d.glob("*.json"))[:-A.KEEP_BACKUPS]:
        old.unlink()
    return path


# ---------- 切换 ----------
def switch(aid):
    if not _lock.acquire(blocking=False):
        raise AccountError("正在换号，请稍等")
    try:
        with G._lock, A.locked(folder() / "switch.lock"):  # G._lock：换号时不让额度查询同时运行 agy
            result = _switch(aid)
            G._cache.clear()
            return result
    except OSError as e:
        raise AccountError(f"读写文件失败（{e.strerror or type(e).__name__}），已停止换号") from e
    finally:
        _lock.release()


def _switch(aid):
    check_supported()
    ensure_stopped()
    if not profile(aid).exists():
        raise AccountError("没有保存这个账号的登录信息")
    new, email = load_profile(aid)
    old, using = current()
    if old is None:
        raise AccountError("Antigravity 现在没有登录，请先登录一次再换号")
    who = person(using)
    if who["id"] == aid:
        raise AccountError("现在用的就是这个账号")
    slots, extras, user = read_slots(), read_extras(), slot_of(new)
    for text in (new, slots[PERSONAL], slots[UNIFIED]):  # 先确认每一份都写得回去，再动手
        text is not None and command_for(text)
    kept = backup(slots, using, extras)
    save_profile(old, using)  # 令牌会自动更新，切走前保存最新的一份
    ensure_stopped()
    if active(slots) != old or read_slots() != slots:
        raise AccountError("登录信息刚被其他程序改过，已停止换号")
    A.save_json(pending(), {"new": A.sha(new.encode()), "backup": kept.name, "from": who["id"], "to": aid})
    try:
        write_secret(new, user)
        set_marker(user == UNIFIED)
        if read_slots() != {**slots, user: new, "unified": user == UNIFIED}:
            raise AccountError("替换后核对不一致")
        write_extras({"scope": None, "names": {k: email for k in extras["names"]}})
        update_state(previous=who["id"], active=aid)
    except BaseException as e:
        rollback(slots, new, extras)
        pending().unlink(missing_ok=True)
        if not isinstance(e, Exception):
            raise
        raise AccountError("切换没有成功，已退回原来的账号") from e
    pending().unlink(missing_ok=True)
    return person(email)


def rollback(slots, new, extras):
    """退回失败时保留 pending.json，下次启动会再试一次。"""
    try:
        user = slot_of(new)
        now, old, other = read_secret(user), slots[user], PERSONAL if user == UNIFIED else UNIFIED
        if now not in (old, new) or read_secret(other) != slots[other]:
            pending().unlink(missing_ok=True)
            raise AccountError("切换中途有其他程序改了 Antigravity 登录。为避免覆盖，我没有再动它；原来的登录已在备份里")
        if now != old:
            write_secret(old, user) if old is not None else delete_secret(user)
        set_marker(slots["unified"])
        if read_slots() != slots:
            raise OSError("核对不一致")
        write_extras(extras)
    except AccountError as e:
        if "备份里" in str(e):
            raise
        raise AccountError("切换失败，自动退回也失败了。原来的登录已保存在备份里，请先不要打开 Antigravity") from e
    except OSError as e:
        raise AccountError("切换失败，自动退回也失败了。原来的登录已保存在备份里，请先不要打开 Antigravity") from e


def precheck(aid):
    """在退出应用之前，先在临时文件夹里用官方命令试这份登录：能不能用、额度能不能查到。"""
    check_supported()
    text, email = load_profile(aid) if profile(aid).exists() else (None, None)
    if text is None:
        raise AccountError("没有保存这个账号的登录信息")
    d = tempfile.mkdtemp(prefix="login-", dir=folder())
    try:
        path = Path(d) / (CLI_TOKEN + ("-unified" if slot_of(text) == UNIFIED else ""))
        path.parent.mkdir(parents=True, mode=0o700)
        if slot_of(text) == UNIFIED:
            path.with_name(path.name + "-session").touch(mode=0o600)
        A.atomic_write(path, text.encode())
        r = G.run("usage", "--json", env=isolated(d, slot_of(text) == UNIFIED))
        if r.returncode:
            raise AccountError(failure((r.stdout + r.stderr).encode()).replace("登录没有完成", "这个账号现在用不了，没有换号", 1))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    check_idle()


def check_idle():
    busy = G.busy()
    if busy:
        raise AccountError(f"Antigravity 有 {busy} 个会话正在运行，等它做完再换号")


def undo():
    prev = state().get("previous")
    if not prev:
        raise AccountError("还没有可以退回的账号")
    return switch(prev)


def recover():
    """上次换号时程序被强行关闭：一律退回原来的账号。登录后来又变过，就不再动。"""
    folder()
    for d in (A.STORE / "antigravity").glob("login-*"):
        shutil.rmtree(d, ignore_errors=True)
    p = A.load_json(pending(), None)
    if not p:
        return
    try:
        b = A.load_json(folder("backups") / os.path.basename(p["backup"]), None)
        new = A.load_json(profile(p["to"]), {}).get("secret")
        if b and new and A.sha(new.encode()) == p["new"]:
            ensure_stopped()
            rollback(b["slots"], new, b["extras"])
            update_state(previous=None, active=p["from"])
        pending().unlink(missing_ok=True)
    except (AccountError, OSError, KeyError, TypeError) as e:
        print("Antigravity 上次换号没有完成，这次也没能退回：", e if isinstance(e, AccountError) else type(e).__name__, flush=True)


def ready():
    """有没完成的换号时，先退回再允许新的操作。"""
    if pending().exists():
        with _lock:
            recover()
        if pending().exists():
            raise AccountError("上次换号没有完成。请先完全退出 Antigravity，再试一次")


def remove(aid):
    with _lock:
        path = profile(aid)
        _, using = current()
        if using and person(using)["id"] == aid:
            raise AccountError("这是正在使用的账号，不能移除")
        if not path.exists():
            raise AccountError("没有这个账号")
        path.unlink()
        for f in folder("backups").glob(f"*-{aid}.json"):
            f.unlink()
        if state().get("previous") == aid:
            update_state(previous=None)


# ---------- 添加账号：官方 agy login，在独立的临时目录里登录 ----------
_login = {"proc": None, "dir": None, "status": "idle", "message": ""}
_login_lock = threading.Lock()


def isolated(d, unified=False):
    """临时的用户目录加官方的“只用文件”开关，看不到也碰不到正在使用的登录。"""
    drop = re.compile(r"^(GEMINI|GOOGLE|AGY|ANTIGRAVITY|CLOUD_CODE)_")
    return {**{k: v for k, v in os.environ.items() if not drop.match(k)}, "HOME": d, "TMPDIR": d, "GEMINI_HOME": d + "/.gemini",
            "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "true",
            "AGY_UNIFIED_LOGIN": "1" if unified else "0"}  # 要和这份登录是同一种，否则官方程序会当成没登录


REASONS = (("verify your account", "Google 要求先验证这个账号"), ("not currently available in your location", "这个账号所在的地区不能用 Antigravity"), ("access_denied", "你在 Google 页面取消了授权"),
           ("invalid_grant", "Google 没有接受这次授权，请重新登录一次"), ("network", "连不上 Google，请检查网络后再试"), ("dial tcp", "连不上 Google，请检查网络后再试"),
           ("deadline exceeded", "连接 Google 超时，请检查网络后再试"), ("not eligible", "这个账号没有使用 Antigravity 的资格"))


def reason(output):
    return next((zh for en, zh in REASONS if en in output.decode("utf-8", "replace").lower()), None)


def failure(output):
    """把官方程序的报错带给用户，先去掉网址、邮箱和可能是令牌的长串。"""
    text = output.decode("utf-8", "replace")
    known = reason(output)
    if known:
        return "登录没有完成：" + known
    line = next((l.strip()[6:].strip() for l in reversed(text.splitlines()) if l.strip().startswith("Error:")), "")
    line = re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+|[\w./+=~-]{24,}", "…", line)[:200]
    return "登录没有完成。官方程序的提示：" + line if line else "登录没有完成"


def login_start():
    with _login_lock:
        if _login["proc"] and _login["proc"].poll() is None:
            return
        exe = G.binary()
        d = tempfile.mkdtemp(prefix="login-", dir=folder())
        with open(os.path.join(d, "output.txt"), "wb") as out:
            proc = subprocess.Popen([exe, "login"], env=isolated(d), stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=d)
        _login.update(proc=proc, dir=d, status="waiting", message="")
        threading.Thread(target=login_wait, args=(proc, d), daemon=True).start()


def login_wait(proc, d, timeout=600):
    status, message = "failed", "登录没有完成"
    try:
        code = proc.wait(timeout)
        data = A.read(os.path.join(d, CLI_TOKEN))
        if _login["status"] == "cancelled":
            status, message = "cancelled", "已取消"
        elif code:
            message = failure(A.read(os.path.join(d, "output.txt")) or b"")
        elif data is None:
            message = "登录完成了，但没有找到登录信息，可能是 Antigravity 的版本变了"
        else:
            text = data.decode().strip()
            command_for(text)
            email = identify(text) or ask_email(isolated(d))
            with _lock:
                _, using = current()
                same = bool(using) and person(using)["id"] == person(email)["id"]
                if not same:
                    save_profile(text, email)
            status, message = "done", "这就是正在使用的账号，不用再添加" if same else "已添加 " + A.mask(email)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        message = "等了 10 分钟没有完成，已停止"
    except (AccountError, OSError, ValueError) as e:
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
            m = re.search(rb"https://accounts\.google\.com/\S+", A.read(os.path.join(_login["dir"], "output.txt")) or b"")
            url = m and m.group().decode("ascii", "ignore")
        return {"status": _login["status"], "message": _login["message"], "url": url}


# ---------- 给页面的信息 ----------
def overview():
    _, using = current()
    who, s, saved = using and person(using), state(), []
    d = A.STORE / "antigravity/accounts"
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            a = person(load_profile(f.stem)[1])
        except AccountError:
            a = {"id": f.stem, "email": "登录信息已损坏", "broken": True}
        if not who or a["id"] != who["id"]:
            saved.append(a)
    prev, ids = s.get("previous"), {a["id"] for a in saved if not a.get("broken")}
    return {"current": who, "saved": saved, "previous": prev if prev in ids and who and s.get("active") == who["id"] else None, "managers": A.managers()}
