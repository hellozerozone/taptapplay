#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TapPlay 仪表盘生成器: data/*.jsonl + snapshots → reports/dashboard.html
单文件自包含 HTML(内嵌数据), 双击即可打开, 无需服务器; 自动更新于每日任务。
"""
import json
import os
from datetime import date

import store  # 统一时区 / 快照(gz)读写
from analyze import heat_score, open_heat_score  # 复用同一热度公式

ROOT = store.ROOT
DATA = store.DATA
REPORTS = os.path.join(ROOT, "reports")

QS_BINS = [(45, 49), (50, 54), (55, 59), (60, 64), (65, 69), (70, 74), (75, 79), (80, 84), (85, 89)]


def build_payload():
    plat = sorted(store.load_jsonl(os.path.join(DATA, "platform_history.jsonl")), key=lambda r: r["date"])
    creators_hist = store.load_jsonl(os.path.join(DATA, "creators_history.jsonl"))
    snaps = store.list_snapshot_days()
    if not snaps or not plat:
        raise SystemExit("no data yet - run collector.py first")

    today = snaps[-1]
    prev_day = snaps[-2] if len(snaps) >= 2 else None
    cur = store.load_snapshot(today)
    games = {g["id"]: g for g in cur.get("games") or []}
    plat_row = plat[-1]
    prev_row = next((r for r in plat if r["date"] == prev_day), None) if prev_day else None

    # ---- 社区活跃度日指标 (data/activity_history.jsonl) ----
    act_all = store.load_activity()
    act_today = next((r for r in reversed(act_all) if r.get("date") == today), None)
    stats_rows = [r for r in act_all if r.get("stats_collected")]
    delta_rows = [r for r in stats_rows if r.get("plays_new") is not None]
    baseline_row = next((r for r in stats_rows if r.get("baseline")), None)

    def ser(rows, key):
        return [r.get(key) for r in rows]

    act = {
        "dates": [r["date"] for r in delta_rows],
        "hasDelta": bool(delta_rows),
        "baselineDate": baseline_row["date"] if baseline_row else (stats_rows[0]["date"] if stats_rows else None),
        "baseline": {"date": baseline_row["date"], "plays_total": baseline_row.get("plays_total"),
                     "likes_total": baseline_row.get("likes_total"),
                     "comments_total": baseline_row.get("comments_total")} if baseline_row else None,
        "today": act_today,
        "gainers": (act_today or {}).get("top_gainers") or [],
        "series": {
            "plays": ser(delta_rows, "plays_new"),
            "plays_existing": ser(delta_rows, "plays_new_existing"),
            "plays_works": ser(delta_rows, "plays_new_works"),
            "likes": ser(delta_rows, "likes_new"),
            "likes_existing": ser(delta_rows, "likes_new_existing"),
            "likes_works": ser(delta_rows, "likes_new_works"),
            "comments": ser(delta_rows, "comments_new"),
            "comments_existing": ser(delta_rows, "comments_new_existing"),
            "comments_works": ser(delta_rows, "comments_new_works"),
            "active_works": ser(delta_rows, "active_works"),
            "active_plays": ser(delta_rows, "active_works_plays"),
            "active_likes": ser(delta_rows, "active_works_likes"),
            "active_comments": ser(delta_rows, "active_works_comments"),
            "new_creators": ser(delta_rows, "new_creators"),
            "catalog_updated": ser(delta_rows, "catalog_updated"),
        },
        "totals": {
            "dates": [r["date"] for r in stats_rows],
            "plays": ser(stats_rows, "plays_total"),
            "likes": ser(stats_rows, "likes_total"),
            "comments": ser(stats_rows, "comments_total"),
            "works": ser(stats_rows, "works_total"),
        },
    }

    # KPI(今日新增优先: delta = 每日新增; 无日新增口径时退回较上次采集差值)
    def kpi(label, val, prev_val=None, fmt=None, sub=None, delta=None):
        d = delta
        if d is None and prev_val is not None and isinstance(val, (int, float)) and isinstance(prev_val, (int, float)):
            d = round(val - prev_val, 3)
        return {"label": label, "value": val, "delta": d, "fmt": fmt, "sub": sub}

    def prev_of(key):
        return prev_row.get(key) if prev_row else None

    at = act_today or {}
    active_sub = None
    if at.get("active_works") is not None:
        active_sub = "玩过+{} · 点赞+{} · 评论+{}".format(
            at.get("active_works_plays") or 0, at.get("active_works_likes") or 0, at.get("active_works_comments") or 0)
    pub_sub = None
    if at:
        pub_sub = "目录 {} · 社区 {}".format(at.get("published_catalog") or 0, at.get("published_community") or 0)
    kpis = [
        kpi("总作品数", plat_row.get("all_games_total", plat_row["games_total"]), prev_of("all_games_total")),
        kpi("目录游戏", plat_row["games_total"], prev_of("games_total")),
        kpi("社区作品", plat_row.get("open_games_total"), prev_of("open_games_total")),
        kpi("社区创作者", plat_row.get("open_creators_total"), prev_of("open_creators_total")),
        kpi("玩过人数(下界)", plat_row.get("plays_sum"), prev_of("plays_sum"), delta=at.get("plays_new")),
        kpi("点赞数合计", plat_row.get("likes_sum"), prev_of("likes_sum"), delta=at.get("likes_new")),
        kpi("评论数合计", plat_row.get("comments_sum"), prev_of("comments_sum"), delta=at.get("comments_new")),
        kpi("今日活跃作品", at.get("active_works"), None, sub=active_sub),
        kpi("今日新发布作品", at.get("published_new"), None, sub=pub_sub),
        kpi("玩过≥100作品", plat_row.get("plays_ge100"), prev_of("plays_ge100")),
        kpi("首页精选", plat_row["featured_count"], prev_of("featured_count")),
    ]

    # 回溯增长(按上架日, 建站至今)
    by_day = {}
    for g in games.values():
        a = g.get("added")
        if a:
            by_day[a] = by_day.get(a, 0) + 1
    retro_dates = sorted(by_day)
    cum = 0
    retro = [{"date": d, "new": by_day[d]} for d in retro_dates]
    retro_cum = [{"date": d, "cum": (cum := cum + by_day[d])} for d in retro_dates]

    # 社区作品(按发布日)
    open_games = {g["id"]: g for g in (cur.get("open_games") or []) if g.get("id")}
    pub_by_day = {}
    for g in open_games.values():
        d = g.get("published_day")
        if d:
            pub_by_day[d] = pub_by_day.get(d, 0) + 1
    open_pub_dates = sorted(pub_by_day)
    cum2 = 0
    open_pub = [{"date": d, "new": pub_by_day[d]} for d in open_pub_dates]
    open_cum = [{"date": d, "cum": (cum2 := cum2 + pub_by_day[d])} for d in open_pub_dates]

    # 作品总数累计(目录上架累计 + 社区发布累计, 按日回溯)
    all_pub_dates = sorted(set(by_day) | set(pub_by_day))
    c1 = c2 = 0
    retro_total = []
    for d in all_pub_dates:
        c1 += by_day.get(d, 0)
        c2 += pub_by_day.get(d, 0)
        retro_total.append({"date": d, "new_catalog": by_day.get(d, 0), "new_community": pub_by_day.get(d, 0),
                            "cum_catalog": c1, "cum_community": c2, "cum_total": c1 + c2})

    # 社区热度榜
    oheat = sorted(open_games.values(), key=lambda g: -open_heat_score(g, today))[:10]
    open_heat_rows = [{
        "title": g.get("title"), "id": g.get("id"), "heat": open_heat_score(g, today),
        "recommended": bool(g.get("recommended")), "published_day": g.get("published_day"),
        "creator": g.get("creator_name") or g.get("creator"),
    } for g in oheat]

    # 热搜词 (真实搜索行为 UV)
    hot_rows = cur.get("hot_search") or []

    # 玩过人数榜 (feed.stats plays: 平台展示的 "N+人玩过" 下界取整值)
    all_play = list(games.values()) + list(open_games.values())
    plays_top_rows = sorted(all_play, key=lambda g: (-(g.get("plays") or 0), -(g.get("likes") or 0)))[:20]
    plays_top = [{
        "title": g.get("title") or g.get("id"), "id": g.get("id"),
        "plays": g.get("plays") or 0, "likes": g.get("likes") or 0, "comments": g.get("comments") or 0,
        "source": "目录" if g.get("id") in games else "社区",
        "creator": g.get("creator_name") or g.get("creator") or "-",
    } for g in plays_top_rows]

    # 热搜 UV 日度趋势 (用户活跃代理): 每日 top10 的 uv24h 合计 + top1 uv24h
    hot_hist = store.load_jsonl(os.path.join(DATA, "search_hot_history.jsonl"))
    hb = {}
    for h in hot_hist:
        d = h.get("date")
        if not d:
            continue
        b = hb.setdefault(d, {"sum_uv24h": 0, "top1_uv24h": 0, "top1_term": None})
        b["sum_uv24h"] += h.get("uv24h") or 0
        if h.get("rank") == 1:
            b["top1_uv24h"] = h.get("uv24h") or 0
            b["top1_term"] = h.get("term")
    hot_trend = [{"date": d, **hb[d]} for d in sorted(hb)]

    # 采集期趋势
    trend = {
        "dates": [r["date"] for r in plat],
        "games": [r["games_total"] for r in plat],
        "creators": [r["creators_total"] for r in plat],
        "open_games": [r.get("open_games_total") for r in plat],
        "featured": [r["featured_count"] for r in plat],
        "recommended": [r["recommended_count"] for r in plat],
        "avg_qs": [r.get("avg_qs") for r in plat],
        "plays_sum": [r.get("plays_sum") for r in plat],
    }

    # 分类分布
    cats = {}
    for g in games.values():
        c = g.get("category") or "?"
        cats[c] = cats.get(c, 0) + 1
    cat_list = sorted(cats.items(), key=lambda x: -x[1])
    top_cats = cat_list[:12]
    other = sum(n for _, n in cat_list[12:])
    cat_rows = [{"name": c, "n": n} for c, n in top_cats]
    if other:
        cat_rows.append({"name": "其他", "n": other})

    # 质量分直方图
    qs_rows = []
    for lo, hi in QS_BINS:
        n = sum(1 for g in games.values() if isinstance(g.get("qs"), (int, float)) and lo <= g["qs"] <= hi)
        qs_rows.append({"label": "{}–{}".format(lo, hi), "n": n})

    # 热度榜
    heat = sorted(games.values(), key=lambda g: -heat_score(g, today))[:20]
    heat_rows = [{
        "title": g.get("title"), "id": g.get("id"), "heat": heat_score(g, today),
        "featured": bool(g.get("featured")), "recommended": bool(g.get("recommended")),
        "qs": g.get("qs"), "qt": g.get("qt"), "updateTier": g.get("updateTier"),
        "added": g.get("added"), "creator": g.get("creator"), "plays": g.get("plays"),
    } for g in heat]

    # 创作者榜
    cs = [r for r in creators_hist if r["date"] == today]
    cs = sorted(cs, key=lambda r: (-r.get("games", 0), -(r.get("avg_qs") or 0)))[:15]
    creator_rows = [{"name": r.get("name"), "creator": r["creator"], "games": r.get("games", 0),
                     "avg_qs": r.get("avg_qs"), "featured": r.get("featured", 0)} for r in cs]

    return {
        "meta": {
            "dataDate": today,
            "generatedAt": cur.get("fetched_at"),
            "collectedDays": len(plat),
            "catalogSha": cur.get("catalog_sha"),
        },
        "kpis": kpis,
        "act": act,
        "retro": retro,
        "retroCum": retro_total,
        "openPub": open_pub,
        "openCum": open_cum,
        "openHeat": open_heat_rows,
        "playsTop": plays_top,
        "hotSearch": hot_rows,
        "hotTrend": hot_trend,
        "trend": trend,
        "cats": cat_rows,
        "qsHist": qs_rows,
        "heat": heat_rows,
        "creators": creator_rows,
        "collected": [{"date": r["date"], "games": r["games_total"], "open": r.get("open_games_total", 0),
                       "creators": r["creators_total"],
                       "featured": r["featured_count"], "recommended": r["recommended_count"],
                       "avg_qs": r.get("avg_qs"), "added_today": r.get("added_today", 0),
                       "plays": r.get("plays_sum"), "likes": r.get("likes_sum"), "comments": r.get("comments_sum"),
                       "open_today": r.get("open_published_today")} for r in plat[-30:]],
    }


TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TapPlay 热度追踪</title>
<style>
:root {
  color-scheme: light;
  --page: #f9f9f9; --surface-1: #ffffff;
  --ink-1: #191919; --ink-2: #666666;
  --grid: #e7e7e7; --baseline: #c2c2c2; --border: rgba(11,11,11,.10);
  --s1: #257de0; --s2: #f47230;
  --seq-track: #cce3fd;
  --up: #006c10; --down: #dc3c3d;
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) {
    color-scheme: dark;
    --page: #0b0b0b; --surface-1: #191919;
    --ink-1: #efefef; --ink-2: #9c9c9c;
    --grid: #303030; --baseline: #474747; --border: rgba(255,255,255,.10);
    --s1: #338ced; --s2: #e76624;
    --seq-track: #0e3d7e;
    --up: #53c556; --down: #eb6263;
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #0b0b0b; --surface-1: #191919;
  --ink-1: #efefef; --ink-2: #9c9c9c;
  --grid: #303030; --baseline: #474747; --border: rgba(255,255,255,.10);
  --s1: #338ced; --s2: #e76624;
  --seq-track: #0e3d7e;
  --up: #53c556; --down: #eb6263;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--page); color: var(--ink-1);
  font: 14px/1.5 system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
.wrap { max-width: 1180px; margin: 0 auto; padding: 24px 20px 48px; }
header.top { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-bottom: 4px; }
h1 { font-size: 20px; font-weight: 650; margin: 0; }
.meta { color: var(--ink-2); font-size: 12.5px; }
.theme-btn {
  margin-left: auto; font: inherit; font-size: 12.5px; color: var(--ink-2);
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px;
  padding: 4px 10px; cursor: pointer;
}
.note {
  font-size: 12.5px; color: var(--ink-2); background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 10px; padding: 8px 12px; margin: 10px 0 18px;
}
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-bottom: 16px; }
.tile {
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px;
}
.tile .label { font-size: 12.5px; color: var(--ink-2); }
.tile .value { font-size: 26px; font-weight: 600; margin-top: 2px; }
.tile .delta { font-size: 12px; margin-top: 2px; color: var(--ink-2); }
.tile .delta .up { color: var(--up); font-weight: 600; }
.tile .delta .down { color: var(--down); font-weight: 600; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 14px; }
@media (max-width: 820px) { .grid2 { grid-template-columns: 1fr; } }
.card {
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 12px;
  padding: 14px 16px 12px; margin-bottom: 14px; min-width: 0;
}
.card h2 { font-size: 14.5px; font-weight: 600; margin: 0 0 2px; }
.card .sub { font-size: 12px; color: var(--ink-2); margin-bottom: 8px; }
.card-head { display: flex; align-items: baseline; gap: 8px; }
.sec { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin: 26px 2px 10px; }
.sec h2 { font-size: 16px; font-weight: 650; margin: 0; }
.sec span { font-size: 12px; color: var(--ink-2); }
.view-btn {
  margin-left: auto; font: inherit; font-size: 11.5px; color: var(--ink-2);
  background: none; border: 1px solid var(--border); border-radius: 7px;
  padding: 2px 8px; cursor: pointer; flex: none;
}
.view-btn:hover { color: var(--ink-1); }
svg text { font: 11px system-ui, -apple-system, sans-serif; }
.axis-t { fill: var(--ink-2); }
.dlabel { fill: var(--ink-1); font-weight: 600; }
.grid-l { stroke: var(--grid); stroke-width: 1; shape-rendering: crispEdges; }
.base-l { stroke: var(--baseline); stroke-width: 1; shape-rendering: crispEdges; }
.hit { fill: transparent; }
.mark { transition: filter .08s ease; }
.mark.hot { filter: brightness(1.12); }
:root[data-theme="dark"] .mark.hot, .dark-mode .mark.hot { filter: brightness(1.3); }
.empty { color: var(--ink-2); font-size: 13px; padding: 34px 0; text-align: center; }
/* 表格 */
table.tv { width: 100%; border-collapse: collapse; font-size: 12.5px; }
table.tv th { text-align: left; color: var(--ink-2); font-weight: 500; padding: 6px 8px; border-bottom: 1px solid var(--grid); }
table.tv td { padding: 6px 8px; border-bottom: 1px solid var(--grid); font-variant-numeric: tabular-nums; }
table.tv td.num, table.tv th.num { text-align: right; }
.chip {
  display: inline-block; font-size: 11px; border: 1px solid var(--border); border-radius: 20px;
  padding: 0 7px; line-height: 17px; color: var(--ink-2); margin-right: 4px; white-space: nowrap;
}
.chip.strong { color: var(--ink-1); font-weight: 600; }
.lg { display: inline-flex; align-items: center; gap: 5px; }
.lg .sw { display: inline-block; width: 10px; height: 10px; border-radius: 3px; }
/* meter list */
.mrow { display: grid; grid-template-columns: 200px 1fr 46px; gap: 10px; align-items: center; padding: 5px 0; }
.mrow .mname { font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mrow .mname small { color: var(--ink-2); }
.meter { height: 10px; background: var(--seq-track); border-radius: 5px; overflow: hidden; }
.meter > i { display: block; height: 100%; background: var(--s1); border-radius: 0 5px 5px 0; }
.mrow .mval { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; font-size: 12.5px; }
@media (max-width: 700px) { .mrow { grid-template-columns: 130px 1fr 40px; } }
/* tooltip */
#tip {
  position: fixed; z-index: 50; pointer-events: none; display: none;
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 9px;
  box-shadow: 0 4px 16px rgba(0,0,0,.14); padding: 8px 11px; font-size: 12px; min-width: 120px;
}
#tip .tt { color: var(--ink-2); margin-bottom: 4px; font-size: 11.5px; }
#tip .r { display: flex; align-items: center; gap: 7px; margin-top: 2px; }
#tip .k { width: 12px; height: 2px; border-radius: 1px; flex: none; }
#tip .v { font-weight: 700; font-variant-numeric: tabular-nums; }
#tip .n { color: var(--ink-2); }
footer { color: var(--ink-2); font-size: 12px; margin-top: 18px; line-height: 1.7; }
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <h1>TapPlay 热度追踪</h1>
    <span class="meta" id="meta"></span>
    <button class="theme-btn" id="themeBtn" type="button">主题: 自动</button>
  </header>
  <div class="note">⚠️ 平台不公开精确游玩次数与留存。<b>玩过人数</b>为平台展示的「N+人玩过」下界取整值（档位 1/2/5×10ⁿ，作品跨档才跳变）；
    <b>点赞 / 评论</b>为精确值。热度 = 100×精选 + 30×推荐 + 2×质量分(qs) + 15/8×(major/minor) + 20/10×(3天/7天内上架)。
    数据源 play.taptap.com 公开目录与 /api/xd/ <span id="sha"></span>。</div>

  <div class="kpis" id="kpis"></div>

  <div class="sec"><h2>社区活跃度 · 每日新增</h2><span id="actSub"></span></div>

  <div class="grid2">
    <div class="card" data-card="actPlays">
      <div class="card-head"><h2>每日新增玩过人数</h2><button class="view-btn" data-toggle-view="actPlays" type="button">表格</button></div>
      <div class="sub"><span class="lg"><i class="sw" style="background:var(--s1)"></i>老作品增长</span> <span class="lg"><i class="sw" style="background:var(--s2)"></i>新收录作品</span> · 较上次采集的增量 · 玩过为下界取整值，跨档才跳变</div>
      <div class="chart-box" id="c-actPlays"></div>
      <div class="table-box" hidden id="t-actPlays"></div>
    </div>
    <div class="card" data-card="actLikes">
      <div class="card-head"><h2>每日新增点赞数</h2><button class="view-btn" data-toggle-view="actLikes" type="button">表格</button></div>
      <div class="sub">全部作品点赞数较上次采集的正向增量（精确值）</div>
      <div class="chart-box" id="c-actLikes"></div>
      <div class="table-box" hidden id="t-actLikes"></div>
    </div>
    <div class="card" data-card="actComments">
      <div class="card-head"><h2>每日新增评论数</h2><button class="view-btn" data-toggle-view="actComments" type="button">表格</button></div>
      <div class="sub">全部作品评论数较上次采集的正向增量（精确值）</div>
      <div class="chart-box" id="c-actComments"></div>
      <div class="table-box" hidden id="t-actComments"></div>
    </div>
    <div class="card" data-card="actActive">
      <div class="card-head"><h2>每日活跃作品数</h2><button class="view-btn" data-toggle-view="actActive" type="button">表格</button></div>
      <div class="sub">当日玩过 / 点赞 / 评论 任一指标有增长的作品数</div>
      <div class="chart-box" id="c-actActive"></div>
      <div class="table-box" hidden id="t-actActive"></div>
    </div>
  </div>

  <div class="grid2">
    <div class="card" data-card="retroNew">
      <div class="card-head"><h2>每日新增作品</h2><button class="view-btn" data-toggle-view="retroNew" type="button">表格</button></div>
      <div class="sub"><span class="lg"><i class="sw" style="background:var(--s1)"></i>目录上架</span> <span class="lg"><i class="sw" style="background:var(--s2)"></i>社区发布</span> · 按上架日 / 发布日回溯全部历史</div>
      <div class="chart-box" id="c-retroNew"></div>
      <div class="table-box" hidden id="t-retroNew"></div>
    </div>
    <div class="card" data-card="actUpdates">
      <div class="card-head"><h2>每日目录内容更新</h2><button class="view-btn" data-toggle-view="actUpdates" type="button">表格</button></div>
      <div class="sub">contentVersion 发生变化的目录游戏数（开发者活跃度）</div>
      <div class="chart-box" id="c-actUpdates"></div>
      <div class="table-box" hidden id="t-actUpdates"></div>
    </div>
  </div>

  <div class="card" data-card="gainers">
    <div class="card-head"><h2>今日增长榜 Top 12</h2></div>
    <div class="sub" id="gainersSub"></div>
    <div id="gainersTable"></div>
  </div>

  <div class="sec"><h2>累计总量</h2><span>每日新增看上方，这里看总量走势与盘子大小</span></div>

  <div class="grid2">
    <div class="card" data-card="playsTrend">
      <div class="card-head"><h2>玩过人数合计（下界）</h2><button class="view-btn" data-toggle-view="playsTrend" type="button">表格</button></div>
      <div class="sub">全部作品 plays 合计 · 阶梯式数值，作品跨过 10/20/50/100… 档位时跳变</div>
      <div class="chart-box" id="c-playsTrend"></div>
      <div class="table-box" hidden id="t-playsTrend"></div>
    </div>
    <div class="card" data-card="likesTrend">
      <div class="card-head"><h2>点赞数合计</h2><button class="view-btn" data-toggle-view="likesTrend" type="button">表格</button></div>
      <div class="sub">全部作品点赞总数（精确值）· 自首次统计起逐日累计</div>
      <div class="chart-box" id="c-likesTrend"></div>
      <div class="table-box" hidden id="t-likesTrend"></div>
    </div>
    <div class="card" data-card="commentsTrend">
      <div class="card-head"><h2>评论数合计</h2><button class="view-btn" data-toggle-view="commentsTrend" type="button">表格</button></div>
      <div class="sub">全部作品评论总数（精确值）· 自首次统计起逐日累计</div>
      <div class="chart-box" id="c-commentsTrend"></div>
      <div class="table-box" hidden id="t-commentsTrend"></div>
    </div>
    <div class="card" data-card="retroCum">
      <div class="card-head"><h2>作品总数累计</h2><button class="view-btn" data-toggle-view="retroCum" type="button">表格</button></div>
      <div class="sub"><span class="lg"><i class="sw" style="background:var(--s1)"></i>目录上架累计</span> <span class="lg"><i class="sw" style="background:var(--s2)"></i>社区发布累计</span> · 按上架 / 发布日回溯</div>
      <div class="chart-box" id="c-retroCum"></div>
      <div class="table-box" hidden id="t-retroCum"></div>
    </div>
  </div>

  <div class="card" data-card="openPub">
    <div class="card-head"><h2>社区开放作品</h2><button class="view-btn" data-toggle-view="openPub" type="button">表格</button></div>
    <div class="sub" id="openSub"></div>
    <div class="chart-box" id="c-openPub"></div>
    <div class="table-box" hidden id="t-openPub"></div>
    <div id="openHeatTable"></div>
  </div>

  <div class="card" data-card="trend">
    <div class="card-head"><h2>采集期趋势</h2><button class="view-btn" data-toggle-view="trend" type="button">表格</button></div>
    <div class="sub">每日定时采集快照对比（目录游戏数 / 创作者总数）</div>
    <div class="chart-box" id="c-trend"></div>
    <div class="table-box" hidden id="t-trend"></div>
  </div>

  <div class="grid2">
    <div class="card" data-card="cats">
      <div class="card-head"><h2>分类分布</h2><button class="view-btn" data-toggle-view="cats" type="button">表格</button></div>
      <div class="sub">当前目录内游戏数量 · 前 12 类</div>
      <div class="chart-box" id="c-cats"></div>
      <div class="table-box" hidden id="t-cats"></div>
    </div>
    <div class="card" data-card="qs">
      <div class="card-head"><h2>质量分分布</h2><button class="view-btn" data-toggle-view="qs" type="button">表格</button></div>
      <div class="sub">qs 质量分（46–84）按 5 分一档</div>
      <div class="chart-box" id="c-qs"></div>
      <div class="table-box" hidden id="t-qs"></div>
    </div>
  </div>

  <div class="card" data-card="playsTop">
    <div class="card-head"><h2>玩过人数榜 Top 20</h2><button class="view-btn" data-toggle-view="playsTop" type="button">表格</button></div>
    <div class="sub">平台每款游戏展示的「N+人玩过」字段（plays，按 1/2/5×10ⁿ 下界取整，如 2000 = 2,000+ 人玩过）· 目录 + 社区全部作品</div>
    <div class="chart-box" id="c-playsTop"></div>
    <div class="table-box" hidden id="t-playsTop"></div>
  </div>

  <div class="card" data-card="hotSearch">
    <div class="card-head"><h2>热搜榜 · 用户行为数据</h2><button class="view-btn" data-toggle-view="hotSearch" type="button">表格</button></div>
    <div class="sub">搜索热词的独立访客数（UV）—— 平台公开的最接近「游玩人数」的行为指标 · CTR = 搜索后点击游玩的转化率 · 🔥 = 飙升词</div>
    <div class="chart-box" id="c-hotSearch"></div>
    <div class="table-box" hidden id="t-hotSearch"></div>
  </div>

  <div class="card" data-card="hotTrend">
    <div class="card-head"><h2>热搜 UV 趋势 · 用户活跃代理</h2><button class="view-btn" data-toggle-view="hotTrend" type="button">表格</button></div>
    <div class="sub">每日热搜 Top10 的搜索独立访客合计（uv24h）与 Top1 词 UV —— 真实搜索行为，可近似反映平台活跃用户走势</div>
    <div class="chart-box" id="c-hotTrend"></div>
    <div class="table-box" hidden id="t-hotTrend"></div>
  </div>

  <div class="card">
    <div class="card-head"><h2>游戏热度榜 Top 20</h2></div>
    <div class="sub" id="heatSub"></div>
    <div id="heatTable"></div>
  </div>

  <div class="card">
    <div class="card-head"><h2>创作者榜 Top 15</h2></div>
    <div class="sub">按作品数量排序</div>
    <div id="creatorList"></div>
  </div>

  <div class="card">
    <div class="card-head"><h2>采集记录</h2></div>
    <div class="sub">最近 30 次采集的平台指标</div>
    <div id="colTable"></div>
  </div>

  <footer id="foot"></footer>
</div>
<div id="tip"></div>

<script>
const DATA = __TAPPLAY_DATA__;

/* ---------- 主题 ---------- */
const themeBtn = document.getElementById('themeBtn');
const THEMES = ['auto', 'light', 'dark'];
let theme = localStorage.getItem('tp-theme') || 'auto';
applyTheme();
themeBtn.onclick = () => {
  theme = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
  localStorage.setItem('tp-theme', theme);
  applyTheme();
};
function applyTheme() {
  if (theme === 'auto') document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', theme);
  themeBtn.textContent = '主题: ' + ({auto: '自动', light: '浅色', dark: '深色'})[theme];
}

/* ---------- 工具 ---------- */
const $ = s => document.querySelector(s);
const fmtInt = n => n == null ? '-' : Number(n).toLocaleString('en-US');
function unionDates(a, b) { return [...new Set([...a, ...b])].sort(); }
function svgEl(tag, attrs, parent) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(el);
  return el;
}
function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
const INK2 = () => cssVar('--ink-2');
const S1 = () => cssVar('--s1');
const S2 = () => cssVar('--s2');
const SURF = () => cssVar('--surface-1');
const GRIDC = () => cssVar('--grid');
const BASEC = () => cssVar('--baseline');

function ticks(max, n) { // 0-based clean ticks
  const raw = max / n;
  const mag = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1))));
  for (const m of [1, 2, 5, 10]) { const s = m * mag; if (s >= raw) return s; }
  return 10 * mag;
}
const shortDate = d => d.slice(5); // MM-DD

/* ---------- tooltip ---------- */
const tip = document.getElementById('tip');
function tipShow(x, y, build) {
  tip.textContent = '';
  build(tip);
  tip.style.display = 'block';
  const r = tip.getBoundingClientRect();
  let L = x + 14, T = y + 14;
  if (L + r.width > innerWidth - 8) L = x - r.width - 14;
  if (T + r.height > innerHeight - 8) T = y - r.height - 14;
  tip.style.left = L + 'px'; tip.style.top = T + 'px';
}
function tipHide() { tip.style.display = 'none'; }
function tipRow(tipEl, val, name, color) {
  const r = document.createElement('div'); r.className = 'r';
  const k = document.createElement('span'); k.className = 'k'; k.style.background = color;
  const v = document.createElement('span'); v.className = 'v'; v.textContent = val;
  const n = document.createElement('span'); n.className = 'n'; n.textContent = name;
  r.append(k, v, n); tipEl.appendChild(r);
}

/* ---------- 列图 ---------- */
function colChart(el, rows, opt) { // rows: [{date,label,n}]
  const data = rows.filter(r => typeof r.n === 'number');
  if (!data.length) { el.innerHTML = '<div class="empty">暂无数据</div>'; return; }
  const W = el.clientWidth || 480, H = 240, M = {t: 14, r: 8, b: 26, l: 34};
  const max = Math.max(...data.map(r => r.n));
  const step = ticks(max, 4);
  const yMax = Math.max(step, Math.ceil(max / step) * step);
  M.l = Math.max(M.l, fmtInt(yMax).length * 6.6 + 10);
  const pw = W - M.l - M.r, ph = H - M.t - M.b;
  const svg = svgEl('svg', {viewBox: `0 0 ${W} ${H}`, width: '100%'}, null);
  svg.style.display = 'block';
  const y = v => M.t + ph - (v / yMax) * ph;
  for (let t = 0; t <= yMax; t += step) {
    svgEl('line', {x1: M.l, x2: W - M.r, y1: y(t), y2: y(t), class: t === 0 ? 'base-l' : 'grid-l'}, svg);
    const tx = svgEl('text', {x: M.l - 6, y: y(t) + 4, 'text-anchor': 'end', class: 'axis-t'}, svg);
    tx.textContent = fmtInt(t);
  }
  const n = data.length;
  const band = pw / n, bw = Math.min(24, Math.max(6, band * 0.62));
  data.forEach((r, i) => {
    const cx = M.l + band * i + band / 2;
    const x0 = cx - bw / 2, y0 = y(r.n), h = Math.max(y(0) - y0, 1);
    const g = svgEl('g', {class: 'mark'}, svg);
    const rad = Math.min(4, bw / 2, h / 2);
    svgEl('path', {d: `M${x0},${y0 + rad} a${rad},${rad} 0 0 1 ${rad},${-rad} h${bw - 2 * rad} a${rad},${rad} 0 0 1 ${rad},${rad} v${h - rad} h${-bw} Z`,
                   fill: opt.color(), rx: 4}, g);
    if ((opt.labelMode === 'maxlast' && (r.n === max || i === n - 1)) || opt.labelMode === 'all') {
      const lb = svgEl('text', {x: cx, y: y0 - 5, 'text-anchor': 'middle', class: 'dlabel'}, svg);
      lb.textContent = fmtInt(r.n);
    }
    const tl = svgEl('text', {x: cx, y: H - 8, 'text-anchor': 'middle', class: 'axis-t'}, svg);
    tl.textContent = opt.xTick(r, i, n);
    const hit = svgEl('rect', {x: M.l + band * i, y: M.t, width: band, height: ph, class: 'hit'}, svg);
    hit.addEventListener('pointermove', e => {
      g.classList.add('hot');
      tipShow(e.clientX, e.clientY, tEl => {
        const tt = document.createElement('div'); tt.className = 'tt'; tt.textContent = opt.tipTitle(r);
        tEl.appendChild(tt);
        tipRow(tEl, fmtInt(r.n), opt.tipName(r), opt.color());
      });
    });
    hit.addEventListener('pointerleave', () => { g.classList.remove('hot'); tipHide(); });
  });
  el.textContent = ''; el.appendChild(svg);
}

/* ---------- 堆叠列图 ---------- */
function stackedColChart(el, dates, series, opt) {
  const n = dates.length;
  if (!n) { el.innerHTML = '<div class="empty">暂无数据</div>'; return; }
  const totals = dates.map((_, i) => series.reduce((s, sr) => s + (sr.values[i] || 0), 0));
  const max = Math.max(...totals, 1);
  const W = el.clientWidth || 480, H = 240, M = {t: 14, r: 8, b: 26, l: 34};
  const step = ticks(max, 4);
  const yMax = Math.max(step, Math.ceil(max / step) * step);
  M.l = Math.max(M.l, fmtInt(yMax).length * 6.6 + 10);
  const pw = W - M.l - M.r, ph = H - M.t - M.b;
  const svg = svgEl('svg', {viewBox: `0 0 ${W} ${H}`, width: '100%'}, null);
  svg.style.display = 'block';
  const y = v => M.t + ph - (v / yMax) * ph;
  for (let t = 0; t <= yMax; t += step) {
    svgEl('line', {x1: M.l, x2: W - M.r, y1: y(t), y2: y(t), class: t === 0 ? 'base-l' : 'grid-l'}, svg);
    const tx = svgEl('text', {x: M.l - 6, y: y(t) + 4, 'text-anchor': 'end', class: 'axis-t'}, svg);
    tx.textContent = fmtInt(t);
  }
  const band = pw / n, bw = Math.min(24, Math.max(6, band * 0.62));
  dates.forEach((d, i) => {
    const cx = M.l + band * i + band / 2, x0 = cx - bw / 2;
    let bottom = 0; // 自底向上堆叠
    const topIdx = series.map(s => (s.values[i] || 0) > 0).lastIndexOf(true);
    series.forEach((s, si) => {
      const v = s.values[i] || 0;
      if (v <= 0) return;
      const yTop = y(bottom + v), yBot = y(bottom);
      const h = Math.max(yBot - yTop, 1);
      const g = svgEl('g', {class: 'mark'}, svg);
      const rad = si === topIdx ? Math.min(4, bw / 2, h / 2) : 0;
      if (rad > 0) {
        svgEl('path', {d: `M${x0},${yTop + rad} a${rad},${rad} 0 0 1 ${rad},${-rad} h${bw - 2 * rad} a${rad},${rad} 0 0 1 ${rad},${rad} v${h - rad} h${-bw} Z`, fill: s.color}, g);
      } else {
        svgEl('rect', {x: x0, y: yTop, width: bw, height: h, fill: s.color}, g);
      }
      // 非顶段的上边缘画 2px 表面色分隔线
      if (si !== topIdx) {
        svgEl('rect', {x: x0, y: yTop, width: bw, height: 2, fill: SURF()}, svg);
      }
      bottom += v;
    });
    if (totals[i] > 0 && (totals[i] === max || i === n - 1)) {
      const lb = svgEl('text', {x: cx, y: y(totals[i]) - 5, 'text-anchor': 'middle', class: 'dlabel'}, svg);
      lb.textContent = fmtInt(totals[i]);
    }
    const tl = svgEl('text', {x: cx, y: H - 8, 'text-anchor': 'middle', class: 'axis-t'}, svg);
    tl.textContent = opt.xTick(d, i, n);
    const hit = svgEl('rect', {x: M.l + band * i, y: M.t, width: band, height: ph, class: 'hit'}, svg);
    hit.addEventListener('pointermove', e => {
      tipShow(e.clientX, e.clientY, tEl => {
        const tt = document.createElement('div'); tt.className = 'tt'; tt.textContent = d;
        tEl.appendChild(tt);
        series.forEach(s => tipRow(tEl, fmtInt(s.values[i] || 0), s.name, s.color));
        tipRow(tEl, fmtInt(totals[i]), '合计', BASEC());
      });
    });
    hit.addEventListener('pointerleave', tipHide);
  });
  el.textContent = ''; el.appendChild(svg);
}

/* ---------- 横向排名条 ---------- */
function hBarChart(el, rows, opt) {
  if (!rows.length) { el.innerHTML = '<div class="empty">暂无数据</div>'; return; }
  const W = el.clientWidth || 480, rowH = 26, M = {t: 6, r: 44, b: 6, l: 96};
  const H = M.t + rows.length * rowH + M.b;
  const max = Math.max(...rows.map(r => r.n));
  const svg = svgEl('svg', {viewBox: `0 0 ${W} ${H}`, width: '100%'}, null);
  svg.style.display = 'block';
  rows.forEach((r, i) => {
    const yc = M.t + i * rowH + rowH / 2;
    const bw = Math.max((r.n / max) * (W - M.l - M.r), 2);
    const g = svgEl('g', {class: 'mark'}, svg);
    svgEl('path', {d: `M${M.l},${yc - 7} h${bw - 4} a4,4 0 0 1 4,4 v3 a4,4 0 0 1 -4,4 h-${bw - 4} Z`, fill: opt.color()}, g);
    const nm = svgEl('text', {x: M.l - 8, y: yc + 4, 'text-anchor': 'end', class: 'axis-t'}, svg);
    nm.textContent = r.label;
    const vb = svgEl('text', {x: M.l + bw + 6, y: yc + 4, class: 'dlabel'}, svg);
    vb.textContent = fmtInt(r.n);
    const hit = svgEl('rect', {x: 0, y: M.t + i * rowH, width: W, height: rowH, class: 'hit'}, svg);
    hit.addEventListener('pointermove', e => {
      g.classList.add('hot');
      tipShow(e.clientX, e.clientY, tEl => {
        tipRow(tEl, fmtInt(r.n) + ' 款', r.name, opt.color());
      });
    });
    hit.addEventListener('pointerleave', () => { g.classList.remove('hot'); tipHide(); });
  });
  el.textContent = ''; el.appendChild(svg);
}

/* ---------- 折线/面积图(多系列+十字线) ---------- */
function lineChart(el, dates, series, opt) {
  const n = dates.length;
  if (n < 2) { el.innerHTML = '<div class="empty">采集数据积累中（当前 ' + n + ' 天）—— 之后每天自动补齐</div>'; return; }
  const W = el.clientWidth || 900, H = 260, M = {t: 16, r: (opt && opt.r) || 96, b: 26, l: 44};
  const all = series.flatMap(s => s.values).filter(v => typeof v === 'number');
  const vmax = Math.max(...all);
  const stepL = ticks(vmax, 4);
  const yMax = Math.max(stepL, Math.ceil(vmax / stepL) * stepL);
  M.l = Math.max(M.l, fmtInt(yMax).length * 6.6 + 10);
  const pw = W - M.l - M.r, ph = H - M.t - M.b;
  const svg = svgEl('svg', {viewBox: `0 0 ${W} ${H}`, width: '100%'}, null);
  svg.style.display = 'block';
  const x = i => M.l + (n === 1 ? pw / 2 : (i / (n - 1)) * pw);
  const y = v => M.t + ph - (v / yMax) * ph;
  for (let t = 0; t <= yMax; t += stepL) {
    svgEl('line', {x1: M.l, x2: W - M.r, y1: y(t), y2: y(t), class: t === 0 ? 'base-l' : 'grid-l'}, svg);
    const tx = svgEl('text', {x: M.l - 6, y: y(t) + 4, 'text-anchor': 'end', class: 'axis-t'}, svg);
    tx.textContent = fmtInt(t);
  }
  const step = Math.max(1, Math.floor(n / 7));
  dates.forEach((d, i) => {
    if (i % step !== 0 && i !== n - 1) return;
    const tl = svgEl('text', {x: x(i), y: H - 8, 'text-anchor': 'middle', class: 'axis-t'}, svg);
    tl.textContent = shortDate(d);
  });
  const cross = svgEl('line', {y1: M.t, y2: M.t + ph, stroke: BASEC(), 'stroke-width': 1, opacity: 0}, svg);
  series.forEach(s => {
    const pts = s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ');
    if (opt.area && s === series[0]) {
      svgEl('polygon', {points: `${M.l},${y(0)} ${pts} ${x(n - 1)},${y(0)}`, fill: s.color, opacity: .1}, svg);
    }
    svgEl('polyline', {points: pts, fill: 'none', stroke: s.color, 'stroke-width': 2,
                       'stroke-linejoin': 'round', 'stroke-linecap': 'round'}, svg);
    const last = n - 1;
    svgEl('circle', {cx: x(last), cy: y(s.values[last]), r: 4.5, fill: s.color, stroke: SURF(), 'stroke-width': 2}, svg);
    const endY = y(s.values[last]);
    const lb = svgEl('text', {x: x(last) + 10, y: endY + 4, class: 'axis-t', 'font-weight': 600, fill: INK2()}, svg);
    lb.textContent = s.name + ' ' + fmtInt(s.values[last]);
    s.pts = s.values.map((v, i) => [x(i), y(v)]);
  });
  const guide = svgEl('rect', {x: M.l, y: M.t, width: pw, height: ph, class: 'hit'}, svg);
  guide.addEventListener('pointermove', e => {
    const box = svg.getBoundingClientRect();
    const px = e.clientX - box.left;
    const i = Math.max(0, Math.min(n - 1, Math.round(((px - M.l) / pw) * (n - 1))));
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('opacity', 1);
    tipShow(e.clientX, e.clientY, tEl => {
      const tt = document.createElement('div'); tt.className = 'tt'; tt.textContent = dates[i];
      tEl.appendChild(tt);
      series.forEach(s => tipRow(tEl, fmtInt(s.values[i]), s.name, s.color));
    });
  });
  guide.addEventListener('pointerleave', () => { cross.setAttribute('opacity', 0); tipHide(); });
  el.textContent = ''; el.appendChild(svg);
}

/* ---------- KPI ---------- */
function renderKpis(kpis) {
  const box = $('#kpis');
  box.textContent = '';
  kpis.forEach(k => {
    const d = document.createElement('div'); d.className = 'tile';
    const l = document.createElement('div'); l.className = 'label'; l.textContent = k.label;
    const v = document.createElement('div'); v.className = 'value';
    v.textContent = k.fmt === 'pct' ? k.value + '%' : fmtInt(k.value);
    d.append(l, v);
    if (k.delta != null && k.delta !== 0) {
      const dd = document.createElement('div'); dd.className = 'delta';
      const sgn = k.delta > 0 ? '+' : '';
      const cls = k.delta > 0 ? 'up' : 'down';
      const s = document.createElement('span'); s.className = cls;
      s.textContent = sgn + (k.fmt === 'pct' ? k.delta + '%' : fmtInt(k.delta)) + ' 较上次采集';
      dd.appendChild(s); d.appendChild(dd);
    }
    if (k.sub) {
      const sd = document.createElement('div'); sd.className = 'delta'; sd.textContent = k.sub; d.appendChild(sd);
    }
    box.appendChild(d);
  });
}

/* ---------- 社区热度表 ---------- */
function renderOpenHeat(rows) {
  $('#openSub').textContent = '社区热度 = 30×推荐位 + 新鲜度(3天内+20/7天内+10) · 当前 ' + (DATA.trend.open_games.length ? DATA.trend.open_games[DATA.trend.open_games.length - 1] : '-') + ' 款 · 社区创作者 ' + (DATA.kpis[3] ? DATA.kpis[3].value : '-') + ' 位';
  const box = $('#openHeatTable');
  box.textContent = '';
  const t = document.createElement('table'); t.className = 'tv';
  const tr0 = document.createElement('tr');
  ['#', '作品', '热度', '推荐', '发布日', '创作者'].forEach(h => {
    const c = document.createElement('th');
    if (['#', '热度'].includes(h)) c.className = 'num';
    c.textContent = h; tr0.appendChild(c);
  });
  t.appendChild(tr0);
  rows.forEach((r, i) => {
    const tr = document.createElement('tr');
    [[i + 1, 'num'], [r.title || r.id, 'strong'], [r.heat, 'num'],
     [r.recommended ? '✓' : '', ''], [r.published_day || '-', ''], [r.creator || '-', '']].forEach(pair => {
      const td = document.createElement('td');
      if (pair[1] === 'num') td.className = 'num';
      if (pair[1] === 'strong') td.style.fontWeight = 600;
      td.textContent = pair[0];
      tr.appendChild(td);
    });
    t.appendChild(tr);
  });
  box.appendChild(t);
}

/* ---------- 表格视图 ---------- */
function miniTable(el, headers, rows, numCols) {
  el.textContent = '';
  const t = document.createElement('table'); t.className = 'tv';
  const th = document.createElement('tr');
  headers.forEach(h => {
    const c = document.createElement('th'); c.textContent = h;
    if (numCols.includes(h)) c.className = 'num';
    th.appendChild(c);
  });
  t.appendChild(th);
  rows.forEach(r => {
    const tr = document.createElement('tr');
    r.forEach((cell, i) => {
      const td = document.createElement('td'); td.textContent = cell;
      if (numCols.includes(headers[i])) td.className = 'num';
      tr.appendChild(td);
    });
    t.appendChild(tr);
  });
  el.appendChild(t);
}
document.querySelectorAll('[data-toggle-view]').forEach(btn => {
  btn.onclick = () => {
    const key = btn.getAttribute('data-toggle-view');
    const c = $('#c-' + key), t = $('#t-' + key);
    const showT = t.hidden;
    t.hidden = !showT; c.hidden = showT;
    btn.textContent = showT ? '图表' : '表格';
    if (showT) renderTableView(key);
  };
});
function renderTableView(key) {
  const D = DATA, A = D.act, S = A.series, T = A.totals;
  const totBy = {}; T.dates.forEach((d, i) => { totBy[d] = i; });
  const tot = (d, f) => { const i = totBy[d]; return i == null ? '-' : T[f][i]; };
  if (key === 'actPlays') miniTable($('#t-actPlays'), ['日期', '新增玩过', '老作品增长', '新收录作品', '玩过合计'],
    A.dates.map((d, i) => [d, S.plays[i], S.plays_existing[i], S.plays_works[i], tot(d, 'plays')]),
    ['新增玩过', '老作品增长', '新收录作品', '玩过合计']);
  if (key === 'actLikes') miniTable($('#t-actLikes'), ['日期', '新增点赞', '点赞合计'],
    A.dates.map((d, i) => [d, S.likes[i], tot(d, 'likes')]), ['新增点赞', '点赞合计']);
  if (key === 'actComments') miniTable($('#t-actComments'), ['日期', '新增评论', '评论合计'],
    A.dates.map((d, i) => [d, S.comments[i], tot(d, 'comments')]), ['新增评论', '评论合计']);
  if (key === 'actActive') miniTable($('#t-actActive'), ['日期', '活跃作品数', '玩过增长', '点赞增长', '评论增长'],
    A.dates.map((d, i) => [d, S.active_works[i], S.active_plays[i], S.active_likes[i], S.active_comments[i]]),
    ['活跃作品数', '玩过增长', '点赞增长', '评论增长']);
  if (key === 'actUpdates') miniTable($('#t-actUpdates'), ['日期', '目录内容更新', '新增社区创作者'],
    A.dates.map((d, i) => [d, S.catalog_updated[i], S.new_creators[i]]), ['目录内容更新', '新增社区创作者']);
  if (key === 'likesTrend') miniTable($('#t-likesTrend'), ['日期', '点赞数合计'],
    T.dates.map((d, i) => [d, T.likes[i]]), ['点赞数合计']);
  if (key === 'commentsTrend') miniTable($('#t-commentsTrend'), ['日期', '评论数合计'],
    T.dates.map((d, i) => [d, T.comments[i]]), ['评论数合计']);
  if (key === 'retroNew') {
    const all = unionDates(D.retro.map(r => r.date), D.openPub.map(r => r.date));
    const cmap = Object.fromEntries(D.retro.map(r => [r.date, r.new]));
    const omap = Object.fromEntries(D.openPub.map(r => [r.date, r.new]));
    miniTable($('#t-retroNew'), ['日期', '目录上架', '社区发布', '合计'],
      all.map(d => [d, cmap[d] || 0, omap[d] || 0, (cmap[d] || 0) + (omap[d] || 0)]),
      ['目录上架', '社区发布', '合计']);
  }
  if (key === 'openPub') miniTable($('#t-openPub'), ['日期', '社区发布', '社区累计'], D.openCum.map((r, i) => [r.date, D.openPub[i].new, r.cum]), ['社区发布', '社区累计']);
  if (key === 'retroCum') miniTable($('#t-retroCum'), ['日期', '目录上架', '社区发布', '累计作品总数'],
    D.retroCum.map(r => [r.date, r.new_catalog, r.new_community, r.cum_total]), ['目录上架', '社区发布', '累计作品总数']);
  if (key === 'trend') miniTable($('#t-trend'), ['日期', '目录游戏', '社区作品', '创作者'], D.trend.dates.map((d, i) => [d, D.trend.games[i], D.trend.open_games[i] ?? '-', D.trend.creators[i]]), ['目录游戏', '社区作品', '创作者']);
  if (key === 'cats') miniTable($('#t-cats'), ['分类', '游戏数'], D.cats.map(r => [r.name, r.n]), ['游戏数']);
  if (key === 'qs') miniTable($('#t-qs'), ['质量分区间', '游戏数'], D.qsHist.map(r => [r.label, r.n]), ['游戏数']);
  if (key === 'hotSearch') miniTable($('#t-hotSearch'), ['热搜词', 'UV 24h', 'UV 7d', 'CTR', '标记'],
    D.hotSearch.map(r => [r.term, r.uv24h ?? '-', r.uv7d ?? '-',
                          (r.ctr != null ? Math.round(r.ctr * 100) + '%' : '-'),
                          {surge: '🔥飙升', new: '🆕新词'}[r.badge] || r.badge || '-']),
    ['UV 24h', 'UV 7d', 'CTR']);
  if (key === 'hotTrend') miniTable($('#t-hotTrend'), ['日期', 'Top10 UV 合计', 'Top1 词 UV', 'Top1 词'],
    D.hotTrend.map(r => [r.date, r.sum_uv24h, r.top1_uv24h, r.top1_term || '-']),
    ['Top10 UV 合计', 'Top1 词 UV']);
  if (key === 'playsTop') renderPlaysTable(D.playsTop);
  if (key === 'playsTrend') {
    miniTable($('#t-playsTrend'), ['日期', '玩过人数合计(下界)'],
      T.dates.map((d, i) => [d, T.plays[i]]), ['玩过人数合计(下界)']);
  }
}

/* ---------- 热度榜 ---------- */
function chip(text, strong) {
  const s = document.createElement('span');
  s.className = 'chip' + (strong ? ' strong' : '');
  s.textContent = text;
  return s;
}
function renderHeat(rows) {
  $('#heatSub').textContent = '数据日期 ' + DATA.meta.dataDate + ' · 精选=100分 推荐=30分 更新/新鲜度加权 · 玩过=平台展示的「N+人玩过」下界值';
  const box = $('#heatTable');
  box.textContent = '';
  const t = document.createElement('table'); t.className = 'tv';
  const heads = ['#', '游戏', '热度', '玩过', '标记', '更新层级', '上架', '创作者'];
  const numCols = ['#', '热度', '玩过'];
  const tr0 = document.createElement('tr');
  heads.forEach(h => {
    const c = document.createElement('th');
    if (numCols.includes(h)) c.className = 'num';
    c.textContent = h; tr0.appendChild(c);
  });
  t.appendChild(tr0);
  rows.forEach((r, i) => {
    const tr = document.createElement('tr');
    const cells = [
      i + 1,
      (r.title || r.id) + '',
      r.heat, r.plays ?? '-', '', r.updateTier || '-', r.added || '-', r.creator || '-'
    ];
    cells.forEach((cell, ci) => {
      const td = document.createElement('td');
      if (numCols.includes(heads[ci])) td.className = 'num';
      if (ci === 0) { td.textContent = cell; }
      else if (ci === 1) { td.textContent = cell; td.style.fontWeight = 600; }
      else if (ci === 2) { td.textContent = cell; td.style.fontWeight = 700; }
      else if (ci === 4) {
        if (r.featured) td.appendChild(chip('精选', true));
        if (r.recommended) td.appendChild(chip('推荐'));
        if (r.updateTier === 'major') td.appendChild(chip('重大更新'));
      } else td.textContent = cell;
      tr.appendChild(td);
    });
    t.appendChild(tr);
  });
  box.appendChild(t);
}

/* ---------- 玩过人数榜 ---------- */
function renderPlaysTop(rows) {
  const chartRows = rows.map(r => ({name: r.title, n: r.plays, title: r.title, creator: r.creator}));
  hBarChart($('#c-playsTop'), chartRows, {color: S1});
}
function renderPlaysTable(rows) {
  miniTable($('#t-playsTop'), ['#', '作品', '玩过(下界)', '点赞', '评论', '来源', '创作者'],
    rows.map((r, i) => [i + 1, r.title, r.plays, r.likes, r.comments, r.source, r.creator]),
    ['玩过(下界)', '点赞', '评论']);
}

/* ---------- 创作者 meter list ---------- */
function renderCreators(rows) {
  const box = $('#creatorList');
  box.textContent = '';
  const max = Math.max(...rows.map(r => r.games));
  rows.forEach(r => {
    const d = document.createElement('div'); d.className = 'mrow';
    const nm = document.createElement('div'); nm.className = 'mname';
    nm.textContent = r.name || r.creator;
    const sm = document.createElement('small'); sm.textContent = ' (' + r.creator + ')';
    nm.appendChild(sm);
    const mt = document.createElement('div'); mt.className = 'meter';
    const bar = document.createElement('i'); bar.style.width = Math.max(100 * r.games / max, 1.5) + '%';
    mt.appendChild(bar);
    const v = document.createElement('div'); v.className = 'mval'; v.textContent = r.games;
    d.append(nm, mt, v);
    box.appendChild(d);
  });
}

/* ---------- 采集记录 ---------- */
function renderCollected(rows) {
  const box = $('#colTable');
  box.textContent = '';
  const t = document.createElement('table'); t.className = 'tv';
  const heads = ['日期', '目录游戏', '社区作品', '社区创作者', '玩过合计(下界)', '点赞', '评论', '当日社区发布'];
  const tr0 = document.createElement('tr');
  heads.forEach(h => {
    const c = document.createElement('th');
    if (h !== '日期') c.className = 'num';
    c.textContent = h; tr0.appendChild(c);
  });
  t.appendChild(tr0);
  rows.forEach(r => {
    const tr = document.createElement('tr');
    [r.date, r.games, r.open, r.creators, r.plays ?? '-', r.likes ?? '-', r.comments ?? '-', r.open_today ?? '-'].forEach((cell, i) => {
      const td = document.createElement('td');
      if (i > 0) td.className = 'num';
      td.textContent = cell;
      tr.appendChild(td);
    });
    t.appendChild(tr);
  });
  box.appendChild(t);
}

/* ---------- 社区活跃度 · 每日新增 ---------- */
const dateTick = (d, i, n) => (n > 14 ? (i % Math.ceil(n / 10) === 0 ? shortDate(d) : '') : shortDate(d));
function actBar(id, dates, vals, name) {
  colChart($('#c-' + id), dates.map((d, i) => ({date: d, n: vals[i]})), {
    color: S1, labelMode: 'maxlast',
    xTick: (r, i, n) => dateTick(r.date, i, n),
    tipTitle: r => r.date, tipName: () => name,
  });
}
function renderActivity() {
  const A = DATA.act, S = A.series;
  if (!A.hasDelta && A.baseline) {
    const b = A.baseline;
    $('#actSub').textContent = '首次统计基线 ' + b.date + '：玩过 ' + fmtInt(b.plays_total) + ' · 点赞 ' + fmtInt(b.likes_total) +
      ' · 评论 ' + fmtInt(b.comments_total) + ' · 每日新增从下一次采集起逐日累计';
  } else {
    $('#actSub').textContent = A.today
      ? ('数据 ' + A.today.date + ' · 较上次采集（' + (A.today.prev_date || '-') + '）的新增')
      : '';
  }
  // 每日新增作品(按上架/发布日回溯, 含全部历史)
  {
    const all = unionDates(DATA.retro.map(r => r.date), DATA.openPub.map(r => r.date));
    const cmap = new Map(DATA.retro.map(r => [r.date, r.new]));
    const omap = new Map(DATA.openPub.map(r => [r.date, r.new]));
    stackedColChart($('#c-retroNew'), all, [
      {name: '目录上架', values: all.map(d => cmap.get(d) || 0), color: S1()},
      {name: '社区发布', values: all.map(d => omap.get(d) || 0), color: S2()},
    ], {xTick: dateTick});
  }
  if (!A.hasDelta) {
    const msg = A.baseline
      ? ('暂无新增数据 —— ' + A.baseline.date + ' 为首次统计基线，下一次采集起逐日累计')
      : '暂无新增数据 —— 等待每日统计开始累计';
    ['actPlays', 'actLikes', 'actComments', 'actActive', 'actUpdates'].forEach(k => {
      $('#c-' + k).innerHTML = '<div class="empty">' + msg + '</div>';
    });
    return;
  }
  stackedColChart($('#c-actPlays'), A.dates, [
    {name: '老作品增长', values: S.plays_existing, color: S1()},
    {name: '新收录作品', values: S.plays_works, color: S2()},
  ], {xTick: dateTick});
  actBar('actLikes', A.dates, S.likes, '新增点赞');
  actBar('actComments', A.dates, S.comments, '新增评论');
  actBar('actActive', A.dates, S.active_works, '活跃作品数');
  actBar('actUpdates', A.dates, S.catalog_updated, '目录内容更新');
}
function renderGainers() {
  const A = DATA.act, rows = A.gainers || [];
  const box = $('#gainersTable'), sub = $('#gainersSub');
  const def = '较上次采集的新增；按新增玩过人数排序';
  if (!rows.length) {
    sub.textContent = def;
    box.innerHTML = '<div class="empty">' + (A.hasDelta ? '今日暂无增长数据' : '首次统计为基线，增长榜从下一次采集开始生成') + '</div>';
    return;
  }
  sub.textContent = '数据 ' + A.today.date + ' · 较 ' + (A.today.prev_date || '-') + ' · ' + def + ' · 「当前」为累计值';
  const signed = v => v > 0 ? '+' + fmtInt(v) : (v < 0 ? fmtInt(v) : '0');
  miniTable(box, ['#', '作品', '来源', '新增玩过', '新增点赞', '新增评论', '当前玩过', '当前点赞', '当前评论', '创作者'],
    rows.map((g, i) => [i + 1, g.title, g.source, signed(g.plays_new), signed(g.likes_new), signed(g.comments_new),
                        fmtInt(g.plays), fmtInt(g.likes), fmtInt(g.comments), g.creator]),
    ['新增玩过', '新增点赞', '新增评论', '当前玩过', '当前点赞', '当前评论']);
}

/* ---------- 渲染 ---------- */
function renderAll() {
  const D = DATA, A = D.act, T = A.totals;
  $('#meta').textContent = '数据截至 ' + D.meta.dataDate + ' · 已采集 ' + D.meta.collectedDays + ' 天 · 生成于 ' + (D.meta.generatedAt || '');
  $('#sha').textContent = D.meta.catalogSha ? 'sha ' + D.meta.catalogSha : '';
  $('#foot').innerHTML = '自动更新：每日由 GitHub Actions 云端定时任务采集并重新生成本页（不依赖本机是否唤醒）<br>' +
    '目录数据来自 games/index.json；社区作品、热搜与互动统计来自 /api/xd/ 后端接口（推荐流 + 创作者作品普查 + feed.stats）。' +
    '精确游玩次数/留存平台未公开；玩过为「N+人玩过」下界取整值，点赞/评论为精确值。';
  renderKpis(D.kpis);
  renderActivity();
  renderGainers();

  // 累计总量
  lineChart($('#c-playsTrend'), T.dates, [{name: '玩过合计', values: T.plays, color: S1()}], {area: true, r: 120});
  lineChart($('#c-likesTrend'), T.dates, [{name: '点赞合计', values: T.likes, color: S1()}], {area: true, r: 120});
  lineChart($('#c-commentsTrend'), T.dates, [{name: '评论合计', values: T.comments, color: S1()}], {area: true, r: 120});
  lineChart($('#c-retroCum'), D.retroCum.map(r => r.date), [
    {name: '目录累计', values: D.retroCum.map(r => r.cum_catalog), color: S1()},
    {name: '社区累计', values: D.retroCum.map(r => r.cum_community), color: S2()},
  ], {r: 112});

  colChart($('#c-openPub'), D.openPub.map(r => ({n: r.new, date: r.date, label: shortDate(r.date)})), {
    color: S2, labelMode: 'maxlast',
    xTick: (r, i, n) => dateTick(r.date, i, n),
    tipTitle: r => r.date, tipName: r => '社区发布',
  });
  renderOpenHeat(D.openHeat);
  renderPlaysTop(D.playsTop);
  lineChart($('#c-trend'), D.trend.dates, [
    {name: '游戏总数', values: D.trend.games, color: S1()},
    {name: '创作者', values: D.trend.creators, color: S2()},
  ], {});
  colChart($('#c-hotSearch'), D.hotSearch.map(r => ({n: r.uv24h || 0, date: r.term, label: r.term})), {
    color: S1, labelMode: 'maxlast',
    xTick: r => (r.label && r.label.length > 7 ? r.label.slice(0, 6) + '…' : r.label),
    tipTitle: r => '热搜词「' + r.date + '」', tipName: r => '搜索 UV 24h',
  });
  lineChart($('#c-hotTrend'), D.hotTrend.map(r => r.date), [
    {name: 'Top10 UV 合计', values: D.hotTrend.map(r => r.sum_uv24h), color: S1()},
    {name: 'Top1 词 UV', values: D.hotTrend.map(r => r.top1_uv24h), color: S2()},
  ], {});
  hBarChart($('#c-cats'), D.cats, {color: S1});
  colChart($('#c-qs'), D.qsHist.map(r => ({...r, date: r.label})), {
    color: S1, labelMode: 'maxlast',
    xTick: r => r.label, tipTitle: r => '质量分 ' + r.label, tipName: r => '游戏数',
  });
  renderHeat(D.heat);
  renderCreators(D.creators);
  renderCollected(D.collected);
}
renderAll();
window.addEventListener('resize', () => { tipHide(); renderAll(); });
</script>
</body>
</html>
"""


def main():
    payload = build_payload()
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.replace("__TAPPLAY_DATA__", data_json)
    os.makedirs(REPORTS, exist_ok=True)
    out = os.path.join(REPORTS, "dashboard.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print("dashboard: {}".format(out))


if __name__ == "__main__":
    main()
