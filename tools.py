"""MCP 和 Skills 开关：只改 ~/.codex/config.toml 里对应的开关。

顺序：在临时副本里让官方 Codex 修改 → 核对只有指定开关变了 → 备份 → 原子替换 → 核对 → 出错退回。
"""
import contextlib, copy, glob, json, os, shutil, stat, subprocess, tempfile, threading, tomllib
from datetime import datetime

import accounts as A
from accounts import AccountError as ToolError

KEEP_BACKUPS = 10
_lock = threading.Lock()


def config_file(): return A.CODEX / "config.toml"


def parse(data):
    try:
        return tomllib.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ToolError("读不懂 Codex 的配置文件，没有改动")


def skill_files():
    base = str(A.CODEX / "skills")
    return sorted(glob.glob(base + "/*/SKILL.md")) + sorted(glob.glob(base + "/.system/*/SKILL.md"))


def mcp_on(cfg, name): return cfg["mcp_servers"][name].get("enabled", True)
def rules(cfg): return (cfg.get("skills") or {}).get("config") or []


def skill_on(cfg, path):
    name = os.path.basename(os.path.dirname(path))
    return not any(r.get("enabled") is False and (r.get("path") == path or r.get("name") == name) for r in rules(cfg))


def is_on(cfg, c): return (mcp_on if c["kind"] == "mcp" else skill_on)(cfg, c["id"])


def without(cfg, changes):
    """去掉这次要改的开关后剩下的全部内容，用来核对其他设置没有变。"""
    cfg = copy.deepcopy(cfg)
    for c in changes:
        if c["kind"] == "mcp":
            cfg["mcp_servers"][c["id"]].pop("enabled", None)
    paths = {c["id"] for c in changes if c["kind"] == "skill"}
    if paths:
        left = [r for r in rules(cfg) if r.get("path") not in paths]
        skills = {k: v for k, v in (cfg.pop("skills", None) or {}).items() if k != "config"}
        if left:
            skills["config"] = left
        if skills:
            cfg["skills"] = skills
    return cfg


def clean(changes, cfg):
    if not isinstance(changes, list) or not 0 < len(changes) <= 200:
        raise ToolError("没有要修改的开关")
    out, files = {}, set(skill_files())
    for c in changes:
        c = c if isinstance(c, dict) else {}
        kind, key, on = c.get("kind"), c.get("id"), c.get("enabled")
        known = isinstance(key, str) and (key in (cfg.get("mcp_servers") or {}) if kind == "mcp" else kind == "skill" and key in files)
        if not known or not isinstance(on, bool):
            raise ToolError("有的工具已经不在了，请刷新页面再试")
        out[kind, key] = {"kind": kind, "id": key, "enabled": on}
    return [c for c in out.values() if is_on(cfg, c) != c["enabled"]]


def edit(data, changes):
    """让官方 codex app-server 在临时目录里改一份副本，返回改好的内容。"""
    A.folder()
    d = tempfile.mkdtemp(prefix="config-", suffix="-tmp", dir=A.STORE)
    try:
        A.atomic_write(os.path.join(d, "config.toml"), data)
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_ACCESS_TOKEN", "CODEX_API_KEY")}
        proc = subprocess.Popen([A.codex_bin(), "app-server"], env={**env, "CODEX_HOME": d}, cwd=d, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        timer = threading.Timer(20, proc.kill)
        timer.start()

        def send(m):
            proc.stdin.write(json.dumps(m) + "\n")
            proc.stdin.flush()

        def call(i, method, params):
            send({"id": i, "method": method, "params": params})
            for line in proc.stdout:
                r = json.loads(line)
                if r.get("id") == i and "method" not in r:
                    if "error" in r:
                        raise ToolError("Codex 不接受这个修改，配置没有改动")
                    return r["result"]
            raise ToolError("Codex 没有回应，配置没有改动")

        try:
            call(0, "initialize", {"clientInfo": {"name": "codex-toolbox", "version": "1"}})
            send({"method": "initialized"})
            for i, c in enumerate(changes, 1):
                if c["kind"] == "mcp":
                    call(i, "config/value/write", {"keyPath": "mcp_servers.%s.enabled" % json.dumps(c["id"]), "value": c["enabled"], "mergeStrategy": "replace"})
                else:
                    call(i, "skills/config/write", {"path": c["id"], "enabled": c["enabled"]})
        except (OSError, ValueError, KeyError):
            raise ToolError("Codex 没有正常回应，配置没有改动")
        finally:
            timer.cancel()
            proc.kill()
            proc.wait()
            with contextlib.suppress(OSError):
                proc.stdin.close()
            proc.stdout.close()
        return A.read(os.path.join(d, "config.toml"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def check(old, new, changes):
    a, b = parse(old), parse(new)
    if without(a, changes) != without(b, changes):
        raise ToolError("这次修改会影响其他设置，已停止")
    if any(is_on(b, c) != c["enabled"] for c in changes):
        raise ToolError("有的开关没有改成功，可能被其他规则控制，配置没有改动")


def backup(data):
    d = A.folder("config-backups")
    path = d / f"{datetime.now():%Y%m%d-%H%M%S-%f}.toml"
    A.atomic_write(path, data)
    if A.read(path) != data:
        raise ToolError("备份后核对不一致，配置没有改动")
    for f in sorted(d.glob("*.toml"))[:-KEEP_BACKUPS]:
        f.unlink()


def replace(data, mode):
    A.atomic_write(config_file(), data)
    os.chmod(config_file(), mode)


def verify(data):
    if A.read(config_file()) != data:
        raise ToolError("替换后核对不一致")


def apply(changes, undoing=False):
    if not _lock.acquire(blocking=False):
        raise ToolError("正在修改，请稍等")
    try:
        A.folder()
        with A.locked(A.STORE / "toolbox.lock"):
            return _apply(changes, undoing)
    except OSError as e:
        raise ToolError(f"读写文件失败（{e.strerror or type(e).__name__}），配置没有改动") from e
    finally:
        _lock.release()


def _apply(changes, undoing):
    path = config_file()
    if path.is_symlink():
        raise ToolError("配置文件是一个链接，可能由其他工具管理，没有改动")
    old = A.read(path)
    if old is None:
        raise ToolError("没有找到 Codex 的配置文件")
    mode, cfg = stat.S_IMODE(path.stat().st_mode), parse(old)
    changes = clean(changes, cfg)
    if not changes:
        if undoing:
            A.update_state(tools_undo=None)
        return {"changed": 0}
    new = edit(old, changes)
    check(old, new, changes)
    backup(old)
    if A.read(path) != old:
        raise ToolError("配置刚被 Codex 或其他程序改过，没有改动。请再试一次")
    try:
        replace(new, mode)
        verify(new)
        A.update_state(tools_undo=None if undoing else [{**c, "enabled": not c["enabled"]} for c in changes])
    except BaseException as e:
        rollback(old, new, mode)
        if not isinstance(e, Exception):
            raise
        raise ToolError("修改没有成功，已恢复原来的配置") from e
    return {"changed": len(changes)}


def rollback(old, new, mode):
    data = A.read(config_file())
    if data == old:
        return
    if data != new:
        raise ToolError("修改中途有其他程序改了配置。为避免覆盖，我没有再动它；原来的配置已备份")
    try:
        replace(old, mode)
        verify(old)
    except (OSError, ToolError) as e:
        raise ToolError("修改失败，自动恢复也失败了。原来的配置已保存在备份里") from e


def undo():
    """只把上次改过的开关改回去，不会冲掉之后产生的其他设置。"""
    last = A.state().get("tools_undo")
    if not last:
        raise ToolError("没有可以退回的修改")
    return apply(last, undoing=True)
