"""演示版：全部用编的账号、会话和用量，不读也不改这台电脑上的真实数据。介绍里的截图就是从这里拍的。

运行：python3 docs/demo.py，再打开 http://127.0.0.1:4599
"""
import base64, json, os, random, sqlite3, sys, tempfile, time, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOX = tempfile.TemporaryDirectory(prefix="wrangler-deck-demo-")
HOME = Path(BOX.name)
CODEX, SECOND, STORE = HOME / ".codex", HOME / ".codex-2", HOME / "store"
# 要在读入其他文件之前换好，所有读写都落在临时文件夹里
os.environ.update(HOME=str(HOME), CODEX_HOME=str(CODEX), TOOLBOX_STORE=str(STORE), TOOLBOX_GEMINI=str(HOME / ".gemini"), CLAUDE_CONFIG_DIR=str(HOME / ".claude"),
                  TOOLBOX_CACHE=str(HOME / "cache"), TOOLBOX_KEYCHAIN=str(HOME / "none.keychain"), TOOLBOX_WINDOW=str(SECOND), PORT=os.environ.get("PORT", "4599"))
# 半夜打开时“今天”还没有用量，所以换一个现在正好是下午四点的时区
shift = round((16 - time.gmtime().tm_hour - time.gmtime().tm_min / 60 + 12) % 24 - 12)
os.environ["TZ"] = f"DEMO{-shift:+d}"; time.tzset()
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "toolbox"))
R, NOW = random.Random(9), time.time()
FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")
PROJECTS = ("天气小程序", "个人博客", "读书笔记", "旅行地图")
TITLES = {"天气小程序": ["给首页加上未来七天预报", "修复定位失败时的白屏", "把接口换成新版", "写一份上线检查清单"], "个人博客": ["首页换成两栏布局", "给文章加上目录", "图片太大，压缩一下", "深色模式颜色看不清"],
          "读书笔记": ["把划线整理成卡片", "按书名自动分类"], "旅行地图": ["导入 GPX 轨迹", "地图加载太慢，找一下原因", "给景点加上备注"]}


def iso(t): return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
def login(email, plan):
    who = {"sub": email, "email": email, "https://api.openai.com/auth": {"chatgpt_user_id": email, "chatgpt_account_id": email, "chatgpt_plan_type": plan}}
    return json.dumps({"tokens": {"id_token": "demo." + base64.urlsafe_b64encode(json.dumps(who).encode()).decode().rstrip("=") + ".demo", "access_token": "demo", "refresh_token": "demo", "account_id": email}})


class Talk:
    """一段编的 Codex 会话，写成和真的一样的记录。"""
    def __init__(self, home, project, title, start, model="gpt-6.3-astra"):
        self.home, self.cwd, self.title, self.at, self.start, self.model = home, str(HOME / "项目" / project), title, start, start, model
        self.id, self.lines, self.total, self.limits = str(uuid.UUID(int=R.getrandbits(128), version=4)), [], [0, 0, 0], None
        self.add("session_meta", id=self.id, timestamp=iso(start), cwd=self.cwd, model_provider="openai"); self.add("turn_context", model=model)

    def add(self, kind, what=None, **p): self.lines.append({"timestamp": iso(self.at), "type": kind, "payload": {**({"type": what} if what else {}), **p}})
    def item(self, **item): self.add("event_msg", "item_completed", item={"id": f"i{len(self.lines)}", **item}, started_at_ms=int(self.at * 1000) - 900)

    def user(self, text):
        self.item(type="UserMessage", content=[{"type": "text", "text": text}]); self.add("response_item", "message", role="user", content=[{"type": "input_text", "text": text}])

    def say(self, text, out=None, seconds=None, last=True):
        out = out or R.randint(260, 1500); wait, seconds = R.uniform(1.6, 5), seconds or out / R.uniform(48, 82)
        begin = self.at + wait; self.at = begin + seconds
        self.add("event_msg", "item_completed", item={"type": "AgentMessage", "id": f"i{len(self.lines)}", "phase": "final_answer" if last else "commentary", "content": [{"type": "text", "text": text}]}, started_at_ms=int(begin * 1000))
        self.add("response_item", "message", role="assistant", content=[{"type": "output_text", "text": text}]); self.add("token_usage_record", usage={"output_tokens": out})
        use = [n := R.randint(18000, 96000), int(n * R.uniform(.78, .95)), out]; self.total = [a + b for a, b in zip(self.total, use)]
        self.add("event_msg", "token_count", info={"total_token_usage": dict(zip(FIELDS, self.total)), "last_token_usage": dict(zip(FIELDS, use))}, **({"rate_limits": self.limits(self.at)} if self.limits else {}))

    def cmd(self, text, code=0, out="", kind="unknown", seconds=3):
        self.at += seconds; self.item(type="CommandExecution", command=["/bin/zsh", "-lc", text], parsed_cmd=[{"type": kind}], status="failed" if code else "completed", exit_code=code, aggregated_output=out)
        self.add("response_item", "function_call_output")

    def edit(self, name, add, cut=0, new=False):
        self.at += 2; body = "".join(f"+{i}\n" for i in range(add)); change = {"type": "add", "content": body} if new else {"type": "update", "unified_diff": "@@\n" + body + "".join(f"-{i}\n" for i in range(cut))}
        self.item(type="FileChange", changes={f"{self.cwd}/{name}": change}, status="completed")

    def done(self, began): self.add("event_msg", "task_complete", duration_ms=int((self.at - began) * 1000))

    def save(self, db):
        d = datetime.fromtimestamp(self.start); f = self.home / f"sessions/{d:%Y/%m/%d}/rollout-{d:%Y-%m-%dT%H-%M-%S}-{self.id}.jsonl"
        put(f, "\n".join(json.dumps(x, ensure_ascii=False) for x in self.lines) + "\n"); os.utime(f, (self.at, self.at))
        db.execute("insert into threads values(?,?,?,?,?,?,?,?,?,?,?,?,?)", (self.id, str(f), int(self.start), int(self.at), "cli", self.cwd, self.title, sum(self.total), 0, self.title, self.model, "user", None))


def quota(start5, start7, peak5, peak7, busy=1.0):
    """额度随时间上涨，形状和真的差不多。"""
    def at(t):
        a, b = max(0, min(1, (t - start5) / (NOW - start5))), max(0, min(1, (t - start7) / (NOW - start7)))
        return {"primary": {"window_minutes": 300, "used_percent": round(peak5 * a ** busy, 1), "resets_at": int(start5 + 18000)}, "secondary": {"window_minutes": 10080, "used_percent": round(peak7 * b, 1), "resets_at": int(start7 + 604800)}}
    return at


def table(home):
    home.mkdir(parents=True, exist_ok=True); db = sqlite3.connect(home / "state_5.sqlite")
    db.execute("create table threads(id, rollout_path, created_at, updated_at, source, cwd, title, tokens_used, archived, first_user_message, model, thread_source, name)"); return db


def filler(home, db, day, limits, times):
    for _ in range(times):
        p = R.choice(PROJECTS); start = min(day + R.uniform(9, 22) * 3600, NOW - R.uniform(700, 5000)); t = Talk(home, p, R.choice(TITLES[p]), start, R.choice(["gpt-6.3-astra"] * 3 + ["gpt-6.2-sol"])); t.limits = limits
        for ask in (t.title, "再检查一遍，有问题就改好")[:R.randint(1, 2)]:
            began = t.at; t.user(ask); t.cmd("rg --files | head -40", kind="search"); t.edit("src/index.js", R.randint(4, 60), R.randint(0, 20)); t.cmd("npm test", 0, "ok")
            for _ in range(R.randint(1, 5)): t.say("改好了，测试已经通过。")
            t.done(began); t.at += R.uniform(60, 900)
        if t.at < NOW: t.save(db)


def story(home, db, limits):
    t = Talk(home, "天气小程序", "给首页加上未来七天预报", NOW - 2400); t.limits = limits
    a = t.at; t.user("给首页加上未来七天的天气预报，样式和现在的卡片保持一致。"); t.say("我先看看现在的卡片是怎么写的，再接上预报接口。", 320, last=False)
    t.cmd("sed -n '1,120p' src/pages/home.js", kind="read"); t.cmd("rg -n \"forecast|weatherCard\" src", kind="search"); t.edit("src/api/forecast.js", 46, new=True); t.edit("src/pages/home.js", 38, 6); t.edit("src/styles/card.css", 21, 3)
    t.cmd("npm test", 1, "FAIL src/api/forecast.test.js\n  ✕ 没有网络时返回空列表\n  期望 []，实际抛出 TypeError", seconds=9); t.edit("src/api/forecast.js", 5, 2); t.cmd("npm test", 0, "42 passed", seconds=8)
    t.say("加好了。首页现在会显示未来七天的预报：\n\n- 每天一行，有图标、最高温和最低温\n- 样式沿用原来的卡片，深色模式也看过\n- **没有网络时**显示上次的结果，并写明更新时间\n\n第一次测试发现断网时会报错，已经修好，42 个测试全部通过。", 640); t.done(a); t.at += 240
    a = t.at; t.user("温度能不能画成一条小曲线？"); t.cmd("sed -n '1,60p' src/components/row.js", kind="read"); t.edit("src/components/curve.js", 64, new=True); t.edit("src/components/row.js", 12, 9); t.cmd("npm test", 0, "45 passed", seconds=8)
    t.say("可以，已经换成曲线。最高温在上，最低温在下，鼠标移上去会显示当天的温度。", 420); t.done(a); t.at += 200
    a = t.at; t.user("很好，写一段更新说明"); t.say("**新增**：首页显示未来七天预报，温度用曲线表示。\n\n**修复**：没有网络时不再报错，会显示上次的结果。", 210); t.done(a); t.save(db); return t.id


def claude_talks():
    rows = []
    for i in range(170):
        at = NOW - R.uniform(300, 29 * 86400); out, hit = R.randint(200, 1800), R.randint(20000, 90000)
        rows.append({"type": "assistant", "timestamp": iso(at), "cwd": str(HOME / "项目/个人博客"), "message": {"id": f"m{i}", "model": R.choice(["claude-opus-5-6", "claude-sonnet-5-6", "claude-sonnet-5-6"]), "usage": {"input_tokens": R.randint(300, 5000), "cache_read_input_tokens": hit, "cache_creation_input_tokens": R.randint(500, 6000), "output_tokens": out}}})
    put(HOME / ".claude/projects/demo/a.jsonl", "\n".join(json.dumps(r) for r in rows))


def build():
    main, two = quota(NOW - 9000, NOW - 3.2 * 86400, 58, 41), quota(NOW - 5200, NOW - 1.5 * 86400, 17, 12)
    put(CODEX / "auth.json", login("demo@example.com", "pro")); put(STORE / "accounts/x.json", ""); (STORE / "accounts/x.json").unlink()
    import accounts as A
    A.save_profile(login("backup@example.com", "plus").encode()); w = A.identify(login("studio@example.com", "plus").encode()); put(SECOND / "auth.json", login("studio@example.com", "plus")); put(SECOND / ".wrangler-deck", "demo")
    A.save_json(STORE / "windows.json", [{"name": "窗口 2", "home": str(SECOND), "token": "demo", "since": iso(NOW - 86400 * 2), "account": w["id"]}])
    put(CODEX / "config.toml", 'model = "gpt-6.3-astra"\n' + "".join(f'[mcp_servers.{n}]\n{how}\nenabled = {on}\n' for n, how, on in (("browser", 'command = "npx"', "true"), ("figma", 'url = "https://mcp.example.com/figma"', "true"), ("database", 'command = "uvx"', "false"))) + '[plugins."github@openai"]\nenabled = true\n')
    for name, text in (("写更新说明", "把改动整理成用户看得懂的更新说明"), ("检查无障碍", "检查颜色对比度、键盘操作和朗读顺序"), ("压缩图片", "批量压缩图片，保留原图")): put(CODEX / f"skills/{name}/SKILL.md", f"---\nname: {name}\ndescription: {text}\n---\n")
    prompts = [{"id": "a" * 8, "name": "日常开发", "text": "用简单易懂的中文说明。\n改动之前先看现有代码，改完要跑测试。\n不确定的地方直接说，不要猜。"}, {"id": "b" * 8, "name": "写作助手", "text": "语气自然，少用术语。\n先给结论，再讲原因。"}, {"id": "c" * 8, "name": "只读检查", "text": "只看不改。\n列出问题、位置和建议。"}]
    put(STORE / "prompts.json", prompts); put(CODEX / "AGENTS.md", prompts[0]["text"]); put(HOME / ".gemini/GEMINI.md", prompts[1]["text"])
    put(HOME / ".gemini/config/mcp_config.json", {"mcpServers": {"maps": {"command": "npx"}, "calendar": {"serverUrl": "https://mcp.example.com/calendar", "disabled": True}}}); put(HOME / ".gemini/config/config.json", {})
    db, db2, today = table(CODEX), table(SECOND), datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for n in range(29, -1, -1):
        day = (today - timedelta(days=n)).timestamp(); weekend = datetime.fromtimestamp(day).weekday() > 4
        filler(CODEX, db, day, main, R.randint(1, 2) if weekend else R.randint(2, 5))
        if n < 2: filler(SECOND, db2, day, two, 2)
    for i in range(7):      # 最近两个半小时一直在用，额度曲线才像真的
        t = Talk(CODEX, "个人博客", TITLES["个人博客"][i % 4], NOW - 8600 + i * 1150); t.limits = main; a = t.at; t.user(t.title); t.edit("src/post.js", 12, 3); t.say("改好了。"); t.done(a); t.save(db)
    for i in range(3):
        t = Talk(SECOND, "读书笔记", TITLES["读书笔记"][i % 2], NOW - 4800 + i * 1500); t.limits = two; a = t.at; t.user(t.title); t.edit("notes/cards.md", 30, 4); t.say("整理好了，一共 18 张卡片。"); t.done(a); t.save(db2)
    first = story(CODEX, db, main); db.commit(); db2.commit(); claude_talks(); return first


def pretend(V):
    """程序是否在运行、Antigravity 和软件版本，也都用编的。"""
    ago = lambda **k: NOW - timedelta(**k).total_seconds()
    calls = [{"at": ago(minutes=R.uniform(4, 60 * 24 * 28)), "key": i, "model": R.choice(["gemini-4-carbon", "gemini-3.8-flash"]), "input": (n := R.randint(9000, 60000)), "cached": int(n * R.uniform(.4, .8)), "write": 0, "output": R.randint(300, 2200), "wait": R.uniform(.8, 2.4), "spent": R.uniform(4, 16)} for i in range(260)]
    V.W.collect = lambda start: ([{k: v for k, v in c.items() if k != "key"} for c in calls if c["at"] >= start], 0)
    groups = [{"name": "Gemini", "limits": [{"label": "5 小时", "used": 22, "resets": "今天晚些时候"}, {"label": "7 天", "used": 35, "resets": "4 天后"}]}, {"name": "其他模型", "limits": [{"label": "5 小时", "used": 8, "resets": "今天晚些时候"}, {"label": "7 天", "used": 14, "resets": "4 天后"}]}]
    V.G.account = lambda *a, **k: {"signedIn": True, "email": "de•••@example.com", "groups": groups, "at": time.strftime("%H:%M")}
    talk = [{"who": "user", "text": "帮我规划一个三天的徒步路线", "at": ""}, {"who": "ai", "text": "可以。先确认三件事：每天想走多久、能不能露营、几月出发。", "at": ""}, {"who": "user", "text": "每天五小时，不露营，五月", "at": ""}, {"who": "ai", "text": "那就选有山屋的环线，每天 14 公里左右，第二天爬升最多。", "at": ""}]
    V.G.sessions = lambda: {"groups": [{"project": "旅行地图", "sessions": [{"id": str(uuid.UUID(int=i + 1)), "title": t, "updated": ago(hours=5 * i + 1), "archived": False, "source": "桌面版"} for i, t in enumerate(("三天徒步路线", "整理装备清单", "对比两条环线"))]}], "children": 0}
    V.G.session = lambda sid: {"cwd": "~/项目/旅行地图", "count": len(talk), "messages": talk, "warnings": [], "source": "桌面版"}
    V.X.overview = lambda: {"current": {"id": "1", "email": "de•••@example.com"}, "saved": [{"id": "2", "email": "te•••@example.com"}], "previous": None, "managers": []}
    V.X.running, V.X.ready, V.A.managers = (lambda: ["Antigravity"]), (lambda: None), (lambda: [])
    V.A.running, V.E.A.owners = (lambda home=None: ["ChatGPT"]), (lambda: {})
    soft = lambda i, name, icon, v, last, path, cmd="": {"id": i, "name": name, "icon": icon, "version": v, "latest": last, "state": "new" if v == last else "old", "path": path, "how": {"text": "" if cmd else "打开软件，它会自己更新", "command": cmd}, "copies": 1}
    V.K.overview = lambda: {"software": [soft("codex-app", "Codex 桌面版", "codex", "26.1218.51550", "26.1218.51550", "/Applications/ChatGPT.app"), soft("antigravity", "Antigravity", "antigravity", "2.43.1", "2.43.1", "/Applications/Antigravity.app"), soft("codex", "Codex 命令行版", "codex", "0.172.0", "0.180.0", "~/.local/bin/codex", "codex update"), soft("claude", "Claude Code", "claude", "2.1.352", "2.1.352", "/opt/homebrew/bin/claude")],
        "spare": [{"path": "/", "show": "/Applications/Codex.app", "name": "Codex 桌面版", "version": "26.707.31428", "why": "新版是 /Applications/ChatGPT.app（26.1218.51550）", "running": False, "app": True, "mb": 1409}],
        "leftovers": [{"id": "service:", "name": "Codex 后台服务", "why": "在终端里用过 Codex 后留下的，关掉终端它也不退出，会拦住换号。", "count": 2, "mb": 112, "since": int(ago(hours=19)), "busy": ""}], "checked": int(ago(minutes=12))}
    V.Y.installed = lambda: {"notes": {"name": "notes", "enabled": True, "skills": ["整理笔记", "提取要点"]}}; V.Y.builtin_plugins = lambda cfg: []
    cfg, agents = CODEX / "config.toml", CODEX / "AGENTS.md"; old = cfg.read_text("utf-8"), agents.read_text("utf-8")
    V.Z.save(None, "日常开发", ["codex", "antigravity"])
    cfg.write_text(old[0].replace('figma"\nenabled = true', 'figma"\nenabled = false'), "utf-8"); agents.write_text(json.loads((STORE / "prompts.json").read_text("utf-8"))[1]["text"], "utf-8"); V.Z.save(None, "写文章", ["codex", "antigravity"])
    cfg.write_text(old[0], "utf-8"); agents.write_text(old[1], "utf-8")
    def refuse(d): raise V.A.AccountError("这是演示版，不会做任何改动")
    V.POST.update({k: refuse for k in V.POST if k != "/api/watch/alerts"}); V.POST["/api/watch/alerts"] = lambda d: {"alerts": []}


if __name__ == "__main__":
    os.chdir(ROOT); sys.modules["network"] = None
    first = build()
    import server as V
    pretend(V)
    print(f"演示版：http://127.0.0.1:{V.PORT} （按 Ctrl+C 停止）\n示例会话：http://127.0.0.1:{V.PORT}/#sessions/{first}", flush=True)
    try: V.ThreadingHTTPServer(("127.0.0.1", V.PORT), V.Handler).serve_forever()
    except KeyboardInterrupt: pass
