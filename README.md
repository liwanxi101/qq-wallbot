# 校园墙投稿机器人

一个跑在 QQ 上的「校园墙」投稿机器人：同学私聊投稿 → 机器人把多条消息合成一张聊天风格长截图 → 调大模型审核 → 审核通过后自动发到 QQ 空间。

单文件实现（`src/main.py`，约 1.2 万行），协议端用 OneBot v11 反向 WebSocket，因此适配器可以换（NeroNet、NapCat 等都能接），**适配器本身不在本仓库内**。

> **免责声明**
> 本项目不是腾讯的产品，也未获腾讯授权。用非官方方式接入 QQ 可能违反 QQ 服务条款，账号可能被限制，风险自负。
> 请只在你有权管理的账号和社群里使用，并自行承担内容审核责任。

---

## 功能

- **私聊投稿 + 60 秒静默合并**：最后一条消息后静默 60 秒自动开始渲染，不用手动「发送」。
- **聊天风长截图**：头像 + 昵称 + 管理员徽标 + 3/5 宽气泡；背景可配横版/竖版，长投稿自动换竖版，再放不下转纯白（本仓库不含任何图片素材，默认纯白）。
- **动图取倒数第二帧**：投稿里是 GIF / 动态 WebP / APNG 时，截图里用倒数第二帧（避免首帧空白）。
- **大模型审核**：文字 + 最多 4 张图一起送审；19 类拒绝文案（含霸凌、人肉、约架、性暗示、诱导离家出走、诈骗赌博、商业广告…），隐私单独分级（`none/self/other_soft/other_hard/family`）。
- **心理危机干预**：模型判 `crisis` 时不发布、给投稿人发热线关怀 + 一封安抚长文，并**只私聊**上报给管理员（不发群、不公开）。
- **匿名投稿**：内容里出现「匿名 / 打码 / 别暴露我」等关键词，截图里不显示昵称和头像，管理员仍可按编号追溯。
- **每日限额 + 并发闸门**：每人每天 9 条（0 点重置，管理员豁免），同时最多渲染 2 篇，超出排队（排队超 30 秒提示一次）。
- **审核操作留痕**：每条投稿独立存档（截图 + 原图 + 操作日志），全局日志可用命令取回。
- **管理命令**：删帖、撤回（24 小时内）、封禁/解封、拉黑、查作者、重置限额、清理旧说说、任免管理员/审核员；支持在管理群里 @机器人 执行。
- **举报/反馈**：任何同学都能用 `/举报 <编号> <说明>`、`/反馈 <内容>`，转给管理群（带截图）。
- **每日热备**：每天 3 点用 SQLite 在线备份 API 备份数据库，保留最近 14 份。

完整功能说明见 [`docs/功能特性.md`](docs/功能特性.md)。

---

## 架构

```
同学私聊 ──► 协议端（OneBot v11，如 NeroNet / NapCat，Docker）
                    │  反向 WebSocket
                    ▼
            src/main.py（FastAPI + asyncio）
                    │
        ┌───────────┼──────────────┬─────────────────┐
        ▼           ▼              ▼                 ▼
   DeepSeek 审核  qzone-sdk 发说说  SQLite + 本地存档   截图渲染（Pillow）
```

- 机器人自己既是 **WebSocket 服务端**（等适配器连进来），也是 **WebSocket 客户端**（连适配器的 3001 端口取 QQ 登录态，用于发说说）。
- 只借用 `qzone-sdk` 的认证与 HTTP 传输，图片上传和 `richval` 由本项目自己组装。

---

## 快速开始

### 1. 环境

- Python **3.10+**
- Linux（推荐）/ Windows / macOS
- 一个已经登录的 QQ 账号（由适配器提供）
- 一个 DeepSeek API Key：<https://platform.deepseek.com/>

### 2. 装依赖

```bash
python -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. 配置

```bash
cp .env.example .env
vi .env
chmod 600 .env                # 里面有 API Key
```

**必填**（其余都有默认值）：

| 变量 | 说明 |
|---|---|
| `DEEPSEEK_API_KEY` | 审核用的 Key |
| `OWNER_QQ` | 你自己的 QQ：唯一能任免管理员/审核员的人 |
| `ADMIN_WHITELIST` | 管理员 QQ，逗号分隔（可留空） |
| `REVIEWER_WHITELIST` | 审核员 QQ，逗号分隔（可留空） |

> `OWNER_QQ` 留空时**没有任何人是所有者**，四个任免命令和清理旧说说都用不了。

### 4. 启动

```bash
python src/main.py
```

启动日志会打印 cwd、`.env` 路径、程序指纹（大小 + sha256）、审核 Key 的打码值，以及「截图使用字体」。看到下面这行说明 HTTP 服务起来了：

```
Uvicorn running on http://127.0.0.1:8080
```

### 5. 接上适配器

在适配器（NeroNet / NapCat 等）里配两条 WebSocket：

| 方向 | 地址 | 令牌 |
|---|---|---|
| 反向 WS（适配器 → 机器人） | `ws://127.0.0.1:8080/onebot/v11/ws` | 留空 |
| 正向 WS（机器人 → 适配器，取 QQ 登录态） | `127.0.0.1:3001` | **必须留空**（`qzone-sdk` 不带令牌） |

消息格式都选 `array`。适配器还需要开启这些动作：`send_private_msg`、`send_group_msg`、`upload_private_file`、`get_stranger_info`、`get_version_info`、`set_friend_add_request`、`get_cookies`、`get_login_info`。

接上后日志出现：

```
OneBot 适配器（NapCat / SnowCat / NeroNet）反向 WS 已连接，当前连接数：1
已连接适配器：NeroNet 2.2.2 协议 v11
```

私聊机器人发 `/状态` 验收。

### 6. 空间发布认证

`.env` 里的 `QZONE_AUTH_MODE` 三选一：

| 模式 | 说明 |
|---|---|
| `napcat`（默认） | 走 `qzone-sdk` 的 `NapCatAuthProvider`，向适配器要 `user.qzone.qq.com` 的 Cookie。**NeroNet 只放行 `qzone.qq.com`，用这个模式会报 1400** |
| `neronet` | 项目自带，向适配器要 `qzone.qq.com` 的 Cookie，适配 NeroNet |
| `cookie` | 手动填 `QZONE_COOKIE` + `QZONE_UIN`，cookie 过期要手动换 |

---

## 命令速查

命令前缀默认 `/`（`COMMAND_PREFIX` 可改）。完整表见 [`docs/功能特性.md`](docs/功能特性.md)。

| 谁 | 能做什么 |
|---|---|
| 所有人 | `/举报 <编号> [说明]`、`/反馈 <内容>` |
| 审核员 | `/删帖`、`/撤回`、`/封禁`、`/解封`、`/帮助` |
| 管理员 | 上面全部 + `/拉黑用户`、`/拉黑并删除`、`/查作者`、`/封禁列表`、`/重置限额`、`/重置全体限额`、`/审核日志`、`/状态`、`/停止账号活动`、`/恢复账号活动`、`/清理诊断` |
| 所有者 | 上面全部 + `/清理旧说说`、`/设置管理员`、`/取消管理员`、`/设置审核员`、`/取消审核员` |

删帖、撤回、封禁都**必须写理由**，不写会被直接拒绝。

---

## 目录结构

```
.
├── src/main.py              # 全部业务代码
├── tests/                   # 11 套离线自检（假对象，不联网、不装依赖）
│   ├── run_all.py           # 一次跑完全部
│   ├── *_check.py           # 各功能自检
│   ├── smoke.py             # 主流程冒烟
│   ├── fastapi.py 等        # 依赖桩：让 main.py 在没装依赖的机器上也能导入
│   └── PIL/                 # Pillow 的极简桩（真实渲染测试用 tests/nopil 走真 Pillow）
├── docs/
│   ├── DEPLOY.md            # 从零部署（systemd / Docker / 适配器 / 自检）
│   ├── 功能特性.md           # 逐项功能说明
│   └── CHANGELOG.txt        # 历史变更
├── .env.example
└── requirements.txt
```

---

## 自检

```bash
python tests/run_all.py
```

不需要联网、不需要装依赖（`tests/` 里放了 fastapi / httpx / openai / aiosqlite / dotenv / PIL 的桩）。全部通过时最后一行是：

```
src/main.py 全部自检通过
```

覆盖：主流程冒烟、旧说说清理、并发闸门、截图版式、危机关怀、审核规则、协议适配、NeroNet 认证、好友自动通过、昵称补齐、昵称缓存等。

想用真 Pillow 跑渲染样张，把 `tests/nopil` 放到 `sys.path` 最前面、并且不加载 `tests/PIL` 即可（见 `tests/nopil/__init__.py` 说明）。

---

## 截图素材

**本仓库不包含任何图片素材**：三个 base64 常量（`_CHAT_BACKGROUND_JPG_BASE64`、`_CHAT_BACKGROUND_PORTRAIT_JPG_BASE64`、`_ADMIN_BADGE_PNG_BASE64`）都是空字符串。也就是说，什么都不配时：

| 没配 | 效果 |
|---|---|
| `CHAT_BACKGROUND_PATH` | 所有投稿都是**纯白背景** |
| `CHAT_BACKGROUND_PORTRAIT_PATH` | 长投稿也用纯白（不会自动换竖版） |
| `ADMIN_BADGE_PATH` | 不发「管理员」徽标（只是不画小标记，权限照旧） |

想要接近截图里的效果，自己准备两张图并配到 `.env`：

```bash
CHAT_BACKGROUND_PATH=/opt/campus-wall/assets/bg-landscape.jpg       # 横版，建议 4:3
CHAT_BACKGROUND_PORTRAIT_PATH=/opt/campus-wall/assets/bg-portrait.jpg # 竖版，建议 2:3
ADMIN_BADGE_PATH=/opt/campus-wall/assets/badge.png                    # 透明底 PNG，文字随意
```

规则：横版按宽度铺满、高度不够就换竖版、竖版也不够就纯白 —— 全程**不拉伸**（横版只接受等比缩放；竖版按宽缩放后从顶部裁切）。

也可以直接把常量换成自己的 base64（分块 `"...""..."` 拼接，改完跑一次 `python tests/run_all.py`）。

---

## 已知限制

1. QQ 空间没有「列出我全部说说」的公开接口，`/清理旧说说` 只删得掉本程序发布并记了 `tid` 的投稿；手工发的说说得手动删。
2. 图片里的二维码、群号拦不住，只能靠人工发现后删稿。
3. 审核依赖 DeepSeek：服务异常时一律不放行（宁可不发，不发错的）。
4. 表情只能画进截图，不能单独发（空间没有表情 API）。
5. 自动化 + 机房 IP 天然比人工操作更容易被风控，频率控制和内容把关是唯一手段。
6. 每日备份只备数据库；`data/archive/` 里的图要自己 `tar`。

---

## 许可

[MIT](LICENSE)。用之前请读一遍上面的免责声明。

第三方依赖：

| 项目 | 许可 | 用途 |
|---|---|---|
| [qzone-sdk](https://github.com/Eganchiyu/qzone-sdk) | MIT | QQ 空间发布/删除的认证与 HTTP 传输 |
| FastAPI / Uvicorn | MIT / BSD | HTTP 与 WebSocket 服务 |
| httpx | BSD-3 | 下载图片、发请求 |
| Pillow | HPND | 截图渲染 |
| openai | Apache-2.0 | 调 DeepSeek 审核 |
| aiosqlite | MIT | 异步 SQLite |
| python-dotenv | BSD-3 | 读 `.env` |

适配器（NeroNet / NapCat / 其他 OneBot v11 实现）不属于本项目，请按其自身许可使用，本仓库不包含它们的任何代码或二进制。

---

## 致谢

- 协议层沿用 [OneBot v11](https://github.com/botuniverse/onebot-11) 标准。
- 空间发布逻辑参考过 `qzone-toolkit`、`astrbot_plugin_private_companion` 的公开实现（`richval` 字段顺序）。
- 审核提示词与拒绝文案是在真实校园墙运营中一点点磨出来的，欢迎提 PR 补充类别和话术。
