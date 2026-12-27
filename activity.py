#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TapPlay 社区活跃度日指标 (每日新增口径)

输入: 相邻两天的归一化快照 (collector 产出), 产出 data/activity_history.jsonl 每日一行。

指标口径:
  plays    平台展示的「N+人玩过」下界取整值 (档位 1/2/5×10^n), 作品跨档才会跳变
  likes    点赞数 (精确值)
  comments 评论数 (精确值)

每日新增 (new):
  xxx_new = Σ max(0, 今日值 - 上次值); 上次快照里没有的作品按 0 计, 其全部累计值计入「新收录作品贡献」
  xxx_new_existing  老作品(两天都在)的增长之和
  xxx_new_works     今日新收录作品(上次快照里没有)的累计值之和
  xxx_lost          上次有、今日消失/下降的部分
  xxx_net = 今日合计 - 上次合计 = new - lost
"""
import store


def _work_index(snap):
    idx = {}
    for g in snap.get("games") or []:
        gid = g.get("id")
        if not gid:
            continue
        idx[gid] = {
            "source": "目录",
            "title": g.get("title") or gid,
            "creator": g.get("creator") or "-",
            "plays": g.get("plays") or 0,
            "likes": g.get("likes") or 0,
            "comments": g.get("comments") or 0,
            "contentVersion": g.get("contentVersion"),
        }
    for g in snap.get("open_games") or []:
        gid = g.get("id")
        if not gid or gid in idx:
            continue
        idx[gid] = {
            "source": "社区",
            "title": g.get("title") or gid,
            "creator": g.get("creator_name") or g.get("creator") or "-",
            "plays": g.get("plays") or 0,
            "likes": g.get("likes") or 0,
            "comments": g.get("comments") or 0,
            "contentVersion": None,
        }
    return idx


def _snap_stats_ok(snap):
    if not snap:
        return False
    return bool((snap.get("platform") or {}).get("plays_collected"))


def compute(day, cur, prev):
    """计算 day 当天的活跃度指标行。prev 为前一次快照(可为 None)。"""
    cur_idx = _work_index(cur)
    prev_idx = _work_index(prev) if prev else {}
    cur_ok = _snap_stats_ok(cur)
    prev_ok = _snap_stats_ok(prev)

    cur_creators = {g.get("creator") for g in (cur.get("open_games") or []) if g.get("creator")}
    prev_creators = {g.get("creator") for g in (prev.get("open_games") or []) if g.get("creator")} if prev else set()

    catalog_published = sum(1 for g in (cur.get("games") or []) if g.get("added") == day)
    community_published = sum(1 for g in (cur.get("open_games") or []) if g.get("published_day") == day)

    row = {
        "date": day,
        "fetched_at": cur.get("fetched_at"),
        "prev_date": (prev or {}).get("date"),
        "baseline": False,          # True = 有今日统计但没有可比的上次统计(仅记录总量)
        "stats_collected": cur_ok,
        "works_total": len(cur_idx),
        "games_total": len(cur.get("games") or []),
        "open_games_total": len(cur.get("open_games") or []),
        "plays_total": None,
        "likes_total": None,
        "comments_total": None,
        "plays_nonzero": None,
        "likes_nonzero": None,
        "comments_nonzero": None,
        "published_catalog": catalog_published,
        "published_community": community_published,
        "published_new": catalog_published + community_published,
        # 与上次快照对比(需要上次快照)
        "new_works_catalog": None,
        "new_works_community": None,
        "new_works_total": None,
        "new_creators": (len(cur_creators - prev_creators) if prev else None),
        "catalog_updated": None,
        # 每日新增
        "active_works": None,
        "active_works_plays": None,
        "active_works_likes": None,
        "active_works_comments": None,
        "removed_works": None,
        "plays_new": None, "plays_new_existing": None, "plays_new_works": None, "plays_lost": None, "plays_net": None,
        "likes_new": None, "likes_new_existing": None, "likes_new_works": None, "likes_lost": None, "likes_net": None,
        "comments_new": None, "comments_new_existing": None, "comments_new_works": None, "comments_lost": None, "comments_net": None,
        "top_gainers": [],
    }

    if cur_ok:
        plays_total = sum(w["plays"] for w in cur_idx.values())
        likes_total = sum(w["likes"] for w in cur_idx.values())
        comments_total = sum(w["comments"] for w in cur_idx.values())
        row.update({
            "plays_total": plays_total,
            "likes_total": likes_total,
            "comments_total": comments_total,
            "plays_nonzero": sum(1 for w in cur_idx.values() if w["plays"] > 0),
            "likes_nonzero": sum(1 for w in cur_idx.values() if w["likes"] > 0),
            "comments_nonzero": sum(1 for w in cur_idx.values() if w["comments"] > 0),
        })

    if prev:
        cur_ids, prev_ids = set(cur_idx), set(prev_idx)
        row["new_works_catalog"] = sum(1 for i in cur_ids - prev_ids if cur_idx[i]["source"] == "目录")
        row["new_works_community"] = sum(1 for i in cur_ids - prev_ids if cur_idx[i]["source"] == "社区")
        row["new_works_total"] = row["new_works_catalog"] + row["new_works_community"]
        row["removed_works"] = sum(1 for i in prev_ids - cur_ids if prev_idx[i]["source"] == "社区")
        row["catalog_updated"] = sum(
            1 for i in cur_ids & prev_ids
            if cur_idx[i]["source"] == "目录" and prev_idx[i]["contentVersion"]
            and cur_idx[i]["contentVersion"] != prev_idx[i]["contentVersion"]
        )

    if cur_ok and prev_ok:
        acc = {k: 0 for k in (
            "plays_new", "plays_new_existing", "plays_new_works", "plays_lost",
            "likes_new", "likes_new_existing", "likes_new_works", "likes_lost",
            "comments_new", "comments_new_existing", "comments_new_works", "comments_lost",
        )}
        active_plays = active_likes = active_comments = active_any = 0
        gainers = []
        for gid, w in cur_idx.items():
            p = prev_idx.get(gid)
            pv = p["plays"] if p else 0
            lv = p["likes"] if p else 0
            cv = p["comments"] if p else 0
            dp = max(0, w["plays"] - pv)
            dl = max(0, w["likes"] - lv)
            dc = max(0, w["comments"] - cv)
            if not (dp or dl or dc):
                continue
            active_any += 1
            active_plays += 1 if dp else 0
            active_likes += 1 if dl else 0
            active_comments += 1 if dc else 0
            suffix = "existing" if p else "works"
            acc["plays_new"] += dp
            acc["plays_new_" + suffix] += dp
            acc["likes_new"] += dl
            acc["likes_new_" + suffix] += dl
            acc["comments_new"] += dc
            acc["comments_new_" + suffix] += dc
            gainers.append({
                "id": gid, "title": w["title"], "source": w["source"], "creator": w["creator"],
                "plays_new": dp, "likes_new": dl, "comments_new": dc,
                "plays": w["plays"], "likes": w["likes"], "comments": w["comments"],
            })
        for gid, p in prev_idx.items():
            if gid in cur_idx:
                continue
            acc["plays_lost"] += p["plays"]
            acc["likes_lost"] += p["likes"]
            acc["comments_lost"] += p["comments"]

        prev_plays = sum(w["plays"] for w in prev_idx.values())
        prev_likes = sum(w["likes"] for w in prev_idx.values())
        prev_comments = sum(w["comments"] for w in prev_idx.values())
        row.update(acc)
        row.update({
            "active_works": active_any,
            "active_works_plays": active_plays,
            "active_works_likes": active_likes,
            "active_works_comments": active_comments,
            "plays_net": row["plays_total"] - prev_plays,
            "likes_net": row["likes_total"] - prev_likes,
            "comments_net": row["comments_total"] - prev_comments,
            "top_gainers": sorted(gainers, key=lambda g: (-g["plays_new"], -g["likes_new"], -g["comments_new"], g["title"]))[:12],
        })
    elif cur_ok:
        row["baseline"] = True

    return row


def write_row(day, row):
    store.rewrite_history(store.ACTIVITY_PATH, day, [row])
    return row
