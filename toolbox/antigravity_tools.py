"""Antigravity 的 MCP 和插件开关：用官方命令 agy mcp / agy plugin 来开和关。

顺序：在临时文件夹的副本里运行官方命令 → 核对只有指定开关变了 → 备份 → 替换 → 核对 → 出错退回。
官方没有单个技能的开关，内置插件也不能用命令开关，这两种只显示状态。
"""
import copy, json, os, shutil, stat, tempfile, threading
from datetime import datetime
from pathlib import Path

import accounts as A
import antigravity as G
import antigravity_accounts as X
from accounts import AccountError as ToolError

FILES = {"mcp": "mcp_config.json", "plugin": "config.json"}
KEEP_BACKUPS = 10
_lock = threading.Lock()


def config(): return G.DATA / "config"
def state_file(): return X.folder() / "tools.json"
def undo_list(): return A.load_json(A.STORE / "antigravity/tools.json", {}).get("undo") or []


def parse(data):
    """空文件等于没有配置，Antigravity 自己就会留下空的 mcp_config.json。"""
    try:
        d = json.loads(data.decode("utf-8")) if data and data.strip() else {}
    except (ValueError, UnicodeDecodeError):
        d = None
    if not isinstance(d, dict) or not all(isinstance(d.get(k, {}), dict) and all(isinstance(v, dict) for v in d.get(k, {}).values()) for k in ("mcpServers", "plugins")):
        raise ToolError("读不懂 Antigravity 的配置文件，没有改动")
    return d


def read_files(): return {k: A.read(config() / f) for k, f in FILES.items()}


def installed():
    """官方命令列出的插件：{文件夹名: 信息}。开关按文件夹名记录。"""
    r = G.run("plugin", "list", "--json", env={**os.environ, "AGY_CLI_DISABLE_AUTO_UPDATE": "true"})
    try:
        if r.returncode:
            raise ValueError
        return {os.path.basename(p["path"].rstrip("/")): {**p, "enabled": bool(p["enabled"])} for p in json.loads(r.stdout)}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ToolError("没能读到 Antigravity 的插件列表")


def builtin_plugins(cfg):
    out = []
    for f in sorted((G.DATA / "antigravity/builtin/plugins").glob("*/plugin.json")):
        info, key = A.load_json(f, {}), f.parent.name
        out.append({"id": key, "name": info.get("displayName") or key, "enabled": cfg.get("plugins", {}).get(key, {}).get("enabled", not info.get("disabled"))})
    return out


def skill_files():
    found = [(f, False) for d in (config() / "skills", A.HOME / ".agents/skills") for f in sorted(d.glob("*/SKILL.md"))]
    return found + [(f, True) for f in sorted((G.DATA / "antigravity/builtin/skills").glob("*/SKILL.md"))]


def mcp_on(cfg, name): return not cfg["mcpServers"][name].get("disabled", False)


def is_on(cfgs, plugins, c):
    if c["kind"] == "mcp":
        return mcp_on(cfgs["mcp"], c["id"])
    return cfgs["plugin"].get("plugins", {}).get(c["id"], {}).get("enabled", plugins[c["id"]]["enabled"])


def without(cfgs, changes):
    """去掉这次要改的开关后剩下的全部内容，用来核对其他设置没有变。"""
    cfgs = copy.deepcopy(cfgs)
    for c in changes:
        if c["kind"] == "mcp":
            cfgs["mcp"]["mcpServers"][c["id"]].pop("disabled", None)
        else:
            plugins = cfgs["plugin"].get("plugins", {})
            plugins.get(c["id"], {}).pop("enabled", None)
            if not plugins.get(c["id"], True):
                del plugins[c["id"]]
            if not plugins:
                cfgs["plugin"].pop("plugins", None)
    return cfgs


def clean(changes, cfgs, plugins):
    if not isinstance(changes, list) or not 0 < len(changes) <= 200:
        raise ToolError("没有要修改的开关")
    known, out = {"mcp": cfgs["mcp"].get("mcpServers", {}), "plugin": plugins}, {}
    for c in changes:
        c = c if isinstance(c, dict) else {}
        kind, key, on = c.get("kind"), c.get("id"), c.get("enabled")
        # 必须先核对名字：停用一个不存在的 MCP，官方命令也会说成功
        if not (isinstance(kind, str) and isinstance(key, str) and key in known.get(kind, {}) and isinstance(on, bool)):
            raise ToolError("有的工具已经不在了，请刷新页面再试")
        out[kind, key] = {"kind": kind, "id": key, "enabled": on}
    return [c for c in out.values() if is_on(cfgs, plugins, c) != c["enabled"]]


def edit(old, changes, plugins):
    """在临时用户目录里运行官方命令，返回改好的内容。"""
    d = tempfile.mkdtemp(prefix="tools-", dir=X.folder())
    try:
        tmp = Path(d) / ".gemini/config"
        (tmp / "plugins").mkdir(parents=True, mode=0o700)
        for k, data in old.items():
            if data is not None:
                A.atomic_write(tmp / FILES[k], data)
        for c in changes:
            if c["kind"] == "plugin":
                os.symlink(plugins[c["id"]]["path"], tmp / "plugins" / c["id"])
        for c in changes:
            r = G.run(c["kind"], "enable" if c["enabled"] else "disable", "--", c["id"], env=X.isolated(d)) if c["kind"] == "mcp" else \
                G.run("plugin", "enable" if c["enabled"] else "disable", c["id"], env=X.isolated(d))
            if r.returncode:
                raise ToolError("Antigravity 不接受这个修改，配置没有改动")
        return {k: A.read(tmp / f) for k, f in FILES.items()}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def check(old, new, changes, plugins):
    a, b = ({k: parse(v) for k, v in x.items()} for x in (old, new))
    if without(a, changes) != without(b, changes):
        raise ToolError("这次修改会影响其他设置，已停止")
    if any(is_on(b, plugins, c) != c["enabled"] for c in changes):
        raise ToolError("有的开关没有改成功，配置没有改动")


def backup(old):
    d = X.folder("config-backups")
    path = d / f"{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    data = {FILES[k]: None if v is None else v.decode() for k, v in old.items()}
    A.save_json(path, data)
    if A.load_json(path, None) != data:
        raise ToolError("备份后核对不一致，配置没有改动")
    for f in sorted(d.glob("*.json"))[:-KEEP_BACKUPS]:
        f.unlink()


def put(kind, data, mode):
    path = config() / FILES[kind]
    if data is None:
        path.unlink(missing_ok=True)
        return
    A.atomic_write(path, data)
    os.chmod(path, mode)


def verify(want):
    if read_files() != want:
        raise ToolError("替换后核对不一致")


def apply(changes, undoing=False):
    if not _lock.acquire(blocking=False):
        raise ToolError("正在修改，请稍等")
    try:
        with A.locked(X.folder() / "tools.lock"):
            return _apply(changes, undoing)
    except OSError as e:
        raise ToolError(f"读写文件失败（{e.strerror or type(e).__name__}），配置没有改动") from e
    finally:
        _lock.release()


def _apply(changes, undoing):
    paths = {k: config() / f for k, f in FILES.items()}
    if config().is_symlink() or any(p.is_symlink() for p in paths.values()):
        raise ToolError("配置文件是一个链接，可能由其他工具管理，没有改动")
    old, plugins = read_files(), installed()
    modes = {k: stat.S_IMODE(p.stat().st_mode) if p.exists() else 0o600 for k, p in paths.items()}
    changes = clean(changes, {k: parse(v) for k, v in old.items()}, plugins)
    if not changes:
        if undoing:
            A.save_json(state_file(), {})
        return {"changed": 0}
    new = edit(old, changes, plugins)
    kinds = {c["kind"] for c in changes}
    new = {k: new[k] if k in kinds else old[k] for k in old}
    check(old, new, changes, plugins)
    backup(old)
    if read_files() != old:
        raise ToolError("配置刚被 Antigravity 或其他程序改过，没有改动。请再试一次")
    try:
        for k in sorted(kinds):
            put(k, new[k], modes[k])
        verify(new)
        A.save_json(state_file(), {} if undoing else {"undo": [{**c, "enabled": not c["enabled"]} for c in changes]})
    except BaseException as e:
        rollback(old, new, modes)
        if not isinstance(e, Exception):
            raise
        raise ToolError("修改没有成功，已恢复原来的配置") from e
    return {"changed": len(changes)}


def rollback(old, new, modes):
    now = read_files()
    if any(now[k] not in (old[k], new[k]) for k in old):
        raise ToolError("修改中途有其他程序改了配置。为避免覆盖，我没有再动它；原来的配置已备份")
    try:
        for k in old:
            if now[k] != old[k]:
                put(k, old[k], modes[k])
        verify(old)
    except (OSError, ToolError) as e:
        raise ToolError("修改失败，自动恢复也失败了。原来的配置已保存在备份里") from e


def undo():
    """只把上次改过的开关改回去，不会冲掉之后产生的其他设置。"""
    last = undo_list()
    if not last:
        raise ToolError("没有可以退回的修改")
    return apply(last, undoing=True)
