# 发布前要你拍板的两件事

这份文件夹已经可以直接 `git init` 上传了。图片素材已按你的要求全部去掉（详见下面第 1 节）。剩下两件事只有你能决定。

---

## 1. 截图素材：已经去掉了

发布版的 `src/main.py` 里三个 base64 常量都换成了空字符串：

| 常量 | 现在 | 不配的效果 |
|---|---|---|
| `_CHAT_BACKGROUND_JPG_BASE64` | `""` | 投稿截图纯白底 |
| `_CHAT_BACKGROUND_PORTRAIT_JPG_BASE64` | `""` | 长投稿也是纯白，不换竖版 |
| `_ADMIN_BADGE_PNG_BASE64` | `""` | 不画「管理员」徽标 |

代码里留了降级路径：常量空 → `chat_background_bytes()` / `admin_badge_bytes()` 直接返回 `None`，渲染时按纯白 / 不画处理，不会报错。

**你自己的部署不受影响**：服务器上跑的是带照片的那份（`src/main.py` 正本没动）。

**想要图的人怎么配**（README 里也写了）：

```bash
CHAT_BACKGROUND_PATH=/path/bg-landscape.jpg
CHAT_BACKGROUND_PORTRAIT_PATH=/path/bg-portrait.jpg
ADMIN_BADGE_PATH=/path/badge.png
```

顺带一提：删素材后 `src/main.py` 从 758 KB 降到约 320 KB，仓库体积小了不少。

---

## 2. 默认所有者已清空

发布版里我改了三处默认值（都从 `("10001",)` 改成 `()`）：

| 位置 | 原来是 | 现在是 |
|---|---|---|
| `owner_whitelist` | `("10001",)` | `()` |
| `support_contact_qq` | `("10001",)` | `()` |
| `crisis_owner_qq` | `("10001",)` | `()` |

**原因**：开源项目不该硬编码某个真实 QQ 当「所有者」。别人 clone 下去就有一个陌生人是 owner，是很糟的设计。

**对你的影响**：服务器上的 `.env` 必须显式写 `OWNER_QQ=10001`，否则你不再是所有者，四个任免命令和 `/清理旧说说` 都会提示「仅所有者」。

**发布前请确认**（在你服务器上跑）：

```bash
grep -E '^(OWNER_QQ|SUPPORT_CONTACT_QQ|CRISIS_OWNER_QQ)=' /opt/campus-wall/.env
```

三个都有值就没问题。`SUPPORT_CONTACT_QQ` 决定限额提示、举报回执里写谁的 QQ，建议补上。

---

## 3. 版权人署名

`LICENSE` 里现在是：

```
Copyright (c) 2026 liwanxi <liwanxi@66ccff.vip>
```

MIT 协议要求写版权人。想换成 GitHub ID 或别的邮箱，改这一行即可。

---

# 上传步骤

```bash
cd github/campus-wall

git init
git add -A
git status                      # 确认没有 .env、data/、图片、zip

git commit -m "feat: 校园墙投稿机器人（MIT）"

# 在 GitHub 上先建空仓库（不要勾选 README/LICENSE），然后：
git remote add origin git@github.com:<你的账号>/<仓库名>.git
git branch -M main
git push -u origin main
```

上传前最后确认一遍：

```bash
# 1) 没有密钥
grep -rIn 'sk-[A-Za-z0-9]\{20,\}' . || echo "OK: 没有真 key"

# 2) 没有个人数据
grep -rIn '10001\|10002\|10005' . || echo "OK: 没有真实 QQ"

# 3) 没有图片素材
grep -rIn '_CHAT_BACKGROUND_JPG_BASE64 = ("' . || echo "OK: 没有内嵌图"

# 4) 自检能过
python tests/run_all.py
```

---

# 顺手提一句

- 仓库名建议 `campus-wall` 或 `qq-campus-wall-bot`，描述写「QQ 校园墙投稿机器人：合并长截图 + 大模型审核 + 自动发空间」。
- 建议在仓库设置里勾上 **Issues**，关掉 **Wiki**（`docs/` 已经够用）。
- 如果担心被恶意利用，可以在 README 顶部保留现在那段免责声明，并加一句「禁止用于未经授权的账号」。
- `.github/workflows/` 里我没有放 CI。想做的话，一个最小 job 就够：`pip install pyflakes && python -m pyflakes src/main.py && python tests/run_all.py`（自检不联网、不装依赖，很适合做 CI）。
