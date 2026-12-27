"""换号时自动退出应用，换完再打开。思路参考 Cockpit Tools。

另开的 Codex 窗口（windows.py）和主窗口是同一个应用，这里按文件夹分清，只动要动的那个。

只发“正常退出”信号，和按 Command + Q 一样让应用自己收尾；不强制结束。
等不到完全退出就停下，这时登录还没有动过。终端里的命令行程序不会替用户关。
"""
import contextlib, os, shlex, signal, subprocess, tempfile, time

import accounts as A
from accounts import AccountError

WAIT = 25
steps = {}  # 页面显示用：现在进行到哪一步


def processes():
    try:
        out = subprocess.run(["/bin/ps", "-axo", "pid=,comm="], capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        raise AccountError("没能检查应用是否在运行，已停止换号")
    rows = (l.strip().split(None, 1) for l in out.splitlines())
    return [(int(r[0]), r[1]) for r in rows if len(r) == 2]


def inside(app, home=None):
    """应用里正在运行的程序。home 为空时只算主窗口，否则只算用那个文件夹的窗口。"""
    rows = [(pid, path) for pid, path in processes() if path.startswith(app + "/")]
    mine = A.owners() if rows and app in A.APPS else {}
    return [(pid, path) for pid, path in rows if mine.get(pid) == home]


def quit_app(app, name, home=None, advice="没有换号，请手动退出后再试"):
    """返回应用原来是不是开着。"""
    before = inside(app, home)
    if not before:
        return False
    main = [pid for pid, path in before if os.path.dirname(path) == app + "/Contents/MacOS"]
    for pid in main:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
    end, told = time.time() + WAIT, False
    while time.time() < end:
        left = inside(app, home)
        if not left:
            return True
        if not told and not any(pid in main for pid, _ in left):
            # 窗口已经关了，后台程序还在收尾：也请它们正常退出
            for pid, _ in left:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGTERM)
            told = True
        time.sleep(0.2)
    raise AccountError(f"{name} 没有完全退出，可能有弹窗在等你处理。{advice}")


def in_terminal(words, cwd, env=None):
    """在终端里打开一个命令。用一次性的小脚本，不需要控制终端的权限；脚本一运行就删掉自己。"""
    if not os.path.isdir(cwd):
        raise A.AccountError("这段会话的项目文件夹已经不在了，没法在里面继续")
    head = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in (env or {}).items())
    fd, name = tempfile.mkstemp(prefix="继续会话-", suffix=".command", dir=A.folder())
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f'#!/bin/zsh -l\nrm -f -- "$0"\n{head}cd -- {shlex.quote(cwd)} && exec {shlex.join(words)}\n')
    os.chmod(name, 0o700)
    try:
        subprocess.run(["/usr/bin/open", name], check=True, capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        os.unlink(name)
        raise A.AccountError("没有打开终端，请用“复制继续命令”")
    return {}


def open_app(app):
    # 只剩另开的窗口时，普通的打开只会把它带到前面，要指明再开一个
    extra = app in A.APPS and not inside(app) and any(inside(app, h) for _, h in A.windows())
    subprocess.run(["/usr/bin/open", *(["-n"] if extra else []), "-a", app], check=True, timeout=10)


def restart_around(key, app, name, running, change, check=None, broken=lambda: False):
    """检查 → 退出 → 换号 → 重新打开。换号失败也会重新打开；只有登录没能退回时才不打开。"""
    if key in steps:
        raise AccountError("正在换号，请稍等")
    steps[key] = "正在检查账号…"
    try:
        others = [n for n in running() if n != name]
        if others:
            raise AccountError("请先关闭：" + "、".join(others))
        if check:
            check()
        steps[key] = f"正在退出 {name}…"
        was_open = quit_app(app, name)
        steps[key] = "正在备份并换上新账号…"
        try:
            result = change()
        except BaseException:
            if was_open and not broken():
                with contextlib.suppress(Exception):
                    open_app(app)
            raise
        steps[key] = f"正在打开 {name}…"
        opened = False
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            open_app(app)
            opened = True
        return {**result, "opened": opened}
    finally:
        steps.pop(key, None)
