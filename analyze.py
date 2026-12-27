#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TapPlay 每日数据分析与报告生成

输入: data/platform_history.jsonl, data/activity_history.jsonl, data/creators_history.jsonl, data/snapshots/*.json.gz
产出:
  reports/report-YYYY-MM-DD.md   当日分析报告(中文)
  reports/trend_platform.csv     平台指标趋势(适合表格/图表)
  stdout                         摘要

热度指数(透明公式, 无官方下载量公开数据, 以下为可观测代理):
  heat = 100*精选(featured) + 30*推荐(recommended) + 2*质量分(qs)
       + 15/8/0 按更新层级(major/minor/patch) + 新鲜度(3天内上架+20, 7天内+10)
"""
import csv
import glob
import json
import os
from datetime import date, timedelta

import store  # 统一时区 / 快照(gz)读写

ROOT = store.ROOT
DATA = store.DATA
REPORTS = os.path.join(ROOT, "reports")

MAJOR_BONUS, MINOR_BONUS = 15, 8
FRESH_3D, FRESH_7D = 20, 10


def load_jsonl(path):
    return store.load_jsonl(path)


def heat_score(g, today):
    h = 0.0
    if g.get("featured"):
        h += 100
    if g.get("recommended"):
        h += 30
    if isinstance(g.get("qs"), (int, float)):
        h += 2 * g["qs"]
    ut = g.get("updateTier")
    if ut == "major":
        h += MAJOR_BONUS
    elif ut == "minor":
        h += MINOR_BONUS
    added = g.get("added")
    if added:
        try:
            days = (date.fromisoformat(today) - date.fromisoformat(added)).days
            if days <= 3:
                h += FRESH_3D
            elif days <= 7:
                h += FRESH_7D
        except ValueError:
            pass
    return int(h)


def open_heat_score(g, today):
    """社区作品热度: 推荐位 30 + 新鲜度 (3天内+20, 7天内+10)"""
    h = 30 if g.get("recommended") else 0
    pub = g.get("published_day")
    if pub:
        try:
            days = (date.fromisoformat(today) - date.fromisoformat(pub)).days
            if days <= 3:
                h += FRESH_3D
            elif days <= 7:
                h += FRESH_7D
        except ValueError:
            pass
    return h


def fmt_delta(cur, prev):
    d = cur - prev
    if d > 0:
        return "{} (+{})".format(cur, d)
    if d < 0:
        return "{} ({})".format(cur, d)
    return "{} (=)".format(cur)


def pct(part, total):
    return "{:.1f}%".format(100.0 * part / total) if total else "-"


def load_snap(day):
    return store.load_snapshot(day)


def fmt_int(v):
    return "-" if v is None else "{:,}".format(v)


def fmt_signed(v):
    if v is None:
        return "-"
    return "{:+,}".format(v) if v else "0"


def main():
    plat_rows = sorted(load_jsonl(os.path.join(DATA, "platform_history.jsonl")), key=lambda r: r["date"])
    creator_rows = load_jsonl(os.path.join(DATA, "creators_history.jsonl"))
    if not plat_rows:
        print("无平台历史数据, 请先运行 collector.py")
        return

    today = plat_rows[-1]["date"]
    plat = plat_rows[-1]
    snaps = store.list_snapshot_days()

    prev_snap = load_snap(snaps[-2]) if len(snaps) >= 2 else None
    cur_snap = load_snap(snaps[-1])
    prev_plat = next((r for r in plat_rows if r["date"] == snaps[-2]), None) if prev_snap else None
    week_ago_plat = next((r for r in plat_rows if r["date"] <= (date.fromisoformat(today) - timedelta(days=7)).isoformat()), None)

    games = {g["id"]: g for g in (cur_snap.get("games") or [])}
    prev_games = {g["id"]: g for g in (prev_snap.get("games") or [])} if prev_snap else {}
    open_games = {g["id"]: g for g in (cur_snap.get("open_games") or []) if g.get("id")}
    prev_open = {g["id"]: g for g in (prev_snap.get("open_games") or []) if g.get("id")} if prev_snap else {}
    hot = cur_snap.get("hot_search") or []

    L = []  # report lines
    L.append("# TapPlay 热度日报 · {}".format(today))
    L.append("")
    L.append("> 数据源: play.taptap.com 公开目录 (catalog sha: `{}`)".format(plat.get("catalog_sha", "-")))
    L.append("> ⚠️ 平台不提供精确游玩次数/留存; 玩过人数为平台展示的「N+人玩过」下界取整值, 点赞/评论为精确值")
    L.append("> 热度为可观测代理指标 (公式见文件头)")
    L.append("")

    # ================= 1. 平台总览 =================
    L.append("## 1. 平台总览")
    L.append("")
    L.append("| 指标 | 当前 | 对比上次采集 | 对比7天前 |")
    L.append("|---|---|---|---|")
    ref7 = week_ago_plat or prev_plat

    def row(label, key, fmt=str):
        cur = plat.get(key)
        c_prev = fmt(prev_plat.get(key)) if prev_plat else "-"
        c_7 = fmt(ref7.get(key)) if ref7 else "-"
        L.append("| {} | {} | {} | {} |".format(label, fmt(cur), c_prev, c_7))

    row("总作品数(目录+社区)", "all_games_total")
    row("目录游戏数", "games_total")
    row("社区作品数", "open_games_total")
    row("社区创作者数", "open_creators_total")
    row("创作者总数(目录)", "creators_total")
    row("首页精选数", "featured_count")
    row("推荐位数", "recommended_count")
    row("玩过人数合计(下界)", "plays_sum", lambda v: "-" if v is None else "{:,}".format(v))
    row("玩过≥100作品数", "plays_ge100", lambda v: "-" if v is None else str(v))
    row("玩过≥1000作品数", "plays_ge1000", lambda v: "-" if v is None else str(v))
    row("点赞数合计", "likes_sum", lambda v: "-" if v is None else "{:,}".format(v))
    row("评论数合计", "comments_sum", lambda v: "-" if v is None else "{:,}".format(v))
    row("AI 生成游戏占比", "ai_ratio", lambda v: pct(round((v or 0) * 100), 100))
    row("平均质量分 qs", "avg_qs", lambda v: "-" if v is None else str(v))
    L.append("| 今日新增 | {} | - | - |".format(plat.get("added_today", 0)))
    L.append("| 近7天新增 | {} | - | - |".format(plat.get("added_last7", 0)))
    tier = plat.get("update_tier") or {}
    L.append("| 更新层级分布 | patch={} / minor={} / major={} | - | - |".format(tier.get("patch", 0), tier.get("minor", 0), tier.get("major", 0)))
    L.append("")

    # ================= 1.5 社区活跃度 · 每日新增 =================
    act_rows = store.load_activity()
    act = next((r for r in act_rows if r.get("date") == today), None)
    act_prev = next((r for r in reversed(act_rows) if r.get("date") != today and r.get("date") and r.get("date") < today), None)
    if act:
        L.append("## 1.5 社区活跃度 · 每日新增")
        L.append("")
        L.append("> 口径: 新增 = 今日较上次采集的正向增量之和; 新收录作品(上次快照里没有)按 0 起算, 单列为「新收录贡献」。")
        L.append("> 玩过为「N+人玩过」下界取整值(1/2/5×10ⁿ 档位, 跨档才跳变), 点赞/评论为精确值。")
        L.append("")
        if act.get("plays_new") is not None:
            L.append("对比基准: {} ({} 天前)".format(act.get("prev_date"), (date.fromisoformat(today) - date.fromisoformat(act["prev_date"])).days))
            L.append("")
            L.append("| 指标 | 今日总量 | 上次总量 | 每日新增 | 其中: 老作品增长 | 其中: 新收录作品 | 净增 |")
            L.append("|---|---|---|---|---|---|---|")

            def arow(label, total_k, new_k, ex_k, work_k, net_k):
                L.append("| {} | {} | {} | **{}** | {} | {} | {} |".format(
                    label, fmt_int(act.get(total_k)), fmt_int((act_prev or {}).get(total_k)),
                    fmt_signed(act.get(new_k)), fmt_signed(act.get(ex_k)), fmt_signed(act.get(work_k)), fmt_signed(act.get(net_k))))

            arow("玩过人数合计(下界)", "plays_total", "plays_new", "plays_new_existing", "plays_new_works", "plays_net")
            arow("点赞数合计", "likes_total", "likes_new", "likes_new_existing", "likes_new_works", "likes_net")
            arow("评论数合计", "comments_total", "comments_new", "comments_new_existing", "comments_new_works", "comments_net")
            L.append("")
            L.append("- **活跃作品数**（任一指标有新增）: **{}** 款（玩过有增长 {} · 点赞有增长 {} · 评论有增长 {}）".format(
                act.get("active_works"), act.get("active_works_plays"), act.get("active_works_likes"), act.get("active_works_comments")))
            L.append("- **新发布作品**: {} 款（目录上架 {} + 社区发布 {}）· 较上次快照新收录 {} 款（目录 {} + 社区 {}）".format(
                act.get("published_new"), act.get("published_catalog"), act.get("published_community"),
                act.get("new_works_total"), act.get("new_works_catalog"), act.get("new_works_community")))
            L.append("- **新增社区创作者**: {} 位 · 目录内容更新 {} 款 · 下架/消失 {} 款".format(
                act.get("new_creators"), act.get("catalog_updated"), act.get("removed_works")))
            L.append("- 有玩过作品 {} 款 · 有点赞作品 {} 款 · 有评论作品 {} 款".format(
                act.get("plays_nonzero"), act.get("likes_nonzero"), act.get("comments_nonzero")))
            gainers = act.get("top_gainers") or []
            if gainers:
                L.append("")
                L.append("**今日增长榜 Top 10** (按新增玩过人数排序):")
                L.append("")
                L.append("| # | 作品 | 来源 | 新增玩过 | 新增点赞 | 新增评论 | 当前玩过 | 当前点赞 | 当前评论 | 创作者 |")
                L.append("|---|---|---|---|---|---|---|---|---|---|")
                for i, g in enumerate(gainers[:10], 1):
                    L.append("| {} | {} | {} | +{} | +{} | +{} | {} | {} | {} | {} |".format(
                        i, g.get("title"), g.get("source"), g.get("plays_new"), g.get("likes_new"), g.get("comments_new"),
                        g.get("plays"), g.get("likes"), g.get("comments"), g.get("creator")))
        else:
            L.append("⏳ 今日为首次统计基线（无上次可比数据）: 玩过 {} · 点赞 {} · 评论 {}。每日新增将从下一次采集开始逐日累计。".format(
                fmt_int(act.get("plays_total")), fmt_int(act.get("likes_total")), fmt_int(act.get("comments_total"))))
        L.append("")

    # ================= 2. 今日变化 =================
    L.append("## 2. 与上次采集对比 ({})".format(prev_snap["date"] if prev_snap else "无历史"))
    L.append("")
    new_ids = sorted(set(games) - set(prev_games))
    removed_ids = sorted(set(prev_games) - set(games))
    L.append("**新增游戏 {} 款**:".format(len(new_ids)))
    for gid in new_ids[:20]:
        g = games[gid]
        L.append("- {} (`{}`, {} 分类, 创作者 {}, qs={})".format(g.get("title"), gid, g.get("category"), g.get("creator"), g.get("qs")))
    if len(new_ids) > 20:
        L.append("- ...等 {} 款".format(len(new_ids)))
    if not new_ids:
        L.append("- (无)")
    if removed_ids:
        L.append("")
        L.append("**下架游戏 {} 款**: {}".format(len(removed_ids), ", ".join("`{}`".format(x) for x in removed_ids[:15])))
    updated = []
    for gid in set(games) & set(prev_games):
        if games[gid].get("contentVersion") != prev_games[gid].get("contentVersion"):
            updated.append((gid, games[gid], prev_games[gid]))
    L.append("")
    L.append("**内容更新 {} 款** (contentVersion 变化):".format(len(updated)))
    for gid, g, og in sorted(updated, key=lambda x: (-(heat_score(x[1], today)), x[0]))[:15]:
        ut = g.get("updateTier") or "?"
        L.append("- {} (`{}`) 更新层级 {}{}".format(g.get("title"), gid, ut, ", qs {}→{}".format(og.get("qs"), g.get("qs")) if og.get("qs") != g.get("qs") else ""))
    if len(updated) > 15:
        L.append("- ...等 {} 款".format(len(updated)))
    if not updated:
        L.append("- (无)")
    # 推荐位变动
    feat_on = [games[i]["title"] for i in sorted(set(games) & set(prev_games))
               if games[i].get("featured") and not prev_games[i].get("featured")]
    feat_off = [prev_games[i]["title"] for i in sorted(set(games) & set(prev_games))
                if prev_games[i].get("featured") and not games[i].get("featured")]
    rec_on = [games[i]["title"] for i in sorted(set(games) & set(prev_games))
              if games[i].get("recommended") and not prev_games[i].get("recommended")]
    L.append("")
    L.append("**推荐位变动**: 精新上 {} · 精选下架 {} · 新进推荐位 {} 款".format(
        ", ".join(feat_on) or "无", ", ".join(feat_off) or "无", len(rec_on)))
    if rec_on:
        L.append("  新进推荐位: {}".format(", ".join(rec_on[:15])))
    # 社区作品增减
    new_open = sorted(set(open_games) - set(prev_open))
    removed_open = sorted(set(prev_open) - set(open_games))
    L.append("")
    L.append("**社区开放作品**: 新发布 {} 款 · 下架 {} 款 · 当前 {} 款".format(len(new_open), len(removed_open), len(open_games)))
    for wid in sorted(new_open, key=lambda x: (open_games[x].get("published_at") or ""), reverse=True)[:15]:
        g = open_games[wid]
        L.append("- {} (`{}`) 创作者 {}{} · {}".format(
            g.get("title"), wid, g.get("creator_name") or g.get("creator"),
            " ⭐推荐" if g.get("recommended") else "", g.get("published_day") or ""))
    if len(new_open) > 15:
        L.append("- ...等 {} 款".format(len(new_open)))
    if not new_open:
        L.append("- (无新发布)")
    rec_open = [open_games[i]["title"] for i in sorted(set(open_games) & set(prev_open))
                if open_games[i].get("recommended") and not prev_open[i].get("recommended")]
    if rec_open:
        L.append("")
        L.append("**社区新进推荐位 {} 款**: {}".format(len(rec_open), ", ".join(rec_open[:15])))
    L.append("")

    # ================= 3. 热度榜 =================
    L.append("## 3. 游戏热度榜 Top 20")
    L.append("")
    L.append("| # | 游戏 | 热度 | 玩过 | 精选 | 推荐 | qs | 更新层级 | 上架 | 创作者 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    ranked = sorted(games.values(), key=lambda g: -heat_score(g, today))
    for i, g in enumerate(ranked[:20], 1):
        L.append("| {} | {} | **{}** | {} | {} | {} | {} | {} | {} | {} |".format(
            i, g.get("title"), heat_score(g, today), g.get("plays") if g.get("plays") is not None else "-",
            "✓" if g.get("featured") else "", "✓" if g.get("recommended") else "",
            g.get("qs"), g.get("updateTier"), g.get("added"), g.get("creator")))
    L.append("")

    # ================= 3.2 玩过人数榜 =================
    all_play_games = list(games.values()) + list(open_games.values())
    if any(isinstance(g.get("plays"), (int, float)) for g in all_play_games):
        L.append("### 玩过人数榜 Top 20（平台展示的「N+人玩过」，下界取整值）")
        L.append("")
        L.append("| # | 作品 | 玩过(下界) | 点赞 | 评论 | 来源 | 创作者 |")
        L.append("|---|---|---|---|---|---|---|")
        pranked = sorted(all_play_games, key=lambda g: (-(g.get("plays") or 0), -(g.get("likes") or 0)))[:20]
        for i, g in enumerate(pranked, 1):
            src = "目录" if g.get("id") in games else "社区"
            L.append("| {} | {} | **{}** | {} | {} | {} | {} |".format(
                i, g.get("title"), g.get("plays") or 0, g.get("likes") or 0, g.get("comments") or 0,
                src, g.get("creator_name") or g.get("creator") or "-"))
        L.append("")

    # ================= 3.5 社区作品热度 =================
    if open_games:
        L.append("### 社区开放作品热度 Top 10")
        L.append("")
        L.append("| # | 作品 | 热度 | 推荐 | 发布 | 创作者 |")
        L.append("|---|---|---|---|---|---|")
        oranked = sorted(open_games.values(), key=lambda g: -open_heat_score(g, today))
        for i, g in enumerate(oranked[:10], 1):
            L.append("| {} | {} | **{}** | {} | {} | {} |".format(
                i, g.get("title"), open_heat_score(g, today),
                "✓" if g.get("recommended") else "", g.get("published_day") or "-",
                g.get("creator_name") or g.get("creator") or "-"))
        L.append("")

    # ================= 3.6 热搜榜 =================
    if hot:
        L.append("### 热搜榜 Top 10")
        L.append("")
        L.append("> 口径: 搜索行为的**独立访客数(UV)**, 非游玩人数。ctr=搜索→点击游玩的转化率, surge=飙升词。")
        L.append("")
        L.append("| # | 热搜词 | UV 24h | UV 7d | CTR | 标记 |")
        L.append("|---|---|---|---|---|---|")
        for r in hot:
            L.append("| {} | **{}** | {} | {} | {:.0%} | {} |".format(
                r.get("rank"), r.get("term"), r.get("uv24h"), r.get("uv7d"),
                r.get("ctr") or 0, {"surge": "🔥飙升", "new": "🆕新词"}.get(r.get("badge"), r.get("badge") or "")))
        L.append("")

    # ================= 4. 创作者 =================
    creators_today = [r for r in creator_rows if r["date"] == today]
    creators_prev = {r["creator"]: r for r in creator_rows if prev_snap and r["date"] == prev_snap["date"]}
    L.append("## 4. 创作者榜")
    L.append("")
    L.append("| # | 创作者 | 作品数 | 较上次 | 平均qs | 精选 | 推荐 |")
    L.append("|---|---|---|---|---|---|---|")
    cs = sorted(creators_today, key=lambda r: (-r.get("games", 0), -(r.get("avg_qs") or 0)))
    for i, r in enumerate(cs[:15], 1):
        p = creators_prev.get(r["creator"])
        delta = r["games"] - p["games"] if p else r["games"]
        L.append("| {} | {} ({}) | {} | {:+d} | {} | {} | {} |".format(
            i, r.get("name"), r["creator"], r["games"], delta,
            r.get("avg_qs"), r.get("featured", 0), r.get("recommended", 0)))
    new_creators = sorted(set(r["creator"] for r in creators_today) - set(creators_prev)) if creators_prev else []
    L.append("")
    L.append("**新创作者**: {}".format(", ".join("`{}` ({})".format(c, next((r.get("name") for r in creators_today if r["creator"] == c), c)) for c in new_creators) or "无"))
    # 社区创作者榜
    if open_games:
        oc = {}
        for g in open_games.values():
            cid = g.get("creator")
            if not cid:
                continue
            row = oc.setdefault(cid, {"name": g.get("creator_name") or cid, "n": 0, "rec": 0})
            row["n"] += 1
            row["rec"] += 1 if g.get("recommended") else 0
        L.append("")
        L.append("**社区创作者** {} 位, 按社区作品数:".format(len(oc)))
        L.append("")
        L.append("| # | 创作者 | 社区作品 | 上推荐位 |")
        L.append("|---|---|---|---|")
        for i, (cid, r) in enumerate(sorted(oc.items(), key=lambda x: (-x[1]["n"], x[0]))[:15], 1):
            L.append("| {} | {} (`{}`) | {} | {} |".format(i, r["name"], cid, r["n"], r["rec"]))
    L.append("")

    # ================= 5. 增长趋势 =================
    L.append("## 5. 增长趋势")
    L.append("")
    # 5.1 按上架日回溯的累计曲线 (平台上线至今)
    added_by_day = {}
    for g in games.values():
        a = g.get("added")
        if a:
            added_by_day[a] = added_by_day.get(a, 0) + 1
    if added_by_day:
        L.append("**按上架日期累计游戏数** (回溯建站至今):")
        L.append("")
        L.append("| 日期 | 当日新增 | 累计 |")
        L.append("|---|---|---|")
        cum = 0
        for d in sorted(added_by_day):
            cum += added_by_day[d]
            bar = "▇" * max(1, min(40, added_by_day[d]))
            L.append("| {} | {} {} | {} |".format(d, bar, added_by_day[d], cum))
        L.append("")

    # 5.2 社区作品按发布日回溯
    pub_by_day = {}
    for g in open_games.values():
        d = g.get("published_day")
        if d:
            pub_by_day[d] = pub_by_day.get(d, 0) + 1
    if pub_by_day:
        L.append("**社区开放作品按发布日累计** (后端推荐流+创作者列表普查):")
        L.append("")
        L.append("| 日期 | 当日发布 | 累计 |")
        L.append("|---|---|---|")
        cum2 = 0
        for d in sorted(pub_by_day):
            cum2 += pub_by_day[d]
            L.append("| {} | {} | {} |".format(d, pub_by_day[d], cum2))
        L.append("")

    # 5.3 采集快照之间的日度指标
    if len(plat_rows) >= 2:
        L.append("**采集期平台指标** (最近 14 条):")
        L.append("")
        L.append("| 日期 | 目录游戏 | 社区作品 | 创作者 | 精选 | 推荐 | 平均qs | 当日新增(目录) |")
        L.append("|---|---|---|---|---|---|---|---|")
        prev_g = None
        for r in plat_rows[-14:]:
            d = r["games_total"] - prev_g if prev_g is not None else 0
            L.append("| {} | {} | {} | {} | {} | {} | {} | {:+d} |".format(
                r["date"], r["games_total"], r.get("open_games_total", "-"), r["creators_total"],
                r["featured_count"], r["recommended_count"], r.get("avg_qs"), d))
            prev_g = r["games_total"]
        L.append("")

    # ================= 6. 分类分布 =================
    cat_n = {}
    for g in games.values():
        c = g.get("category") or "?"
        cat_n[c] = cat_n.get(c, 0) + 1
    cat_prev = {}
    if prev_games:
        for g in prev_games.values():
            c = g.get("category") or "?"
            cat_prev[c] = cat_prev.get(c, 0) + 1
    L.append("## 6. 分类分布")
    L.append("")
    L.append("| 分类 | 数量 | 占比 | 较上次 |")
    L.append("|---|---|---|---|")
    for c, n in sorted(cat_n.items(), key=lambda x: -x[1]):
        d = n - cat_prev.get(c, 0) if prev_games else 0
        L.append("| {} | {} | {} | {:+d} |".format(c, n, pct(n, len(games)), d))
    L.append("")

    # ================= 写报告 =================
    os.makedirs(REPORTS, exist_ok=True)
    report_path = os.path.join(REPORTS, "report-{}.md".format(today))
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    # trend csv
    trend_path = os.path.join(REPORTS, "trend_platform.csv")
    act_by_day = {r.get("date"): r for r in act_rows}
    with open(trend_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["date", "games_total", "open_games_total", "all_games_total", "open_creators_total",
                    "creators_total", "featured_count", "recommended_count",
                    "ai_games", "ai_ratio", "avg_qs", "qt_A", "qt_B", "qt_C",
                    "added_today", "added_last7", "open_published_today",
                    "hot_top1_term", "hot_top1_uv24h",
                    "plays_sum", "plays_sum_catalog", "plays_sum_community",
                    "plays_nonzero", "plays_ge100", "plays_ge1000", "likes_sum", "comments_sum",
                    "plays_new", "likes_new", "comments_new", "likes_net", "comments_net",
                    "active_works", "published_new", "new_works_total", "new_creators"])
        for r in plat_rows:
            a = act_by_day.get(r["date"]) or {}
            w.writerow([r["date"], r["games_total"], r.get("open_games_total"), r.get("all_games_total"),
                        r.get("open_creators_total"), r["creators_total"], r["featured_count"],
                        r["recommended_count"], r.get("ai_games"), r.get("ai_ratio"), r.get("avg_qs"),
                        r.get("qt_A"), r.get("qt_B"), r.get("qt_C"),
                        r.get("added_today"), r.get("added_last7"), r.get("open_published_today"),
                        r.get("hot_top1_term"), r.get("hot_top1_uv24h"),
                        r.get("plays_sum"), r.get("plays_sum_catalog"), r.get("plays_sum_community"),
                        r.get("plays_nonzero"), r.get("plays_ge100"), r.get("plays_ge1000"), r.get("likes_sum"),
                        r.get("comments_sum"),
                        a.get("plays_new"), a.get("likes_new"), a.get("comments_new"),
                        a.get("likes_net"), a.get("comments_net"),
                        a.get("active_works"), a.get("published_new"), a.get("new_works_total"), a.get("new_creators")])

    print("report: {}".format(report_path))
    print("trend : {}".format(trend_path))
    print("games={} creators={} featured={} heat_top1={}({})".format(
        plat["games_total"], plat["creators_total"], plat["featured_count"],
        ranked[0].get("title") if ranked else "-", ranked[0].get("id") if ranked else "-"))


if __name__ == "__main__":
    main()
