![Wrangler Deck：群马各有其性，执缰者一人](docs/images/banner.webp)

# Wrangler Deck

AI 越来越多，每个都有自己的账号、额度、工具和规矩。Wrangler Deck 把 **Codex** 和 **Google Antigravity** 放到一个地方管：看额度、换账号、翻会话、开关工具、算费用。它是一个 macOS 菜单栏软件，数据都留在你自己的电脑上。

**English:** Wrangler Deck is a macOS menu bar app for managing OpenAI Codex and Google Antigravity in one place: accounts, quotas, conversations, MCP servers and skills, prompts, and token costs. Everything runs locally. The interface is in Chinese.

[下载最新版](https://github.com/majinbuu-code/wrangler-deck/releases/latest) · [使用说明](docs/guide.md) · [品牌故事](品牌故事.md)

![首页：两个应用的额度和今日用量](docs/images/home.webp)

> 截图里的账号、会话和数字都是编的，来自自带的演示版。

## 能做什么

- **换账号，对话还在。** 只换登录信息，聊天记录留在原处。换之前先备份，出错自动退回。
- **两个账号同时干活。** 再开一个 Codex 窗口，用另一个账号跑任务，互不影响。
- **提前知道额度几点用完。** 按现在的速度推算，快用完和恢复时都能提醒。
- **看清每一轮做了什么。** 每轮对话下面有一行小结：做了几步、改了几个文件、几步没成功。能搜全文、导出，也能在终端接着聊。
- **知道花了多少。** 按模型的公开单价计算 Codex、Claude Code 和 Antigravity 的费用，看缓存命中、输出速度和首字时间。
- **一键换一套设置。** 把提示词、MCP 和技能存成方案，换项目时一起切换，能撤销。
- **体检。** 看软件是不是最新、有没有装重复，再关掉留在后台的 Codex 程序。

| | |
|---|---|
| ![会话：每一轮的步骤](docs/images/sessions.webp)<br>**会话**：展开就能看到每一步，没成功的带上报错 | ![用量统计：近 30 天](docs/images/costs.webp)<br>**用量统计**：费用、请求数、token 和缓存命中 |
| ![账号页](docs/images/accounts.webp)<br>**账号**：额度条上的竖线是时间走到的位置 | ![方案页](docs/images/schemes.webp)<br>**方案**：一套提示词、MCP 和技能，一键切换 |
| ![体检页](docs/images/checkup.webp)<br>**体检**：版本、重复安装和后台残留 | ![提示词页](docs/images/prompts.webp)<br>**提示词**：写一次，选给哪个软件用 |
| ![速度页](docs/images/speed.webp)<br>**速度**：输出速度和首字时间 | ![深色模式的首页](docs/images/home-dark.webp)<br>**深色模式**：跟着系统走 |

菜单栏里也能直接看额度：

<img src="docs/images/menubar.webp" width="620" alt="菜单栏面板，浅色和深色">

## 安装

需要：

- macOS 14 或更新，Apple 芯片
- [Python 3.11](https://www.python.org/downloads/macos/) 或更新
- zstd，用来读 Codex 压缩过的会话记录：`brew install zstd`
- Codex 或 Antigravity，装一个就能用。Antigravity 的功能需要官方命令行工具 `agy`

步骤：

1. 在[下载页](https://github.com/majinbuu-code/wrangler-deck/releases/latest)下载压缩包，解压后把 Wrangler Deck 拖进“应用程序”。
2. 第一次打开会被 macOS 拦下，因为这个软件没有经过苹果公证。确认你信任它之后，到“系统设置 → 隐私与安全性”里点“仍要打开”。
3. 不放心的话，可以看完代码自己编译，见下面。

### 自己编译

需要 Xcode 命令行工具（`xcode-select --install`）。

```bash
git clone https://github.com/majinbuu-code/wrangler-deck.git
mkdir -p ~/Desktop/wrangler-build
wrangler-deck/mac/build.sh ~/Desktop/wrangler-build
```

不想装成软件，也可以直接运行 `python3 toolbox/server.py`，再打开 <http://127.0.0.1:4517>。

### 先看看样子

演示版全部用编的数据，不读也不改你电脑上的真实内容：

```bash
python3 docs/demo.py
```

### 文件夹里是什么

| 文件夹 | 内容 |
|---|---|
| `toolbox/` | 软件本体。`server.py` 是入口，其他 Python 文件各管一项功能；`web/` 是界面 |
| `mac/` | 菜单栏软件的外壳和编译脚本 |
| `tests/` | 自动测试，只用假数据，不会装进软件 |
| `docs/` | 使用说明、图片和演示版 |

运行全部测试：

```bash
python3 -m unittest discover -s tests
```

## 你的数据

- **只在本机。** 网页服务只监听 127.0.0.1，不收集使用数据，也没有自己的服务器。
- **登录信息不交给页面。** 账号和备份存在 `~/Library/Application Support/Codex 工具箱`，只有你的系统账户能读。它们和 Codex 自己的登录文件一样没有加密，不要分享。
- **什么时候联网：** 登录账号、查 Antigravity 额度（都用官方命令），以及你点“查新版本”时。
- **什么时候改文件：** 只有你点了换号、开关、保存或切换之后。改之前先备份，出错退回。

## 要先知道的

- 这是个人项目，跟着 Codex 和 Antigravity 的本机记录格式走。它们更新后，有些功能可能要等适配。
- 另开 Codex 窗口的方法没有写进官方说明，Codex 更新后可能失效。失效时会提示，主窗口不受影响。
- 费用是按公开单价算的，用订阅时不是实际扣款。
- 使用多个账号时，请遵守各家服务的条款。
- 不要和 Cockpit Tools、CC Switch 同时换号。

## 感谢

- [Cockpit Tools](https://github.com/jlcodes99/cockpit-tools)：换号时先退出、换完再打开，以及多开窗口的思路。
- [CC Switch](https://github.com/farion1231/cc-switch)：用量统计页的布局，以及 `toolbox/web/img/ai/` 里的图标（MIT）。

插图由 AI 生成，代码是和 Claude 一起写的。

## 声明

Wrangler Deck 与 OpenAI、Google、Anthropic 没有关系，也没有得到它们的认可。Codex、ChatGPT、Antigravity、Claude 等名称和标志归各自的公司所有，这里只用来说明管理的是哪个软件。

## 许可证

代码采用 [MIT 许可证](LICENSE)：可以自由使用、修改和再发布，但要保留版权声明和许可证原文。

有两处例外：`toolbox/web/img/ai/` 里的图标来自 CC Switch，按[它自己的 MIT 许可](toolbox/web/img/ai/LICENSE)使用；各公司的名称、标志和软件图标（包括 `toolbox/web/img/app-*.png`）不在本许可范围内。
