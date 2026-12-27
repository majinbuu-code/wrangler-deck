"""全局提示词：保存多套，选一套给 Codex 或 Antigravity 用。

Codex 读 ~/.codex/AGENTS.md，Antigravity 读 ~/.gemini/GEMINI.md。
顺序：检查 → 备份并核对 → 确认文件没被别处改过 → 原子替换 → 核对 → 出错退回。
“正在使用”只看文件内容和哪一套完全一样，不另外记，所以在别处改了文件也不会显示错。
"""
import contextlib, os, stat, uuid
from datetime import datetime
from pathlib import Path

import accounts as A
from accounts import AccountError as PromptError

GEMINI = Path(os.environ.get("TOOLBOX_GEMINI") or A.HOME / ".gemini")
NAMES = {"codex": "Codex", "antigravity": "Antigravity"}
LIMIT = 24000  # Antigravity 每份规则最多 24,000 字节，超出会被截掉；两边用同一个上限
KEEP_BACKUPS, MAX_ITEMS = 20, 100


def target(app): return {"codex": A.CODEX / "AGENTS.md", "antigravity": GEMINI / "GEMINI.md"}[app]
def library(): return A.STORE / "prompts.json"
def last(): return A.STORE / "prompts-last.json"


def items():
    """读不懂时要停下来，不能当成空的，否则下次保存会盖掉全部提示词。"""
    data = A.read(library())
    if data is None:
        return []
    out = A.load_json(library(), None)
    if not isinstance(out, list) or not all(isinstance(x, dict) and all(isinstance(x.get(k), str) for k in ("id", "name", "text")) for x in out):
        raise PromptError("读不懂 Wrangler Deck 保存的提示词，没有改动")
    return out


def text_of(app):
    data = A.read(target(app))
    try:
        return None if data is None else data.decode("utf-8")
    except UnicodeDecodeError:
        raise PromptError(f"读不懂 {NAMES[app]} 的提示词文件，没有改动")


def using(app, lib, text):
    return next((x["id"] for x in lib if x["text"] == text), None) if text and text.strip() else None


def overview():
    lib, apps = items(), {}
    for app, name in NAMES.items():
        path, error, text = target(app), "", None
        try:
            text = text_of(app)
        except (PromptError, OSError) as e:
            error = str(e) if isinstance(e, PromptError) else "读取失败"
        used = using(app, lib, text)
        apps[app] = {"file": str(path).replace(str(A.HOME), "~", 1), "using": used, "error": error,
                     "other": text if text and text.strip() and not used else None, "warning": overridden(app)}
    undo = A.load_json(last(), None)
    return {"items": lib, "apps": apps, "limit": LIMIT, "undo": undo["label"] if undo else None}


def overridden(app):
    f = A.CODEX / "AGENTS.override.md"
    with contextlib.suppress(OSError):
        if app == "codex" and f.is_file() and f.read_bytes().strip():
            return "Codex 现在优先读 AGENTS.override.md，这里的提示词不会生效"
    return ""


def clean(name, text, lib, pid=None):
    name = " ".join(name.split()) if isinstance(name, str) else ""
    if not name or len(name) > 40:
        raise PromptError("请起一个 40 字以内的名字")
    if any(x["name"] == name and x["id"] != pid for x in lib):
        raise PromptError("已经有同名的提示词，换个名字吧")
    if not isinstance(text, str) or not text.strip():
        raise PromptError("内容是空的，没有保存")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise PromptError("内容里有不能保存的字符")
    if "\0" in text:
        raise PromptError("内容里有不能保存的字符")
    if size > LIMIT:
        raise PromptError(f"内容太长（{size:,} 字节），最多 {LIMIT:,} 字节")
    if any(x["text"] == text and x["id"] != pid for x in lib):
        raise PromptError("已经有内容完全一样的提示词")
    return name, text


def free_name(lib, base):
    names = {x["name"] for x in lib}
    return next(n for n in [base] + [f"{base} {i}" for i in range(2, MAX_ITEMS + 3)] if n not in names)


def backup(app, text):
    d = A.folder("prompt-backups")
    path, data = d / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{app}.md", text.encode("utf-8")
    A.atomic_write(path, data)
    if A.read(path) != data:
        raise PromptError("备份后核对不一致，没有改动")
    for f in sorted(d.glob(f"*-{app}.md"))[:-KEEP_BACKUPS]:
        f.unlink()


def put(app, text, mode):
    path = target(app)
    if text is None:
        path.unlink(missing_ok=True)
    else:
        A.atomic_write(path, text.encode("utf-8"))
        os.chmod(path, mode)


def commit(old_lib, new_lib, files, label):
    """files：{应用: 新内容，None 表示不用提示词}。要么全部改好，要么全部退回。"""
    if len(new_lib) > MAX_ITEMS:
        raise PromptError(f"最多保存 {MAX_ITEMS} 套提示词")
    before, modes = {}, {}
    for app in files:
        path = target(app)
        if path.is_symlink():
            raise PromptError(f"{NAMES[app]} 的提示词文件是一个链接，可能由其他工具管理，没有改动")
        if not path.parent.is_dir():
            raise PromptError(f"没有找到 {NAMES[app]} 的设置文件夹")
        before[app] = text_of(app)
        modes[app] = stat.S_IMODE(path.stat().st_mode) if before[app] is not None else 0o644
        if before[app] is not None:
            backup(app, before[app])
    old_last, touched = A.read(last()), []
    try:
        for app, text in files.items():
            if text_of(app) != before[app]:
                raise PromptError(f"{NAMES[app]} 的提示词刚被其他程序改过，没有改动。请再试一次")
            touched.append(app)
            put(app, text, modes[app])
            if text_of(app) != text:
                raise PromptError("替换后核对不一致")
        A.save_json(library(), new_lib)
        if label:
            A.save_json(last(), {"label": label, "before": old_lib, "after": new_lib,
                                 "files": {a: {"before": before[a], "after": files[a]} for a in files}})
        else:
            last().unlink(missing_ok=True)
    except BaseException as e:
        stuck = []
        for app in touched:
            try:
                if text_of(app) not in (before[app], files[app]):
                    stuck.append(NAMES[app])  # 又被别人改了，不覆盖
                    continue
                put(app, before[app], modes[app])
            except (OSError, PromptError):
                stuck.append(NAMES[app])
        try:
            A.save_json(library(), old_lib)
            A.atomic_write(last(), old_last) if old_last is not None else last().unlink(missing_ok=True)
        except OSError:
            stuck.append("Wrangler Deck 里的提示词")
        if stuck:
            raise PromptError(f"修改没有成功，{'、'.join(stuck)}也没能自动恢复。备份在 {A.STORE / 'prompt-backups'}") from e
        if not isinstance(e, Exception) or isinstance(e, PromptError):
            raise
        raise PromptError("修改没有成功，已恢复原样") from e


@contextlib.contextmanager
def session():
    try:
        A.folder()
        with A.locked(A.STORE / "toolbox.lock"):
            yield items()
    except OSError as e:
        raise PromptError(f"读写文件失败（{e.strerror or type(e).__name__}），没有改动") from e


def find(lib, pid):
    x = next((x for x in lib if x["id"] == pid), None)
    if not x:
        raise PromptError("这套提示词已经不在了，请刷新页面")
    return x


def save(pid, name, text):
    """改的是正在使用的那套时，同时更新对应的应用。"""
    with session() as lib:
        old = find(lib, pid) if pid else None
        name, text = clean(name, text, lib, pid)
        if old and (old["name"], old["text"]) == (name, text):
            return {"id": pid, "apps": []}
        apps = [a for a in NAMES if old and old["text"] != text and using(a, lib, text_of(a)) == pid]
        new = {"id": pid or uuid.uuid4().hex[:12], "name": name, "text": text}
        commit(lib, [new if x["id"] == pid else x for x in lib] if old else [*lib, new], {a: text for a in apps}, f"保存“{name}”")
        return {"id": new["id"], "apps": [NAMES[a] for a in apps]}


def use(app, pid):
    """pid 为空表示不用提示词。原来的内容如果没存过，先收进工具箱，不会丢。"""
    if app not in NAMES:
        raise PromptError("不认识这个应用")
    with session() as lib:
        name = f"“{find(lib, pid)['name']}”" if pid else ""
        return _choose(lib, {app: pid}, f"{NAMES[app]} 换成{name}" if pid else f"{NAMES[app]} 停用提示词")


def choose(picks, label):
    """同时给几个应用换提示词，要么都换好，要么都不换。"""
    with session() as lib:
        return _choose(lib, picks, label)


def _choose(lib, picks, label):
    out, files, kept = lib, {}, None
    for app, pid in picks.items():
        new, now = find(lib, pid) if pid else None, text_of(app)
        if new and now == new["text"] or not new and now is None:
            continue
        if now and now.strip() and not using(app, out, now):
            kept = free_name(out, f"{NAMES[app]} 原来的提示词")
            out = [*out, {"id": uuid.uuid4().hex[:12], "name": kept, "text": now}]
        files[app] = new["text"] if new else None
    if files:
        commit(lib, out, files, label)
    return {"kept": kept}


def remove(pid):
    with session() as lib:
        x = find(lib, pid)
        busy = [NAMES[a] for a in NAMES if using(a, lib, text_of(a)) == pid]
        if busy:
            raise PromptError(f"{' 和 '.join(busy)} 正在用这套，先停用或换一套再删除")
        commit(lib, [y for y in lib if y["id"] != pid], {}, f"删除“{x['name']}”")
        return {}


def undo():
    with session() as lib:
        u = A.load_json(last(), None)
        if not u:
            raise PromptError("没有可以撤销的修改")
        if lib != u["after"] or any(text_of(a) != f["after"] for a, f in u["files"].items()):
            raise PromptError("之后内容又被改过，为免覆盖，没有撤销")
        commit(lib, u["before"], {a: f["before"] for a, f in u["files"].items()}, None)
        return {"label": u["label"]}
