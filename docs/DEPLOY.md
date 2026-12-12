# 校园墙机器人 · 全新 Ubuntu 服务器部署手册

> 适用：一台**只有 Ubuntu**（22.04 / 24.04 均可）的干净服务器。
> 最终状态：服务器上有两个常驻服务 —— **SnowCat**（QQ 协议端，Docker）和 **本程序**（Python，systemd）。
>
> ⚠️ 协议端已从 NapCat 换成 **SnowCat（雪猫）**：NapCat 停止维护并删库了。
> SnowCat 仍是 OneBot v11，本手册里的协议层约定（3001 / 8080 / 反向 WS）完全不变，
> 但**装法变了**（NapCat 有现成镜像，SnowCat 要从源码构建），见第 3 节与 `snowcat/README.md`。

---

## 0. 先看懂架构（30 秒）

```
                    ┌──────────────────────────────┐
   手机 QQ 扫码登录 → │  SnowCat（Docker，一个 QQ 号）│
                    │   ┌─ WebUI   :6099          │
                    │   ├─ WS 服务端 :3001  ←──────┼── 本程序用 qzone-sdk 取 Cookie 发说说
                    │   └─ 反向 WS（客户端）───────┼──┐
                    └──────────────────────────────┘  │
                                                      │ ws://127.0.0.1:8080/onebot/v11/ws
                    ┌──────────────────────────────┐  │
                    │  本程序 main.py（systemd）    │←─┘
                    │   ┌─ HTTP/WebSocket :8080    │
                    │   ├─ DeepSeek 审核 API      │→ 外网
                    │   └─ QQ 空间发布            │→ 外网
                    └──────────────────────────────┘
```

**两个方向都要连**：

| 方向 | 谁连谁 | 地址 |
|---|---|---|
| 收消息 | SnowCat → 本程序 | `ws://127.0.0.1:8080/onebot/v11/ws`（SnowCat 里叫「反向 WebSocket / WebSocket 客户端」） |
| 发说说 | 本程序 → SnowCat | `ws://127.0.0.1:3001`（SnowCat 里叫「WebSocket 服务器」，token 留空） |

**端口原则**：`8080`（本程序）**只能监听 127.0.0.1**，它对适配器的 WS 入口**没有鉴权**，暴露到公网等于把事件注入权送给别人。`6099`（SnowCat WebUI）只在需要扫码/改配置时临时开放。

---

## 1. 系统准备

```bash
# 时区（截图时间、每日额度重置都按这个时区算）
sudo timedatectl set-timezone Asia/Shanghai

sudo apt update
sudo apt install -y python3 python3-venv python3-pip curl rsync unzip \
                    fontconfig tzdata fonts-noto-color-emoji
```

### 1.1 装鸿蒙 HarmonyOS Sans SC（中文字体，必做）

程序渲染中文用的是**鸿蒙 HarmonyOS Sans SC**，候选路径第一位就是
`/usr/share/fonts/truetype/harmonyos/HarmonyOS_Sans_SC_Bold.ttf`（`main.py:3238` 的 `_FONT_CANDIDATES`）。
字体文件从华为开发者联盟的[设计资源页](https://developer.huawei.com/consumer/cn/design/resource-V1/)下载
（HarmonyOS Sans 字体包，按官网的授权说明可免费商用），解压后是 `HarmonyOS_Sans_SC_Bold.ttf` 这类文件。

放到程序**默认就会去找**的位置，这样连配置都不用写：

```bash
# 在你自己的电脑上
scp HarmonyOS_Sans_SC_Bold.ttf root@<服务器IP>:/tmp/

# 服务器上
sudo mkdir -p /usr/share/fonts/truetype/harmonyos
sudo mv /tmp/HarmonyOS_Sans_SC_Bold.ttf /usr/share/fonts/truetype/harmonyos/
sudo chmod 644 /usr/share/fonts/truetype/harmonyos/*.ttf
sudo fc-cache -f
fc-list | grep -i harmonyos          # 应能看到 HarmonyOS Sans SC
```

**如果你手上是 Regular / Medium / 可变字体，或者想放在别处**，不用改代码，`.env` 里指一下就行：

```bash
FONT_PATH=/opt/campus-wall/fonts/HarmonyOS_Sans_SC_Regular.ttf
```

（`FONT_PATH` 优先级高于内置候选；另外程序还会自动 glob 搜
`/usr/share/fonts/**`、`/usr/local/share/fonts/**`、`~/.local/share/fonts/**` 下的 `HarmonyOS_Sans*`，
所以只要文件名对、装在常规目录里通常也能被认出来。）

装好并重启后，启动日志里应出现一行：

```
截图使用字体：/usr/share/fonts/truetype/harmonyos/HarmonyOS_Sans_SC_Bold.ttf
```

**这一步不能省**：找不到任何中文字体时程序不会报错，只会退化成 Pillow 内置位图字体 ——
截图里中文全变成方块，日志也只有一句 warning。
`fonts-noto-color-emoji` 单独负责 🔴😂 这类 emoji（鸿蒙字体没有 emoji 字形，缺了会画成空方框）。

---

## 2. 放程序 + 装依赖

```bash
sudo useradd -r -m -d /opt/campus-wall -s /usr/sbin/nologin campuswall
sudo mkdir -p /opt/campus-wall/data
sudo chown -R campuswall:campuswall /opt/campus-wall
```

把 `snowcat/main.py`（**适配 SnowCat 的那一份，不是根目录的旧版**）和 `snowcat/requirements.txt` 传上去：

```bash
scp snowcat/main.py snowcat/requirements.txt root@<服务器IP>:/opt/campus-wall/
sudo chown campuswall:campuswall /opt/campus-wall/main.py /opt/campus-wall/requirements.txt
```

```bash
cd /opt/campus-wall
sudo -u campuswall python3 -m venv .venv
sudo -u campuswall .venv/bin/pip install -U pip
sudo -u campuswall .venv/bin/pip install -r requirements.txt
```

> `qzone-sdk` 的安装名就是程序自己提示的那个：`pip install "qzone-sdk[napcat]"`（见 `main.py:5303`）。
> 这个 `[napcat]` 是 qzone-sdk 的固定叫法，指的是「从 OneBot 的 WS 服务端取 Cookie」，
> SnowCat 一样适用，不用改。
> 装不上时先看是不是没开 `python3-venv`，或国内网络需要加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

---

## 3. 装 SnowCat（Docker）

NapCat 没有现成镜像可用了，SnowCat 要**从源码构建**（官方只发 Windows 启动器）。
`project/snowcat/` 这个目录里已经准备好一套可直接用的 Docker 方案：Dockerfile、entrypoint、
compose 文件，外加一份**适配过的 main.py**。详细说明见 `snowcat/README.md`，这里是主线：

```bash
# 若没装 docker
curl -fsSL https://get.docker.com | sudo sh
sudo systemctl enable --now docker

# 把 snowcat/ 整个目录传到服务器（含 54 MB 的 SnowCatQQ-6.0.0.zip），然后：
cd /opt/campus-wall/snowcat
docker compose build          # 5–15 分钟，第一次要下 node 和 QQ 安装包
docker compose up -d
docker compose logs -f        # 看到 WebUI 地址就说明起来了
```

> **arm64 服务器**（部分云主机）要先改 `docker-compose.yml` 里的 `QQ_APPIMAGE_URL`，
> 把结尾换成 `..._arm64.AppImage`，否则容器起来后 QQ 跑不动。

### 3.1 登录 QQ

浏览器开 `http://<服务器IP>:6099/webui/`，密码是 compose 里的 `NAPCAT_WEBUI_SECRET_KEY`
（默认写的 `change-me-please`，**先改掉再启动**）。扫码登录，登录态存在 `snowcat/data/`。

> 扫码期间需要放行 6099（云服务器还要在**安全组**里放行）。扫完建议关掉公网 6099。

### 3.2 配置两个 WebSocket（关键）

WebUI → **网络配置**，确认/新增：

| 类型 | 端口 / URL | 说明 |
|---|---|---|
| WebSocket 服务器 | `127.0.0.1:3001`，**token 留空** | 给本程序取 Cookie 发说说用（qzone-sdk 的 NapCat 模式不支持 token） |
| 反向 WebSocket（WebSocket 客户端） | `ws://127.0.0.1:8080/onebot/v11/ws` | 让 SnowCat 把收到的消息推给本程序 |

保存后 SnowCat 会立刻尝试连接 —— 此时本程序还没启动，报连接失败是正常的。

---

## 4. 写 `.env`

```bash
sudo -u campuswall tee /opt/campus-wall/.env >/dev/null <<'EOF'
# ---------- 必填 ----------
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxx
ADMIN_WHITELIST=111111111          # 管理员：全部管理命令
REVIEWER_WHITELIST=222222222      # 审核员：只能删帖/封禁/解封（且必须带理由）

# ---------- 强烈建议改 ----------
HOST=127.0.0.1                    # 默认 0.0.0.0；WS 入口无鉴权，务必只监听本机
PORT=8080
OWNER_QQ=<你的QQ>                 # 所有者：可任免管理员/审核员、清空旧说说
DAILY_MESSAGE_LIMIT=9             # 每人每天投稿条数，0 点重置
DATA_DIR=/opt/campus-wall/data    # 数据库、存档、审核日志都在这

# ---------- 可选 ----------
# FONT_PATH=/opt/campus-wall/fonts/HarmonyOS_Sans_SC_Regular.ttf   # 换字重/换字体时才需要
# CHAT_BACKGROUND_PATH=/opt/campus-wall/assets/chat_bg.jpg         # 换截图背景图
# ADMIN_BADGE_PATH=/opt/campus-wall/assets/admin_badge.png         # 换「管理员」徽标

# 内存保护：同时处理（解码/渲染/送审）的投稿上限。4GB 内存建议保持 2。
# 超出就排队（先到先渲染），排队**不会**打断，只是让用户多等；
# 排队超过 QUEUE_NOTICE_SECONDS 秒会给用户发一条「还在队列里」的提示。
# MAX_CONCURRENT_SUBMISSIONS=2
# QUEUE_NOTICE_SECONDS=30

# ---------- 管理群（强烈建议配） ----------
# 把机器人拉进一个只有管理员/审核员的群，群里 @机器人 发命令就能操作，
# 举报/反馈会发到这个群。0 = 不启用。
# 注意：疑似心理危机的投稿【不会】发到群里，只会私聊 CRISIS_OWNER_QQ。
# STAFF_GROUP_ID=123456789
# GROUP_REQUIRE_PREFIX=false        # true = 群里也必须带 / 前缀才认
# RECALL_WINDOW_HOURS=24            # 发布后多久内还能「撤回」（超时只能删帖）
# SHUTDOWN_TIMEOUT_SECONDS=20       # 退出时等「正在处理的投稿」收尾的上限（秒）

# ---------- 每日备份（默认开） ----------
# BACKUP_ENABLED=true
# BACKUP_HOUR=3                     # 每天凌晨 3 点（按 DISPLAY_TIMEZONE）
# BACKUP_KEEP=14                    # 保留最近 14 份
# BACKUP_DIR=/opt/campus-wall/data/backup

# ---------- 心理危机关键词（默认已够用，一般不用改） ----------
# 命中就拦下不发布，先回关怀消息 + 热线，再把原文私聊给你。
# 默认表里是「想去死」而不是「去死」：后者会把「某某去死」这种骂人也算进来。
# 改这一项等于整表替换，所以要把默认的也抄全：
# CRISIS_KEYWORDS=自杀,自尽,轻生,不想活,活不下去,想死,想去死,死了算了,跳楼,跳河,割腕,上吊,安眠药,烧炭,结束生命,了结自己,自残,伤害自己,割自己,不想活下去了,没有活下去的意义
# CRISIS_OWNER_QQ=<你的QQ>          # 命中后【会把原文】私聊发给这些人

# ---------- 长投稿换用竖版背景 ----------
# CHAT_BACKGROUND_PORTRAIT_PATH=/opt/campus-wall/assets/chat_bg_portrait.jpg

# ---------- 发说说（默认 napcat 模式：复用适配器的登录态，SnowCat 同一套） ----------
QZONE_AUTH_MODE=napcat
QZONE_WS_URL=ws://127.0.0.1:3001
QZONE_VISIBLE=1

# ---------- 迁移专用：跑完删掉 ----------
PURGE_BEFORE=2026-10-31
EOF
sudo chmod 600 /opt/campus-wall/.env
sudo chown campuswall:campuswall /opt/campus-wall/.env
```

> 从旧服务器带来的 `.env` 里如果写的是 `SUPER_ADMIN_WHITELIST`，程序会按「旧布局」兼容读入并打一条 warning
> （此时它的语义是**审核员**名单）。建议直接改成上面的新名字，避免以后自己看混。

---

## 5. 注册 systemd 服务

```bash
sudo tee /etc/systemd/system/campus-wall.service >/dev/null <<'EOF'
[Unit]
Description=QQ Campus Wall Bot
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
User=campuswall
Group=campuswall
WorkingDirectory=/opt/campus-wall
ExecStart=/opt/campus-wall/.venv/bin/python /opt/campus-wall/main.py
Restart=always
RestartSec=5
# 日志进 journald：journalctl -u campus-wall -f
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now campus-wall
```

> 用 `python main.py` 而不是 `uvicorn main:app`：程序自己读 `HOST`/`PORT` 再起 uvicorn（`main.py` 末尾），
> 两条命令等价，但前者能让 `.env` 的端口配置也生效。

---

## 6. 首次启动自检（照顺序做）

**① 看启动日志**

```bash
sudo journalctl -u campus-wall -n 40 --no-pager
```

必须能看到这几行：

```
校园墙服务启动：cwd=/opt/campus-wall .env=/opt/campus-wall/.env .env已加载=True ...size=... sha256=...
DeepSeek 密钥：sk-****abcd（来源=...）
```
`sha256=` 与你本地 `sha256sum main.py` 对一下 —— 这个项目历史上被「传了新文件但旧进程还在跑」坑过好几次，日志里这个指纹就是为此加的。

真正的字体路径不会在启动时就打印（第一次渲染才加载），**发完第一条测试投稿后**再 `journalctl -n 60` 看有没有：

```
截图使用字体：/usr/share/fonts/truetype/harmonyos/HarmonyOS_Sans_SC_Bold.ttf
```

出现 `未找到任何中文字体候选` 就说明鸿蒙字体没放对位置。

**② HTTP 探活**

```bash
curl -s http://127.0.0.1:8080/healthz
# {"status":"ok","connections":1,...}
```

`connections` 必须是 **1**。是 0 说明 SnowCat 的反向 WS 没连上 —— 回去检查 3.2 的 URL 和程序是否在跑。

**③ 用所有者 QQ 私聊机器人发命令**

```
/状态
```

应回：运行状态、适配器连接 1 个（并显示「适配器：SnowCat 6.0.0 协议 v11」）、所有者/管理员/审核员人数、每日额度 9 条、存档路径。

**④ 跑一条真实投稿**

用另一个 QQ 加机器人好友 —— **验证消息里必须写「投稿」或「校园墙」**（默认 `FRIEND_REQUIRE_KEYWORD=true`，关键词见 `FRIEND_KEYWORDS`），否则请求会被直接拒绝。
加好友成功后机器人会回一段使用说明 → 发一句话 + 一张图 → 等约 1 分钟 → 应收到「投稿已发布」，并在 QQ 空间看到带图说说（配文默认 `#校园墙投稿#`）。
截图默认 720 宽：短投稿是 720×540 的走廊背景版式，超过 4:3 高度的长投稿会自动换成竖版背景（顶部对齐裁切，不拉伸），再长就整页纯白。

**⑤ 验证存档与日志**

```bash
sudo ls /opt/campus-wall/data/archive/     # 形如 Q7M2K_246813579
sudo cat /opt/campus-wall/data/audit/审核操作日志.txt
```

**⑥ 迁移清理**

`PURGE_BEFORE=2026-10-31` 会在启动后**后台**逐条删掉该日期前发过的说说（每条间隔 0.5 秒），
删完看日志，然后**把这行从 .env 删掉并重启**，否则每次重启都会再扫一遍。

也可以随时手动执行（仅所有者）：

```
/清理诊断 2026-10-31          # 只看不删：库里多少条、其中多少条真能删、早于这天有几条
/清理旧说说 2026-10-31        # 真删
```

> **如果换了新程序、旧说说却一条都没少**，先发 `/清理诊断 2026-10-31`，对着结果看：
> ① `全部记录 0 条` —— 新服务器的 `data/` 是空的，数据库没从旧服务器搬过来，
>    机器人根本不知道空间上有哪些说说（把旧服务器的 `data/submissions.db` 拷过来再执行，或手动删）；
> ② `真能删掉 0 条` —— 有投稿记录但都没有 `qzone_tid`，说明它们不是本机器人发布成功的；
> ③ `早于 … 的已发布投稿：0 条` —— 截止日期写错了（写成了更早的日期）；
> ④ 命令返回「失败 N 条」—— 看 `data/audit/审核操作日志.txt` 里的具体报错（多为 Cookie 失效）。
>
> 清理是**按需触发**的：不配 `PURGE_BEFORE`、也不发命令，程序不会自己删历史投稿；
> 启动日志会打印「未配置 PURGE_BEFORE：不会自动清理历史投稿」提醒。

**⑦ 验证管理群 / 举报 / 备份**

拉一个只有管理员和审核员的 QQ 群，把机器人（校园墙号）拉进去，把它设成 `STAFF_GROUP_ID`，重启后：

```
# 在群里 @机器人 发：
@校园墙号 /状态
```

应当**在群里**收到回复并 @ 你。发一句 `/举报 K7F2M 这条挂了我同学`（普通同学也能用），
管理群会收到一条【举报】消息 + 该投稿的截图。

备份按 `BACKUP_HOUR`（默认凌晨 3 点）跑，也可以重启后手动确认目录：

```bash
sudo ls -lh /opt/campus-wall/data/backup/     # submissions-20261114-030000.db
```

---

## 7. 防火墙 / 安全组

| 端口 | 是否需要公网 | 用途 |
|---|---|---|
| 8080 | ❌ 绝对不要 | 程序 WS 入口，**无鉴权** |
| 3001 | ❌ 不要 | SnowCat WS 服务端，供本程序本机取 Cookie |
| 6099 | ⚠️ 仅扫码/改配置时临时开放 | SnowCat WebUI |
| 22 | ✅ | SSH |

```bash
sudo ufw allow 22/tcp
sudo ufw enable
```

---

## 8. 日常运维

```bash
sudo systemctl status campus-wall          # 状态
sudo journalctl -u campus-wall -f          # 实时日志
sudo systemctl restart campus-wall         # 改完 .env 必须重启
sudo docker logs -f snowcat                # SnowCat 日志（掉线重扫码看这里）
sudo docker compose -f /opt/campus-wall/snowcat/docker-compose.yml logs -f   # 同上，compose 写法
```

**备份**（数据库 + 存档 + 审核日志都在这一个目录里）：

程序自己每天凌晨（`BACKUP_HOUR`）会把数据库热备一份到 `data/backup/submissions-*.db`，
保留最近 `BACKUP_KEEP` 份；**快照里只有数据库**，存档图片和审核日志请照下面这条整体打包：

```bash
sudo tar czf /root/campus-wall-$(date +%F).tar.gz -C /opt/campus-wall data .env
```

要恢复到某一天的快照：`systemctl stop campus-wall` → 用备份文件覆盖 `data/submissions.db` → `systemctl start campus-wall`。

**升级程序**：

```bash
scp main.py root@<服务器IP>:/opt/campus-wall/main.py.new
sudo mv /opt/campus-wall/main.py.new /opt/campus-wall/main.py
sudo systemctl restart campus-wall
sudo journalctl -u campus-wall -n 20 --no-pager   # 核对 sha256 指纹变了
```

---

## 9. 常见故障对照表

| 现象 | 原因 | 处理 |
|---|---|---|
| `/healthz` 里 `connections: 0` | SnowCat 反向 WS 没连上 | 检查 3.2 的 URL、程序是否在跑、`HOST` 是否被改成公网以外地址 |
| 收到消息但发不出说说 | `qzone-sdk` 未装 / Cookie 过期 / 3001 没开 | 日志里搜 `qzone-sdk`、`QZONE`；确认 SnowCat 仍在线（掉线要重扫码） |
| `docker compose build` 找不到 zip | 源码包没放进 `snowcat/` | 把 `SnowCatQQ-6.0.0.zip` 放到 `snowcat/` 再构建 |
| 容器起来又退出 | QQ 依赖库缺失 / AppImage 架构不对 | `docker compose logs snowcat`；arm64 要换 `_arm64.AppImage` |
| `/状态` 里「适配器：」是空的 | 版本探测超时 | 不影响收发；重启容器再看 |
| 截图里中文是方块 | 没装鸿蒙字体 / 路径不对 | 放到 `/usr/share/fonts/truetype/harmonyos/` 后 `fc-cache -f`，或在 `.env` 里设 `FONT_PATH`；日志会打印实际用的字体 |
| 截图里 emoji 是空框 | 没装 emoji 字体 | `sudo apt install fonts-noto-color-emoji` |
| 「你发的图片没能读取成功」 | 图源下载失败 | 新版本会告诉你具体原因（第几条、主机、错误）；重发一次通常就好 |
| 改 `.env` 不生效 | 没重启，或从别的目录启动读到了另一份 `.env` | 看启动日志里的 `.env=` 路径；`systemctl restart` |
| 命令没反应 | QQ 不在名单里 / 用了别人 | `/状态` 确认角色；名单只认 `.env` 与 `data/roles.json` |
| 别人加好友一直被拒 | 验证消息里没写关键词 | 让他写「投稿」或「校园墙」，或把 `FRIEND_REQUIRE_KEYWORD=false` |
| 换新程序后旧说说没被删 | 清理是按需触发的（`PURGE_BEFORE` / `清理旧说说`），且只能删库里记了 tid 的 | 先 `/清理诊断 2026-10-31` 看条数，再 `/清理旧说说 2026-10-31` |
| 日志刷 `时区 xxx 无法解析` | 缺 tzdata | `sudo apt install tzdata`（新版已改成只警告一次） |
| 投稿「卡住」很久不动 | 同时处理的投稿已达上限（默认 2 篇），在排队 | `/状态` 看「正在渲染 / 渲染排队」；内存够可调大 `MAX_CONCURRENT_SUBMISSIONS` |
| 进程被 OOM 杀掉（`dmesg` 见 `Out of memory`） | 同时渲染太多带图投稿 | 把 `MAX_CONCURRENT_SUBMISSIONS` 保持或调到 1；加 swap：`sudo fallocate -l 2G /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile` |
| 微信/QQ 群里 @机器人 没反应 | 群号没配 / 不是管理群 / 没 @ | `.env` 里配 `STAFF_GROUP_ID` 并重启；群里必须 @机器人（或带 `/` 前缀）；别的群一律不理 |
| 举报发出去没反应 | 没配 `STAFF_GROUP_ID` | 配好管理群并重启，用户会收到「已转给管理员」的回执 |
| 「超过撤回时限」 | `RECALL_WINDOW_HOURS`（默认 24 小时）已过 | 用 `删帖 <编号> <理由>`，它没有时间限制 |
| 没有生成备份 | `BACKUP_ENABLED=false`，或还没到 `BACKUP_HOUR` | 看启动日志「每日备份：每天 03:00…」；重启不会立刻补备份 |
| 日志里出现「疑似自我伤害倾向」 | 投稿命中危机关键词或审核判为 `crisis` | 这条**不会发布**；原文只会私聊发给 `CRISIS_OWNER_QQ`（不发管理群），请尽快私下联系该同学 |

---

## 10. 命令速查（发私聊，前缀 `/`）

**所有者**：`设置管理员 <QQ>` `取消管理员 <QQ>` `设置审核员 <QQ>` `取消审核员 <QQ>` `清理旧说说 <日期>`

**管理员**：`停止账号活动` `恢复账号活动` `状态` `删帖 <编号> <理由>` `撤回 <编号> [理由]` `封禁 <QQ> [天数] <理由>`
`解封 <QQ>` `拉黑用户 <QQ>` `查作者 <编号>` `重置限额 <QQ> [提示语]` `重置全体限额` `审核日志 [编号]` `清理诊断 [日期]` `帮助`

**审核员**：`删帖 <编号> <理由>` `撤回 <编号> [理由]` `封禁 <QQ> [天数] <理由>` `解封 <QQ>` `帮助`

**所有人**：`举报 <编号> <说明>` `反馈 <想说的话>`（会转发到管理群）

> 删帖与封禁**必须带理由**（编号/QQ 后面得有内容），否则直接拒绝执行 —— 这是为了防止误操作且事后可追溯。
> 撤回只在发布后 `RECALL_WINDOW_HOURS`（默认 24 小时）内有效，超时请改用删帖。
> 管理群里的命令可以不带 `/`，只要 @机器人 就行；私聊必须带 `/`。
