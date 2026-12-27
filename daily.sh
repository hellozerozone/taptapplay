#!/bin/zsh
# TapPlay 每日采集+分析入口(本地手动运行用; 云端每日任务见 .github/workflows/daily.yml)
# 用法: ./daily.sh            立即执行(采集+分析+仪表盘)
#       ./daily.sh --catchup  本地补跑: 仅当今天 09:00 后且今日快照缺失时执行
set -u
cd "$(dirname "$0")"
PY="${PY:-$(command -v python3 || echo /usr/bin/python3)}"
export TZ="${TAPPLAY_TZ:-Asia/Shanghai}"
mkdir -p data reports

mode="${1:-normal}"

if [ "$mode" = "--catchup" ]; then
  today=$(date +%F)
  if [ -f "data/snapshots/$today.json.gz" ]; then
    exit 0   # 今天已采集
  fi
  hour=$(date +%H); hour=$((10#$hour))
  if [ "$hour" -lt 9 ]; then
    exit 0
  fi
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] catchup: 今日快照缺失, 开始补采" >> data/daily.log
fi

# 防止并发(定时任务与手动运行同时触发)
LOCK=data/.daily.lock
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +30 2>/dev/null)" ]; then
    rmdir "$LOCK" 2>/dev/null; mkdir "$LOCK" 2>/dev/null || exit 0
  else
    exit 0
  fi
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

# 采集失败时重试 (collector 内部也有 3 次快速重试)
ok=0
for attempt in 1 2 3; do
  if "$PY" collector.py >> data/collector.log 2>&1; then ok=1; break; fi
  if [ "$attempt" -lt 3 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] collector failed (attempt $attempt/3), retrying in 60s" >> data/daily.log
    sleep 60
  fi
done

if [ "$ok" = "1" ]; then
  "$PY" analyze.py   >> data/analyze.log   2>&1
  "$PY" dashboard.py >> data/dashboard.log 2>&1
  mkdir -p docs && cp reports/dashboard.html docs/index.html
else
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] collector FAILED after 3 attempts, skip analyze/dashboard" >> data/daily.log
fi
echo "[$(date '+%Y-%m-%d %H:%M:%S')] daily run finished, mode=$mode collector_ok=$ok" >> data/daily.log
