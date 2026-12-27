# TapPlay 活跃度跟踪系统

持续跟踪 [play.taptap.com](https://play.taptap.com)（TapTap Play 网页游戏平台）的公开数据：每天自动统计 **游戏数量、玩过人数、点赞数、评论数、作品发布、创作者、内容更新、热搜** 等社区活跃度指标，并以 **每日新增** 为主、**累计总量** 为辅做图表展示。

- 📊 在线仪表盘（每日自动更新）：<https://hellozerozone.github.io/taptapplay/>
- 📦 仓库：<https://github.com/hellozerozone/taptapplay>
- ⚙️ 每日采集由 **GitHub Actions 云端** 执行（`.github/workflows/daily.yml`），不依赖本机是否开机 / 合盖休眠

---

## 一、指标口径

| 指标 | 来源 | 口径 |
|---|---|---|
| 游戏数量 | `games/index.json` + `/api/xd/` | 目录游戏 + 社区开放作品（已剔除重复） |
| 玩过人数 `plays` | `/api/xd/` op=`feed.stats`（匿名可用） | 平台展示的「N+人玩过」**下界取整值**，档位 1/2/5×10ⁿ（如 2000 = 2,000+ 人玩过），作品跨档才跳变 |
| 点赞 `likes` | 同上 | 精确值 |
| 评论 `comments` | 同上 | 精确值 |
| 热搜 UV | op=`search.hot` | 搜索词独立访客数（真实搜索行为） |
| 精选 / 推荐 / 质量分 qs / 更新层级 | 目录 | 运营位与质量代理指标 |

> ⚠️ **精确游玩次数、留存、回流** 只在创作者工作室接口 `creator.stats`（需登录创作者账号），平台不对外公开，第三方拿不到全平台数据。
> ⚠️ **没有历史序列**：平台接口只返回「当前值」。因此每日新增从首次统计的次日起逐日累积 —— **2026-12-27 为基线日**（只记总量），2026-12-28 起每天产生「新增」。

**热度指数**（透明公式，见 `analyze.py` 文件头，用于热度榜排序）：
- 目录游戏：`heat = 100×精选 + 30×推荐 + 2×qs + 15/8×(major/minor) + 20/10×(3天/7天内上架)`
- 社区作品：`heat = 30×推荐位 + 20/10×(3天/7天内发布)`

### 每日新增口径（`activity.py` → `data/activity_history.jsonl`）

对每款作品取「今日值 − 上次采集值」的正向部分再求和（`xxx_new = Σ max(0, 今日 − 上次)`），上次快照里没有的作品按 0 起算：

| 字段 | 含义 |
|---|---|
| `plays_new` | 当日新增玩过人数（下界）= `plays_new_existing` 老作品增长 + `plays_new_works` 新收录作品贡献 |
| `plays_net` | 玩过合计净增 = 今日合计 − 上次合计（扣除下架/消失作品 `plays_lost`） |
| `likes_new` / `likes_net` | 当日新增点赞 / 点赞净增（精确值，同理拆 `existing` / `works`） |
| `comments_new` / `comments_net` | 当日新增评论 / 评论净增（精确值） |
| `active_works` | 当日活跃作品数：玩过 / 点赞 / 评论 任一有增长的作品数（另拆 `active_works_plays/likes/comments`） |
| `published_new` | 当日新发布作品 = 目录新上架（`added`==今日 `published_catalog`）+ 社区新发布（`published_day`==今日 `published_community`） |
| `new_works_total` | 较上次快照新收录的作品数（含作者普查新发现的旧作品，与 `published_new` 分开看，避免把旧作品累计值误当当日新增） |
| `new_creators` | 较上次新增的社区创作者数 |
| `catalog_updated` | `contentVersion` 变化的目录游戏数（开发者活跃度） |
| `*_total` | 当日累计总量：`plays_total` 玩过合计（下界）、`likes_total`、`comments_total`、`works_total` |

---

## 二、云端每日定时任务（GitHub Actions）

### 为什么本机定时任务不可靠

macOS 笔记本「插电 + 合盖」默认**仍会进入睡眠**（除非外接显示器并关闭自动睡眠，或 `sudo pmset -a disablesleep 1`）。睡眠期间：

- launchd 的 `StartCalendarInterval` **不会唤醒电脑**，错过的触发只在下次唤醒后合并补跑一次，持续合盖就会整天跳过；
- 跑到一半进入睡眠，进程会被挂起，醒来才继续。

历史日志里已有实证：2026-12-27 任务 09:04 开始、12:40 才结束（中途休眠）；12-22、12-24 快照直接缺失；12-25 到 16:01 才跑完。

所以把每日采集迁到 **GitHub Actions**：由 GitHub 的云端机器执行，与你的电脑是否合盖、休眠、断网无关。

### 工作方式

- **触发**：每天 `cron: '17 19 * * *'`（UTC 19:17 = 北京时间次日 03:17，错开整点拥堵）+ 支持手动 `workflow_dispatch`。GitHub 定时任务常有 0~4 小时延迟，即便延到上午仍在同一北京日；脚本内部固定按 `Asia/Shanghai` 计算「今天」，与 runner 时区无关。
- **流程**：`collector.py`（采集 + 计算每日新增）→ `analyze.py`（日报 + CSV）→ `dashboard.py`（仪表盘）→ 自动提交 `data/`、`reports/`、`docs/index.html` 回仓库 → GitHub Pages 发布 `docs/`。
- **不会影响已有 Pages**：本站点是项目站点 `https://hellozerozone.github.io/taptapplay/`，与 `taptap-report`、用户主页 `hellozhaozheng.github.io` 各自独立仓库、独立部署、独立路径，互不覆盖。
- 公开仓库的 Actions 不扣分钟数；每日自动提交也让仓库保持活跃，避免定时工作流因 60 天无活动被 GitHub 自动停用。
- 仓库只提交精简数据，每日增长约 130 KB（快照 gzip 后 ~110 KB）。

### 手动触发 / 查看状态

```bash
gh workflow run daily-collect -R hellozerozone/taptapplay   # 立即在云端跑一次
gh run list -R hellozerozone/taptapplay -L 5                 # 查看最近运行
gh run watch -R hellozerozone/taptapplay                     # 跟踪最新一次运行
```

### 本机定时任务（已停用）

原 macOS LaunchAgent `com.zero.tapplay-tracker`（每天 09:00）已 `bootout` 并移除 plist，避免与云端任务重复采集。需要本地立即跑一次：

```bash
./daily.sh          # 采集 + 分析 + 仪表盘（约 15 分钟，取决于网络）
open reports/dashboard.html
```

---

## 三、文件结构

```
TAPPlay/
├── collector.py          # 采集器：目录 JSON + 社区 API + feed.stats + 热搜 → 精简快照 + 活跃度日指标
├── openworks.py          # 社区开放作品采集（推荐流翻页 + 逐创作者普查）、热搜、feed.stats
├── activity.py           # ★ 社区活跃度日指标：相邻两天快照 → 每日新增（玩过/点赞/评论/活跃作品…）
├── store.py              # 公共存储：统一北京时间、快照 .json.gz 读写、JSONL 工具
├── analyze.py            # 分析器：生成日报 + 趋势 CSV（含每日新增列）
├── dashboard.py          # 仪表盘生成器：reports/dashboard.html
├── daily.sh              # 本地手动入口（采集 + 分析 + 仪表盘）
├── .github/workflows/daily.yml   # ★ 云端每日定时任务（GitHub Actions）
├── docs/index.html       # ★ GitHub Pages 发布页（dashboard.html 副本，每日自动更新）
├── deploy/com.zero.tapplay-tracker.plist  # 已停用的旧本机 LaunchAgent（仅存档，未加载）
├── data/
│   ├── snapshots/YYYY-MM-DD.json.gz  # 每日精简快照（入库）
│   ├── activity_history.jsonl        # ★ 每日活跃度指标（总量 + 每日新增 + 增长榜，入库）
│   ├── platform_history.jsonl        # 平台级每日指标（入库）
│   ├── creators_history.jsonl        # 每位目录创作者每日一行（入库）
│   ├── search_hot_history.jsonl      # 每日热搜词（入库）
│   ├── authors_seen.json             # 社区作者缓存（入库，普查不漏作者）
│   ├── games_history.jsonl / open_games_history.jsonl  # 本地全量明细（不入库）
│   └── *.log
└── reports/
    ├── dashboard.html                # 本地仪表盘预览（不入库，发布页在 docs/）
    ├── report-YYYY-MM-DD.md          # 每日分析报告（入库）
    └── trend_platform.csv            # 平台趋势 CSV（含每日新增列，入库）
```

## 四、数据来源

- `https://play.taptap.com/games/index.json` — 目录游戏 / 创作者 / 分类
- `POST https://play.taptap.com/api/xd/` — `open.recommended`、`open.creatorWorks`、`feed.stats`（玩过/点赞/评论）、`search.hot`
- `https://play.taptap.com/version.json` — 站点版本（尽力获取）

匿名访问、礼貌限速（请求间隔 ≥0.25s），无登录、无爬虫对抗。

## 五、仪表盘与日报内容

**仪表盘 `docs/index.html`（在线）/ `reports/dashboard.html`（本地）**：

1. KPI 卡片：总作品数、目录游戏、社区作品、社区创作者、玩过人数(下界)、点赞数合计、评论数合计（均带当日新增）、今日活跃作品、今日新发布作品、玩过≥100 作品、首页精选
2. **社区活跃度 · 每日新增**：每日新增玩过人数（老作品增长 + 新收录作品堆叠）、每日新增点赞数、每日新增评论数、每日活跃作品数、每日新增作品（目录上架 + 社区发布，按发布日回溯全部历史）、每日目录内容更新、今日增长榜 Top 12
3. **累计总量**：玩过人数合计（下界）、点赞数合计、评论数合计、作品总数累计（目录 + 社区）
4. 原有模块：社区开放作品、采集期趋势、分类分布、质量分分布、玩过人数榜 Top 20、热搜榜、热搜 UV 趋势、游戏热度榜 Top 20、创作者榜 Top 15、采集记录

每张图右上角可切换「表格」视图；深浅色主题自动适配。

**日报 `reports/report-YYYY-MM-DD.md`**：平台总览 → 社区活跃度·每日新增（含今日增长榜）→ 与上次采集对比（新增/下架/内容更新/推荐位变动）→ 热度榜 / 玩过人数榜 / 社区热度 / 热搜 → 创作者榜 → 增长趋势 → 分类分布。
