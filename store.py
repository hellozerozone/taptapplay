#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TapPlay 数据存储公共工具

- 统一时区: 固定按北京时间 (Asia/Shanghai) 计算「今天」, 本地与 GitHub Actions (UTC) 结果一致
- 快照读写: data/snapshots/YYYY-MM-DD.json.gz (精简字段 + gzip, 便于每日提交到 git)
- JSONL 读写与「按日期重写当日行」
"""
import glob
import gzip
import json
import os
import time

# ---- 统一时区(必须在任何 date.today()/strftime 之前生效) ----
os.environ["TZ"] = os.environ.get("TAPPLAY_TZ") or "Asia/Shanghai"
if hasattr(time, "tzset"):
    time.tzset()

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
SNAP_DIR = os.path.join(DATA, "snapshots")
ACTIVITY_PATH = os.path.join(DATA, "activity_history.jsonl")
AUTHORS_PATH = os.path.join(DATA, "authors_seen.json")


def snapshot_path(day):
    return os.path.join(SNAP_DIR, day + ".json.gz")


def list_snapshot_days():
    """所有已采集日期(升序)。兼容旧版未压缩 .json"""
    days = set()
    for p in glob.glob(os.path.join(SNAP_DIR, "*.json.gz")):
        days.add(os.path.basename(p)[:-8])
    for p in glob.glob(os.path.join(SNAP_DIR, "*.json")):
        days.add(os.path.basename(p)[:-5])
    return sorted(days)


def load_snapshot(day):
    """读取某日快照; 不存在返回 None。优先 .json.gz, 兼容旧 .json"""
    if not day:
        return None
    p = snapshot_path(day)
    if os.path.exists(p):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    legacy = os.path.join(SNAP_DIR, day + ".json")
    if os.path.exists(legacy):
        with open(legacy, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def write_snapshot(day, snap):
    """写入当日快照(覆盖式, gzip 输出确定性字节, 同日重跑不产生 git 噪声)"""
    os.makedirs(SNAP_DIR, exist_ok=True)
    path = snapshot_path(day)
    tmp = path + ".tmp"
    raw = json.dumps(snap, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with open(tmp, "wb") as fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, compresslevel=9, mtime=0) as gz:
            gz.write(raw)
    os.replace(tmp, path)
    legacy = os.path.join(SNAP_DIR, day + ".json")
    if os.path.exists(legacy):
        os.remove(legacy)
    return path


def load_jsonl(path):
    rows = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
    return rows


def rewrite_history(path, day, rows):
    """重写 JSONL 中当日行: 移除旧的同日行后追加, 保证重复运行不产生重复数据"""
    others = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if obj.get("date") != day:
                    others.append(line)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for line in others:
            f.write(line + "\n")
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, path)


def load_activity():
    """社区活跃度日指标(按日期升序)"""
    rows = load_jsonl(ACTIVITY_PATH)
    rows.sort(key=lambda r: r.get("date") or "")
    return rows
