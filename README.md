# dsbot-feishu-patch

给 [DS Bot](https://github.com/Fei-Craft/DS-Bot) 的飞书（Lark / Feishu）平台适配器
`src/host/im/platforms/feishu.js` 打一组本地补丁，让它在长任务期间给用户一张
**会走秒的「思考占位卡」**，并给所有飞书 API 调用加上超时预算。

> **非官方项目。** 与 DS Bot 上游没有任何关系，未获其认可或支持。
> 升级 ds-bot 之后**必须先跑 `--verify`**；锚点失配时脚本会拒绝执行，需要重新适配，
> 不要硬打。

---

## 这是什么

一个幂等的补丁脚本 `patch-dsbot.py`。它不改上游的既有逻辑，只做**文本锚点插桩**：
在目标文件里找到一段唯一的原文（`old`），替换成原文 + 我们新增的代码（`new`）。
每个锚点在应用前都会断言「只命中一次」，命中 0 次或多次都会报错退出，不会硬改。

补丁集共 **10 处**，全部落在同一个文件里。

## 为什么需要

上游的 `feishu.js` 本身没有下面这些能力（只陈述事实）：

- 没有占位/思考态卡片：用户发完消息后，在答案到达之前没有任何可见反馈。
- `rest()` / `api()` 不接受 `signal`，所以调用方无法给单次 API 调用设超时；
  宿主注入的兜底超时是 60 秒，一次卡住的调用会把该会话的发送队列占住一分钟。
- 没有失败退避：占位卡一旦刷新失败就永久停在旧文案。
- 没有重启清理：进程重启后内存里的占位状态清空，已发出的卡片无人回收。
- 图片回复不经过 `send()`，占位卡不会被消费。

## 10 处补丁

| ID | 行为 |
|---|---|
| `feishu-thinking-clock` | 文件顶部的时间策略常量：20 秒刷新节拍、60/180/300 秒四档边界、15 分钟转低频心跳、2 小时收声、20/40/80 秒失败退避 |
| `feishu-rest-signal` | `rest()` 透传 `signal`，让调用方能带自己的超时 |
| `feishu-api-signal` | `api()` 透传 `signal` 到 `env.fetch` |
| `feishu-thinking-helpers` | 占位卡机制本体：15 条随机文案、1.5 秒延迟、3 秒调用超时、自调度时钟与四档文案、失败退避重试、超 15 分钟改 5 分钟心跳、2 小时收声、排队计数、占位记录写入 `env.runtime`（供重启清扫）、任何年龄都不删卡 |
| `feishu-thinking-on-inbound` | 私聊或 @ 机器人的消息到达时挂起占位卡 |
| `feishu-queue-depth` | 统计同一会话里排在占位卡后面的事件数，写进卡片文案（不改变上游的串行顺序） |
| `feishu-card-warn-and-send-patch` | 按钮超过 5 个时打一条 warn；单段纯文本回复把占位卡 PATCH 成答案并附耗时脚注；`connect()` 时清扫重启遗留的僵尸卡 |
| `feishu-sendimage-timeout-recall` | `sendImage()` 走 10 秒超时，并在发图前撤掉占位卡 |
| `feishu-edit-timeout-truncate` | `edit()` 走 10 秒超时（截断逻辑已由上游 0.4.8 的 `editedBody()` 承担，本条只保留超时） |
| `feishu-thinking-clear-on-stop` | `stop()` 清掉所有定时器、排队计数与持久化记录，并尽力删除已发出的占位卡 |

## 版本支持

| ds-bot 版本 | 干净件 | 状态 |
|---|---|---|
| 0.4.0 – 0.4.7 | 29714 字节 / 663 行 / `041bbd44292a3074…` | 支持（走 legacy 锚点集） |
| 0.4.8 | 39012 字节 / 843 行 / `db1ab39624139037…` | 支持（走当前锚点集） |
| 其他 | — | **拒绝执行**，退出码 2 |

脚本按**文件哈希**判定，不按版本号：版本号只进日志。
遇到不认识的哈希时它会打印实际哈希与已知哈希，并要求先 diff 上游、重做锚点、
再把新哈希加进 `KNOWN_SOURCE_SHA256`。

## 用法

```bash
# 应用补丁（幂等；已打过则什么都不做，文件 mtime 不变）
python3 patch-dsbot.py

# 只读检查：哪些补丁在位、哪些缺失、哪些锚点漂移
python3 patch-dsbot.py --verify

# 对包的一份副本操作（演练 / 测试用）
python3 patch-dsbot.py --root /path/to/ds-bot-copy
python3 patch-dsbot.py --verify --root /path/to/ds-bot-copy
```

退出码：`0` 成功 / `1` 锚点或文件问题 / `2` 闸门拒绝（未知哈希）/ `3` 语法检查失败。

**环境变量**

| 变量 | 默认值 | 作用 |
|---|---|---|
| `DSH_PATCH_ROOT` | `~/.dsh/profiles/web/node_modules/ds-bot` | ds-bot 包目录（也可用 `--root`） |
| `DSH_PATCH_BACKUP` | `~/.dsh/bot/backup` | 打补丁前的备份目录 |

**备份**：每次真正改写前先把目标文件复制到 `DSH_PATCH_BACKUP`，文件名带时间戳；
用 `--root` 指向副本时备份名带 `.test` 后缀，避免演练备份冒充线上备份。

**写方式**：临时文件 + `os.replace` 原子替换，绝不原地重写——
`node_modules` 里的文件与包管理器的 store 是硬链接，原地写会污染 store。

**语法检查**：改完自动对被改文件跑 `node --check`，失败则退出码 3
（此时文件已在盘上，按提示从备份恢复）。

## 安全说明

- **为什么用文件哈希做闸门**：补丁靠精确文本匹配工作，版本号相同但文件被重装覆盖、
  或小版本只改了别处时，版本号都不可靠。哈希能保证「脚本知道的锚点对应这份文件」。
- **必须由包属主用户执行**：脚本会替换 `node_modules` 里的文件。如果用 root 跑，
  新文件会变成 root 属主，之后普通用户再也改不动它。请用安装 ds-bot 的那个用户执行。
- **打完必须重启服务**：补丁改的是磁盘上的源码，运行中的进程不会自动加载。
  重启方式取决于你的部署（systemd / 容器 / 手动），本项目不替你重启。
- **不要在生产上直接试**：先用 `--root` 指向 `/tmp` 里的副本演练一遍。

## 卡片文案

占位卡只写粗粒度状态，**绝不出现命令内容、文件路径、参数、工具原始名或搜索结果**——
卡片对整个会话可见。

```
  0s   🤔 收到，正在思考… · 已 0 秒
 42s   🤔 收到，正在思考… · 已 42 秒
 60s   ⏳ 还在处理 · 已 1 分 0 秒
180s   🛠️ 这轮有点长，还在跑 · 已 3 分 0 秒
300s   ⏳ 已 5 分钟，你可以直接发消息打断我
 排队   🧠 稍等，我理一下 · 已 0 秒 · 队列 1 条
 15m+  ⏳ 仍在运行（已超过 15 分钟）        ← 每 5 分钟一次，不带秒数
 2h    ⚠️ 这轮好像卡住了，可以发消息让我重来   ← 之后不再刷新，卡片仍保留
 刷新失败用尽   ⏳ 更新时间暂停，任务仍在进行
 重启打断       ⏳ 这轮被重启打断了，可以再发一次
 答案脚注       · 用时 2 分 14 秒
```

## 许可

本仓库的脚本与文档以 **Apache License 2.0** 发布（见 `LICENSE`）。补丁锚点引用了
上游文件的短片段，相关权利归属见 `NOTICE.md`。

---

## English summary

An unofficial, hash-gated patcher for the DS Bot Feishu adapter. It adds a
"thinking" placeholder card that counts elapsed time, per-call timeouts for the
Feishu API, retry backoff, a low-frequency heartbeat for very long turns, a
restart sweep for orphaned cards, and a queue-depth hint. Ten text-anchored
edits in one file; idempotent, read-only `--verify`, refuses unknown file
hashes. Released under the Apache License 2.0. Not affiliated with the upstream
project.
