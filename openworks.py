#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TapPlay 社区开放作品采集 (open works, u- 开头 ID)

来源: POST https://play.taptap.com/api/xd/  (JSON-RPC 风格, 匿名可用)
  - op=open.recommended  {limit, locale, after?} → {items[], next?}   社区推荐流(分页)
  - op=open.creatorWorks {creator, limit, locale, after?} → {items[], next?}  每位创作者的公开作品
这些作品不在 games/index.json 里, 是独立的后端数据。礼貌限速: 每请求间隔 ≥0.3s。
"""
import json
import os
import time
import urllib.request
from datetime import date

import store  # 统一时区

API = "https://play.taptap.com/api/xd/"
ROOT = store.ROOT
DATA = store.DATA
UA = "Mozilla/5.0 TapPlayTracker/1.0"
MAX_PAGES = 120          # 推荐流页数上限(保险丝)
MAX_CREATORS = 2000      # 创作者数上限(保险丝)


def _post(body, retries=2):
    req = urllib.request.Request(API, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": UA})
    last = None
    for a in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (a + 1))
    return {"error": "request_failed: {}".format(last)}


def page_feed(limit=50):
    """翻全量社区推荐流, 返回 {work_id: item}"""
    works, after, pages = {}, None, 0
    while pages < MAX_PAGES:
        body = {"op": "open.recommended", "limit": limit, "locale": "zh-CN"}
        if after:
            body["after"] = after
        r = _post(body)
        items = r.get("items") or []
        for it in items:
            if it.get("id"):
                works[it["id"]] = it
        after = r.get("next")
        pages += 1
        if not items or not after:
            break
        time.sleep(0.3)
    return works, pages


def creator_works(creator, limit=50):
    """某位创作者的全部公开作品(含未上推荐位的)"""
    works, after = {}, None
    while True:
        body = {"op": "open.creatorWorks", "creator": creator, "limit": limit, "locale": "zh-CN"}
        if after:
            body["after"] = after
        r = _post(body)
        items = r.get("items") or []
        for it in items:
            if it.get("id"):
                works[it["id"]] = it
        after = r.get("next")
        if not items or not after:
            break
        time.sleep(0.25)
    return works


def hot_search(limit=10):
    """热搜词 (op=search.hot): 真实搜索行为的 uv24h/uv7d/ctr/badge"""
    r = _post({"op": "search.hot", "lang": "zh-CN", "limit": limit})
    items = r.get("items")
    if not isinstance(items, list):
        return []
    out = []
    for i, it in enumerate(items, 1):
        if not it.get("term"):
            continue
        out.append({
            "rank": i,
            "term": it.get("term"),
            "uv24h": it.get("uv24h"),
            "uv7d": it.get("uv7d"),
            "ctr": it.get("ctr"),
            "badge": it.get("badge"),
        })
    return out


def _cached_authors():
    """恢复历史作者名单(防止作者掉出推荐流后漏采)。
    优先读 data/authors_seen.json(小文件, 随仓库提交); 旧数据回退 open_games_history.jsonl。"""
    if os.path.exists(store.AUTHORS_PATH):
        try:
            with open(store.AUTHORS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                return set(data.keys())
        except ValueError:
            pass
    path = os.path.join(DATA, "open_games_history.jsonl")
    if not os.path.exists(path):
        return set()
    latest_date, authors = None, set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            d = row.get("date")
            if latest_date is None or (d or "") >= latest_date:
                if latest_date is not None and d != latest_date:
                    authors = set()
                latest_date = d
                c = row.get("creator")
                if c:
                    authors.add(c)
    return authors


def feed_stats(game_ids):
    """op=feed.stats: 每个游戏的 plays(人玩过, 平台展示值 1/2/5×10^n 下界取整)/likes/comments
    匿名可用; 每批最多 1000 个 id。返回 {game_id: {plays, likes, comments}}"""
    out = {}
    ids = [i for i in game_ids if i]
    for i in range(0, len(ids), 1000):
        batch = ids[i:i + 1000]
        r = _post({"op": "feed.stats", "games": batch, "creators": []})
        st = r.get("stats")
        if isinstance(st, dict):
            out.update(st)
        if i + 1000 < len(ids):
            time.sleep(0.3)
    return out


def collect_open(day=None, catalog_creators=None):
    """完整普查: 推荐流全量 + 推荐流作者 + 目录创作者 + 历史作者 的作品列表"""
    day = day or date.today().isoformat()
    works, feed_pages = page_feed()

    # 作者集合: 推荐流里的 ou- 账号 + 目录创作者 + 历史作者缓存
    authors = set()
    for it in works.values():
        a = it.get("author") or {}
        if a.get("creator"):
            authors.add(a["creator"])
    catalog_creators = set(catalog_creators or ())
    if not catalog_creators:
        try:
            snap = store.load_snapshot(day) or {}
            catalog_creators = {c["creator"] for c in snap.get("creators") or []}
        except Exception:  # noqa: BLE001
            catalog_creators = set()
    all_creators = sorted(authors | catalog_creators | _cached_authors())[:MAX_CREATORS]

    new_in_creator = 0
    for i, c in enumerate(all_creators):
        got = creator_works(c)
        for wid, it in got.items():
            if wid not in works:
                new_in_creator += 1
            works[wid] = it
        if (i + 1) % 10 == 0:
            time.sleep(0.5)

    rows = []
    for it in works.values():
        a = it.get("author") or {}
        pub = it.get("publishedAt") or ""
        rows.append({
            "date": day,
            "id": it.get("id"),
            "code": it.get("code"),
            "title": it.get("title"),
            "desc": it.get("desc"),
            "category": it.get("category"),
            "tags": it.get("tags"),
            "creator": a.get("creator"),
            "creator_name": a.get("name"),
            "ai": bool(it.get("ai")),
            "recommended": bool(it.get("recommended")),
            "published_at": pub,
            "published_day": pub[:10] if pub else None,
            "snapshot": it.get("snapshot"),
            "url": it.get("url"),
            "platforms": it.get("platforms"),
        })
    return rows, {
        "feed_pages": feed_pages,
        "authors_seen": len(authors),
        "catalog_creators": len(catalog_creators),
        "creators_polled": len(all_creators),
        "works_total": len(rows),
    }


if __name__ == "__main__":
    rows, info = collect_open()
    print(json.dumps(info, ensure_ascii=False))
    print("sample:", json.dumps(rows[0], ensure_ascii=False)[:300] if rows else "-")
