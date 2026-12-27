#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TapPlay (play.taptap.com) 每日数据采集器

数据来源: https://play.taptap.com/games/index.json (公开静态目录) + /api/xd/ (社区作品/热搜/互动统计)
产出:
  data/snapshots/YYYY-MM-DD.json.gz  当日归一化快照(精简字段+gzip, 重复运行会覆盖)
  data/activity_history.jsonl        社区活跃度每日指标(含每日新增: 玩过/点赞/评论/作品…)
  data/platform_history.jsonl        平台级每日指标
  data/authors_seen.json             社区作者缓存(下次普查不漏掉掉出推荐流的作者)
  data/creators_history.jsonl        每位创作者每日一行
  data/games_history.jsonl           每款目录游戏每日一行(本地明细, 不入库)
  data/open_games_history.jsonl      每款社区作品每日一行(本地明细, 不入库)
  data/collector.log                 运行日志

说明: 平台不公开精确下载量/游玩次数; plays 为平台展示的「N+人玩过」下界取整值,
      likes/comments 为精确值, 三者经 /api/xd/ op=feed.stats 匿名采集。
"""
import json
import os
import sys
import time
import urllib.request
from datetime import date, timedelta

import store  # 统一时区 / 快照读写 / JSONL 工具 (必须在 date.today() 之前导入)
import activity  # 社区活跃度日指标
import openworks  # 社区开放作品采集 (同目录)

BASE = "https://play.taptap.com"
ROOT = store.ROOT
DATA = store.DATA
SNAP_DIR = store.SNAP_DIR

# 每款目录游戏保留跟踪的字段(精简版: 只留分析/展示需要的, 控制每日快照体积)
GAME_FIELDS = [
    "id", "code", "title", "category", "creator", "ai", "featured", "recommended",
    "added", "qs", "qt", "updateTier", "contentVersion", "plays", "likes", "comments",
]

# 每款社区作品保留跟踪的字段
OPEN_FIELDS = [
    "id", "code", "title", "category", "creator", "creator_name", "ai", "recommended",
    "published_at", "published_day", "plays", "likes", "comments",
]

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 TapPlayTracker/1.0")


def log(msg):
    line = "[{}] {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)


def fetch_json(url, retries=3):
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last_err = e
            log("fetch {} failed (attempt {}/{}): {}".format(url, attempt, retries, e))
            time.sleep(5 * attempt)
    raise RuntimeError("failed to fetch {}: {}".format(url, last_err))


def fetch_raw(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def today_str():
    return date.today().isoformat()



def write_authors_seen(open_rows):
    """维护社区作者缓存(历史 ∪ 今日), 供 openworks 下次普查时继续覆盖"""
    seen = {}
    if os.path.exists(store.AUTHORS_PATH):
        try:
            with open(store.AUTHORS_PATH, "r", encoding="utf-8") as f:
                seen = json.load(f) or {}
        except ValueError:
            seen = {}
    for r in open_rows:
        c = r.get("creator")
        if c:
            seen[c] = r.get("creator_name") or seen.get(c) or c
    tmp = store.AUTHORS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    os.replace(tmp, store.AUTHORS_PATH)


def collect():
    day = today_str()
    os.makedirs(DATA, exist_ok=True)

    log("fetching catalog index...")
    cat = fetch_json(BASE + "/games/index.json")
    games = cat.get("games") or []
    creators = cat.get("creators") or {}
    categories = cat.get("categories") or []

    # version.json 可能不存在, 失败不影响主流程
    version_json = None
    try:
        version_json = json.loads(fetch_raw(BASE + "/version.json").decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        log("version.json unavailable: {}".format(e))

    # ---- 归一化游戏字段 ----
    g_rows = []
    for g in games:
        row = {"date": day}
        for k in GAME_FIELDS:
            row[k] = g.get(k)
        g_rows.append(row)

    # ---- 创作者聚合 ----
    per_creator = {}
    for g in games:
        cid = g.get("creator")
        if not cid:
            continue
        pc = per_creator.setdefault(cid, {"total": 0, "featured": 0, "recommended": 0, "qs_sum": 0, "qs_n": 0, "ai": 0})
        pc["total"] += 1
        pc["featured"] += 1 if g.get("featured") else 0
        pc["recommended"] += 1 if g.get("recommended") else 0
        pc["ai"] += 1 if g.get("ai") else 0
        if isinstance(g.get("qs"), (int, float)):
            pc["qs_sum"] += g["qs"]
            pc["qs_n"] += 1

    c_rows = []
    all_ids = set(creators.keys()) | set(per_creator.keys())
    for cid in sorted(all_ids):
        meta = creators.get(cid) or {}
        pc = per_creator.get(cid, {})
        qs_sum, qs_n = pc.get("qs_sum", 0), pc.get("qs_n", 0)
        c_rows.append({
            "date": day,
            "creator": cid,
            "name": meta.get("name") or cid,
            "games": pc.get("total", 0),
            "featured": pc.get("featured", 0),
            "recommended": pc.get("recommended", 0),
            "ai_games": pc.get("ai", 0),
            "avg_qs": round(qs_sum / qs_n, 1) if qs_n else None,
        })

    # ---- 社区开放作品 (后端 API, 独立于静态目录) ----
    open_rows, open_info, open_ok = [], {}, False
    try:
        raw_open, open_info = openworks.collect_open(day, catalog_creators=set(creators.keys()))
        catalog_ids = {g["id"] for g in games}
        # open.creatorWorks 也会返回目录游戏(非 u- 开头), 剔除避免与目录重复计数
        open_rows = [r for r in raw_open if r.get("id") not in catalog_ids]
        open_info["raw_total"] = len(raw_open)
        open_info["excluded_catalog_dupes"] = len(raw_open) - len(open_rows)
        open_ok = True
        log("open works: {} community (raw={} excluded_catalog_dupes={}) (feed_pages={} creators_polled={} authors={})".format(
            len(open_rows), len(raw_open), open_info["excluded_catalog_dupes"],
            open_info.get("feed_pages"), open_info.get("creators_polled"), open_info.get("authors_seen")))
    except Exception as e:  # noqa: BLE001
        log("open works collection failed (catalog still saved): {}".format(e))

    # ---- 热搜词 (真实搜索行为: uv24h/uv7d/ctr) ----
    hot_rows = []
    try:
        hot_rows = openworks.hot_search(10)
        for r in hot_rows:
            r["date"] = day
        log("hot search terms: {}".format(len(hot_rows)))
        time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        log("hot search collection failed: {}".format(e))

    # ---- 玩过人数/点赞/评论 (op=feed.stats, 匿名可用; plays 为平台展示的 "N+人玩过" 下界取整值) ----
    plays_ok = False
    plays_sum_catalog = plays_sum_community = 0
    plays_nz = plays_ge100 = plays_ge1000 = likes_sum = comments_sum = 0
    try:
        all_game_ids = [g["id"] for g in games] + [r["id"] for r in open_rows]
        stats = openworks.feed_stats(all_game_ids)
        plays_ok = bool(stats)
        for row in g_rows + open_rows:
            st = stats.get(row["id"]) or {}
            row["plays"] = st.get("plays")
            row["likes"] = st.get("likes")
            row["comments"] = st.get("comments")
        plays_sum_catalog = sum((r.get("plays") or 0) for r in g_rows)
        plays_sum_community = sum((r.get("plays") or 0) for r in open_rows)
        all_rows = g_rows + open_rows
        plays_nz = sum(1 for r in all_rows if (r.get("plays") or 0) > 0)
        plays_ge100 = sum(1 for r in all_rows if (r.get("plays") or 0) >= 100)
        plays_ge1000 = sum(1 for r in all_rows if (r.get("plays") or 0) >= 1000)
        likes_sum = sum((r.get("likes") or 0) for r in all_rows)
        comments_sum = sum((r.get("comments") or 0) for r in all_rows)
        log("feed stats: {} games, plays_sum={} (catalog {} + community {}), nonzero={}, ge100={}, ge1000={}, likes={}".format(
            len(stats), plays_sum_catalog + plays_sum_community, plays_sum_catalog, plays_sum_community,
            plays_nz, plays_ge100, plays_ge1000, likes_sum))
        time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        log("feed stats collection failed: {}".format(e))

    # ---- 平台级指标 ----
    qs_vals = [g["qs"] for g in games if isinstance(g.get("qs"), (int, float))]
    ai_n = sum(1 for g in games if g.get("ai"))
    featured_n = sum(1 for g in games if g.get("featured"))
    recommended_n = sum(1 for g in games if g.get("recommended"))
    added_today = sum(1 for g in games if g.get("added") == day)
    tier = {}
    for g in games:
        t = g.get("updateTier") or "none"
        tier[t] = tier.get(t, 0) + 1
    plat = {
        "date": day,
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "catalog_version": cat.get("version"),
        "shell_version": cat.get("shellVersion"),
        "catalog_sha": (cat.get("sha") or "")[:16],
        "games_total": len(games),
        "creators_total": len(all_ids),
        "categories_total": len(categories),
        "added_today": added_today,
        "added_last7": sum(1 for g in games if (g.get("added") or "") >= (date.fromordinal(date.today().toordinal() - 6)).isoformat()),
        "featured_count": featured_n,
        "recommended_count": recommended_n,
        "ai_games": ai_n,
        "ai_ratio": round(ai_n / len(games), 3) if games else None,
        "avg_qs": round(sum(qs_vals) / len(qs_vals), 1) if qs_vals else None,
        "qt_A": sum(1 for g in games if g.get("qt") == "A"),
        "qt_B": sum(1 for g in games if g.get("qt") == "B"),
        "qt_C": sum(1 for g in games if g.get("qt") == "C"),
        "update_tier": tier,
        "open_games_total": len(open_rows),
        "open_creators_total": len({r["creator"] for r in open_rows if r.get("creator")}),
        "open_recommended": sum(1 for r in open_rows if r.get("recommended")),
        "open_published_today": sum(1 for r in open_rows if r.get("published_day") == day),
        "open_collected": open_ok,
        "all_games_total": len(games) + len(open_rows),
        "plays_collected": plays_ok,
        "plays_sum": (plays_sum_catalog + plays_sum_community) if plays_ok else None,
        "plays_sum_catalog": plays_sum_catalog if plays_ok else None,
        "plays_sum_community": plays_sum_community if plays_ok else None,
        "plays_nonzero": plays_nz if plays_ok else None,
        "plays_ge100": plays_ge100 if plays_ok else None,
        "plays_ge1000": plays_ge1000 if plays_ok else None,
        "likes_sum": likes_sum if plays_ok else None,
        "comments_sum": comments_sum if plays_ok else None,
        "hot_top1_term": hot_rows[0]["term"] if hot_rows else None,
        "hot_top1_uv24h": hot_rows[0].get("uv24h") if hot_rows else None,
        "hot_terms_count": len(hot_rows),
        "version_json": version_json if isinstance(version_json, dict) else None,
    }

    # ---- 快照(精简字段) ----
    open_slim = [{k: r.get(k) for k in OPEN_FIELDS} for r in open_rows]
    snap = {
        "date": day,
        "fetched_at": plat["fetched_at"],
        "catalog_version": cat.get("version"),
        "catalog_sha": plat["catalog_sha"],
        "platform": plat,
        "games": g_rows,
        "creators": c_rows,
        "open_games": open_slim,
        "open_info": open_info,
        "hot_search": hot_rows,
    }
    # 先取上一次快照(早于今天的最近一天), 用于计算今日新增
    prev_days = [d for d in store.list_snapshot_days() if d < day]
    prev_snap = store.load_snapshot(prev_days[-1]) if prev_days else None
    snap_path = store.write_snapshot(day, snap)

    # ---- 历史 JSONL ----
    store.rewrite_history(os.path.join(DATA, "games_history.jsonl"), day, g_rows)
    store.rewrite_history(os.path.join(DATA, "creators_history.jsonl"), day, c_rows)
    store.rewrite_history(os.path.join(DATA, "platform_history.jsonl"), day, [plat])
    if open_ok:
        store.rewrite_history(os.path.join(DATA, "open_games_history.jsonl"), day, open_rows)
    if hot_rows:
        store.rewrite_history(os.path.join(DATA, "search_hot_history.jsonl"), day, hot_rows)
    write_authors_seen(open_rows)

    # ---- 社区活跃度日指标(每日新增) ----
    act = activity.compute(day, snap, prev_snap)
    activity.write_row(day, act)
    if act.get("baseline"):
        log("activity: baseline day (totals plays={} likes={} comments={}); daily deltas start from next collection".format(
            act.get("plays_total"), act.get("likes_total"), act.get("comments_total")))
    elif act.get("plays_new") is not None:
        log("activity vs {}: new plays=+{} (existing +{} / new works +{}) likes=+{} comments=+{} active_works={} new_works_published={}".format(
            act.get("prev_date"), act.get("plays_new"), act.get("plays_new_existing"), act.get("plays_new_works"),
            act.get("likes_new"), act.get("comments_new"), act.get("active_works"), act.get("published_new")))
    else:
        log("activity: stats not collected today, totals/deltas skipped")

    log("saved snapshot: {}".format(snap_path))
    log("catalog games={} creators={} featured={} recommended={} ai_ratio={} | open games={} (ok={}) | ALL={} | plays_sum={} | hot top1='{}' uv24h={}".format(
        plat["games_total"], plat["creators_total"], featured_n, recommended_n, plat["ai_ratio"],
        plat["open_games_total"], open_ok, plat["all_games_total"], plat.get("plays_sum"),
        plat["hot_top1_term"], plat["hot_top1_uv24h"]))
    log("done")


if __name__ == "__main__":
    try:
        collect()
    except Exception as e:  # noqa: BLE001
        log("FATAL: {}".format(e))
        sys.exit(1)
