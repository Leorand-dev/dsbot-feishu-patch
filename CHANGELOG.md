# Changelog

补丁集的演进，按「支持的上游版本 → 补丁条数 → 新增行为」记录。

## 2026-12-09 — 10 patches

- 新增 `feishu-queue-depth`：同一会话里排在占位卡后面的事件数写进卡片文案。
- 占位刷新失败改为指数退避重试（20 s / 40 s / 80 s），三次用尽才停表，
  并把卡片改成「更新时间暂停，任务仍在进行」。
- 超 15 分钟改为每 5 分钟一次低频心跳，文案不带秒数；2 小时后 PATCH 一次
  「这轮好像卡住了」后彻底收声；任何年龄都不删卡。
- 新增重启清扫：占位记录写入 `env.runtime`，`connect()` 时把遗留卡 PATCH 成
  「这轮被重启打断了，可以再发一次」并清空记录。
- 答案卡附耗时脚注（仅「占位 PATCH 成答案」这一支）。
- 时钟由 `setInterval` 改为自调度 `setTimeout`（退避需要可变延迟）。
- 支持 ds-bot 0.4.8：重做 3 处锚点（入站、stop、edit），旧版本锚点保留在
  `LEGACY_OVERRIDES` 供回滚使用。

## 2026-12-02 — 9 patches

- 新增 `feishu-thinking-clock`：占位卡带已用时，每 20 秒原地 PATCH 刷新，
  按 60 / 180 / 300 秒换四档文案；到 15 分钟停表但不删卡。
- 占位卡的定时器改为 `clearInterval` 清理，stop 时不再继续刷新。

## 0.3.x – 0.4.7 — 8 patches

- `feishu-rest-signal` / `feishu-api-signal`：`rest()` 与 `api()` 透传 `signal`。
- `feishu-thinking-helpers`：15 条随机占位文案、1.5 秒延迟、3 秒调用超时、
  占位卡原地 PATCH 成答案（文本消息无法 PATCH 成卡片，所以占位本身是卡片）。
- `feishu-thinking-on-inbound`：私聊或 @ 机器人的消息挂起占位卡。
- `feishu-card-warn-and-send-patch`：按钮超过 5 个时告警；单段回复 PATCH 占位卡。
- `feishu-sendimage-timeout-recall`：纯图片回复先撤占位卡，10 秒超时。
- `feishu-edit-timeout-truncate`：`edit()` 10 秒超时。
- `feishu-thinking-clear-on-stop`：stop 时清定时器并尽力删除已发出的占位卡。
- 闸门从版本号改为文件哈希：小版本只要没动目标文件就不必改脚本。

## 已退役

- 卡片 schema 2.0 的按钮容器补丁：上游已自行实现（column_set + callback behaviors）。
- 入站来源标记相关的补丁：上游已移除对应的代码路径。
- `edit()` 的超长截断与标记：上游 0.4.8 的 `editedBody()` 已保证正文不超上限，
  本仓库只保留 10 秒超时这一半。
