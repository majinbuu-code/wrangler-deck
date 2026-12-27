# 使用说明和实现细节

介绍、截图和安装方法见 [README](../README.md)，名字和标志的来历见[品牌故事](../品牌故事.md)。这里写每个功能怎么工作、会动哪些文件。

- 只在本机（127.0.0.1）打开，登录令牌不会发给页面。
- 账号、备份和设置放在 `~/Library/Application Support/Codex 工具箱`，这是软件最早的名字，一直沿用。
- 对 `~/.codex` 的改动都要你点击才会发生：`auth.json`（换号）、`config.toml`（工具开关）、`AGENTS.md`（提示词）。
- `toolbox/.cache/usage.json` 是用量缓存，含项目路径，不含聊天内容；删掉会自动重算。
- `toolbox/web/` 是界面，`server.py` 提供数据，`sessions.py` 解析会话。`docs/demo.py` 是演示版，全部用编的数据。

## 换号

1. 点“添加账号”，在浏览器里自己登录。登录在独立的临时目录里进行，不影响现在的账号。
2. 完全退出 ChatGPT（Command + Q）和终端里的 Codex，再点“切换”。
3. 切换时先备份并核对，再一次性替换。中途出错会自动退回；换好后也能点“退回上一个账号”。

- 登录信息和最近 5 份备份在 `~/Library/Application Support/Codex 工具箱/`，只有你的系统账户能读。它们和 Codex 自己的 `auth.json` 一样没有加密，不要分享或上传。
- 如果自动退回也失败，把 `backups` 里最新的文件复制成 `~/.codex/auth.json` 即可。
- 不要和 Cockpit Tools、CC Switch 同时换号。

## 窗口（多开）

在账号页新建“窗口 2”，选一个已保存的账号（或登录新账号），就能和主窗口同时跑任务。代码在 `windows.py`。

- 窗口 2 的一切都在 `~/.codex-2`：登录、聊天记录、设置。文件夹里有工具箱放的记号，没有记号的同名文件夹一概不碰。
- `AGENTS.md`、`skills`、`rules` 链接到主窗口，改一次两边生效。`config.toml` 新建时复制一份，之后各改各的；工具页和方案页只管主窗口。`hooks.json` 不复制，所以主窗口的钩子在窗口 2 里不会运行。
- 同一份登录只放在一个地方，免得两边刷新令牌时互相顶掉。选已保存的账号时，会从账号列表挪到窗口 2；换掉或删除窗口 2 时，最新的登录再放回列表。主窗口正在用的账号不能给窗口 2 用。
- 换号只退出主窗口。每个 Codex 程序都带着自己的 `CODEX_HOME`，按它分清属于哪个窗口；分不清就停止，不会误关。
- 打开时，文件夹要说两遍：环境变量 `CODEX_HOME`、`CODEX_ELECTRON_USER_DATA_PATH`，再加参数 `--user-data-dir`。少了参数，新窗口会把自己交给主窗口然后退出。这个入口没有写进官方说明，Codex 更新后可能失效；失效时会提示没有打开，主窗口不受影响。
- 会话页、搜索、用量和用量统计会把两个窗口合在一起，并标明哪些来自窗口 2。额度分开算，首页、菜单栏和提醒两个窗口都看。
- 在终端里用窗口 2 的账号：`CODEX_HOME=~/.codex-2 codex`。
- 删除时，账号回到列表，聊天记录和设置放进废纸篓。

## 工具开关

1. 拨动开关，点“保存改动”。重新打开 ChatGPT 后生效。
2. 修改由官方 `codex` 命令在临时副本里完成；核对过其他设置没有变化，才替换正式配置。
3. “退回上次修改”只把那几个开关改回去，不影响之后的其他设置。

- 最近 10 份配置备份在 `~/Library/Application Support/Codex 工具箱/config-backups/`，里面可能含有密钥，不要分享。

## 测试

`python3 tests/test_accounts.py` 和 `python3 tests/test_tools.py`，都只用临时目录里的假数据。

## 菜单栏软件

`mac/` 是一个 macOS 小软件：菜单栏显示两个账号的已用额度，点开看明细，窗口里就是工具箱。

- 重新编译：`mac/build.sh 输出文件夹`，再把生成的“Wrangler Deck.app”放进“应用程序”。软件里带的是编译时的程序副本，改了代码要重新编译才生效。
- 它会启动自带的 Python 程序（端口 4517，需要 Python 3.11 或更新）；已经有工具箱在运行就直接用。软件退出时，程序做完正在进行的换号或修改再退出。
- 额度汇总和提醒规则在 `watch.py`，测试 `tests/test_watch.py`。Codex 每分钟读一次本机记录；Antigravity 每 10 分钟查一次，失败后 5 分钟再试。
- 用到 80%、用完、恢复时各提醒一次，默认关闭，在面板里打开。提醒记录在 `alerts.json`。两个 Codex 窗口都提醒；窗口 2 没打开时不在菜单栏占位置。
- 恢复提醒只在之前提醒过“快用完”或“用完”时才有；另一份额度还没恢复时先不说。换下来的账号恢复了也会提醒。恢复超过 12 小时才发现（比如电脑关着）就不提醒了。

## 方案

把两个软件现在的提示词、MCP、技能、插件开关存成一套，以后一键换回来（`schemes.py`，测试 `tests/test_schemes.py`）。

- 只记开关和提示词是哪一套，不存命令、参数和密钥。提示词改了内容，方案会跟着用新内容。
- 修改仍由 `prompts.py`、`tools.py`、`antigravity_tools.py` 完成，各自备份。中途失败会撤回前面的修改；切换后可以撤销一次。
- 方案里没有的新工具保持原样，已经卸载的跳过。
- 数据在 `schemes.json`、`schemes-last.json`。Antigravity 没有单个技能的开关，所以那边只管 MCP 和自己装的插件。

## 额度节奏

额度条上的竖线是时间走到的位置，下面写着照现在的速度几点用完（`pace.py`，测试 `tests/test_pace.py`）。只算两个 Codex 窗口正在用的账号，数据来自本机会话记录，不联网。

- 5 小时额度看最近 30 分钟和 1 小时，取快的那个；7 天额度看最近 1 天。不从头平均：用 2026 年 12 月的真实记录比过，中间常有停下来的时候，平均会差很多。
- 周期开始不到 10 分钟（7 天的是半天），或只用了不到 5% 时，不下判断。
- 换到一个已经用了一部分的账号时，之前用掉的不算进速度。
- 在别的电脑或网页上用掉的额度，要等这台电脑再用一次 Codex 才会更新。
- Antigravity 没有用量变化的记录，所以没有预测。

## 会话阅读

打开一段会话，每一轮下面有一行小结：做了几步、改了几个文件、几步没成功、用时多久。点开能看到每一步，没成功的带上报错的最后一段。只读，不改 Codex 的记录（`steps.py`，测试 `tests/test_steps.py`）。

- 步骤来自 Codex 自己的 `item_completed` 记录。一轮从你发一句话开始，到你发下一句之前。搜索命令没有搜到东西不算失败；新版本换了写法时，只少几步，对话照常能看。
- “目录”列出每一轮的问题，点了跳过去。
- “导出”存成一份 Markdown：对话全文加每轮的小结，不含命令和输出。在软件里由你选存到哪。
- “在终端继续”会写一个用完就删的小脚本，再用终端打开，不需要控制终端的权限。命令带 `--no-daemon`：不带的话，Codex 会留下一个后台服务，关掉终端还在，会拦住换号。
- Antigravity 的会话有目录和导出，没有步骤。

## 体检

首页一组里的“体检”（`checkup.py`，测试 `tests/test_checkup.py`），看三件事：

- **后台残留**：Codex 在终端里用过后留下的后台服务，以及软件退出后没跟着退出的程序。点“全部关掉”时重新核对一遍（进程号、启动时间和位置都要对得上），先用 Codex 自己的关闭命令，再发“正常退出”，不强制结束。终端里还在用的、10 分钟内写过会话记录的不关。只管 Codex 和 Antigravity，别的程序不碰。
- **版本**：打开页面不联网；点“查新版本”才问 Homebrew 的公开清单（`formulae.brew.sh`），不带任何个人信息。只给更新命令，不替你更新。
- **重复和旧版本**：同一个软件装了几份、Codex 升级后留下的旧版本。只列出来，不删。

## 会话搜索

会话页的搜索框同时搜标题和聊天内容（`search.py`，测试 `tests/test_search.py`）。只读，读出来的文字只放在内存里。

- 至少两个字；几个词用空格隔开，找同时提到它们的消息。不搜工具输出。
- 每次启动后第一次搜索要读一遍 Codex 记录，边读边出结果；之后只重读有变化的会话。
- 点结果会打开那条消息的前后共 200 条，并标出找到的词。

## 提示词

保存多套全局提示词，选一套给 Codex 或 Antigravity 用（`prompts.py`，测试 `tests/test_prompts.py`）。

- Codex 读 `~/.codex/AGENTS.md`，Antigravity 读 `~/.gemini/GEMINI.md`。只在新对话里生效。
- 每次改动前先备份到 `~/Library/Application Support/Codex 工具箱/prompt-backups`，每个软件留最近 20 份；替换后核对，出错全部退回。
- 编辑正在使用的那套，会同时更新对应的软件。换掉没存过的内容时，会先把它收进工具箱。
- 可以撤销最近一次改动；如果之后文件在别处被改过，就不撤销，免得覆盖。
- 每套最多 24,000 字节，这是 Antigravity 的上限。
- `TOOLBOX_GEMINI` 可以指定另一个 `.gemini` 文件夹，用来试跑。

## 界面风格

Anthropic 风格，只做电脑版。样式在 `toolbox/web/style.css`。两个应用的图标取自本机安装的 ChatGPT 和 Antigravity（`toolbox/web/img/app-*.png`），只用来标明是哪个应用。工具箱自己的标志是九根竖条组成的 W，原稿在 `docs/logo/`；页面用 `toolbox/web/img/logo.png`，软件图标用 `mac/icon.png` 和 32 像素以下的 `mac/icon-small.png`。点左上角标志打开“关于”页。

## 首页

两个账号的状态、额度和今日用量放在一起，只读。Codex 的额度来自本机会话记录，不联网；Antigravity 的额度用官方命令查询。今日用量只算这台电脑，不分账号。Antigravity 的用量来自会话库的 `gen_metadata`，只读数字和时间（`antigravity_usage.py`，测试 `tests/test_antigravity_usage.py`）。

## 用量统计

一页看所有 AI 的费用、请求数、token、缓存命中、速度和首字，布局参考 CC Switch（`stats.py` 汇总，`costs.py` 计价，测试 `tests/test_costs.py`）。

- Codex、Claude Code、Antigravity 由工具箱读原始记录；其他 AI 由 `ccswitch.py` 只读 CC Switch 的本机统计库，费用用它当时记下的数。`toolbox/web/img/ai/` 里的图标来自 CC Switch（MIT）。

- 费用 = 没命中缓存的输入 + 命中缓存的输入 + 写入缓存 + 输出，各乘各的单价，逐次调用计算。
- OpenAI 单次输入超过 27.2 万 token 时，这次调用按长上下文价算。
- Claude Code 的用量由 `claude_usage.py` 读取：同一次调用会写好几行，复制会话还会再抄一遍，所以按消息编号去重；缓存写入分 5 分钟档和 1 小时档；快速模式按翻倍价。它默认会清理旧记录，清掉的就算不到了。
- 单价写在 `costs.py` 的 `PRICES` 里，出处和核对日期在文件开头。出了新模型就在这里加一行；也可以在页面上自己填，存在 `prices.json`。
- 没有官方单价的模型只算用量，不算费用，会列出来。
- Codex 用快速模式的调用单独列一行，按官方快速价（2 倍，GPT-5.5 是 2.5 倍）；Antigravity 的记录里没有这个标记，按标准价。

## 速度

输出速度和首字时间（`speed.py`，测试 `tests/test_speed.py`），每 5 秒重读一次变过的文件。Antigravity 直接记录了首字时间和生成时长；Codex 按日志时刻推算，页面上带“≈”。速度不含等首字的时间，所以会比 CC Switch 显示的高。

## Antigravity

- **会话**：读 `~/.gemini/antigravity` 和 `~/.gemini/antigravity-cli` 里的会话目录库。桌面版大多没有记录项目，所以放在“未归类”。Antigravity 自己派出去的子会话不列出，只显示数量。
- **账号和额度**：运行官方命令 `agy login --status` 和 `agy usage --json`，需要联网，结果保留 60 秒。
- **工具**：MCP 和自己装的插件可以开关，用官方命令 `agy mcp` 和 `agy plugin`。先在临时副本里改并核对，再备份到 `antigravity/config-backups`（留 10 份）、替换，出错退回。只改 `~/.gemini/config` 里的 `mcp_config.json` 和 `config.json`。单个技能和内置插件没有官方开关命令，只显示（`antigravity_tools.py`，测试 `tests/test_antigravity_tools.py`）。

### 换号

- Antigravity 的登录在 macOS 钥匙串里，服务名 `gemini`，有两个位置：`antigravity`（个人登录）和 `antigravity-unified`（统一登录）。`~/.gemini/antigravity-unified-session` 存在时用后者。换号按账号的登录方式写对应位置，再更新桌面版的两处小记录：`credential-user-scope`（删除，做法和 Cockpit Tools 相同）和“上次登录名”。会话不动。
- 顺序：先试新账号能不能用 → 确认没有会话在运行 → 自动退出 Antigravity → 备份 → 替换 → 读回核对 → 重新打开。出错会退回。只发正常退出信号，不强制结束；终端里的 `agy` 要自己关。Codex 换号同样会自动退出和重开 ChatGPT（`apps.py`）。中途被强行关闭的话，下次启动会先退回。
- 账号和备份存在 `~/Library/Application Support/Codex 工具箱/antigravity/`，备份保留最近 5 份。里面是登录信息，不要分享。
- 添加账号用官方 `agy login`，在临时文件夹里登录，不影响正在使用的账号。
- 如果 Antigravity 把登录存到了别的地方，会停止换号并提示。
- 代码在 `antigravity_accounts.py`，测试是 `python3 tests/test_antigravity_accounts.py`，用的是临时假钥匙串。
- 代码在 `antigravity.py`，测试是 `python3 tests/test_antigravity.py`。
