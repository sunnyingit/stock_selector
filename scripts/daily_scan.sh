#!/bin/bash
# 每日选股 + 收益跟踪定时任务
# 在 crontab 中配置为每天 04:00 执行：
#   0 4 * * * /Users/lisun/Downloads/stock-selector-skill/scripts/daily_scan.sh

set -euo pipefail

# ── 路径配置 ──────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PICKER_DIR="$SCRIPT_DIR/stock_picker"
PYTHON="$PROJECT_ROOT/.venv/bin/python3"
LOG_DIR="$SCRIPT_DIR/logs"
LOG_FILE="$LOG_DIR/daily_scan_$(date +%Y%m%d).log"

mkdir -p "$LOG_DIR"

# ── 日志函数 ──────────────────────────────────────────────────
log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

log "========================================"
log "开始每日扫描任务"
log "========================================"

cd "$PICKER_DIR"

# ── Step 1: 扫描选股 ──────────────────────────────────────────
log "Step 1/3  运行 save_signals.py（扫描全市场）"
if "$PYTHON" save_signals.py \
    --pool a_stock_top100 \
    --strategy all \
    --max-stocks 4000 \
    --period 6mo \
    >> "$LOG_FILE" 2>&1; then
  log "Step 1/3  完成"
else
  log "Step 1/3  失败，退出"
  exit 1
fi

# ── Step 2: 计算所有扫描批次的收益 ───────────────────────────
log "Step 2/3  运行 verify_signals.py（更新收益跟踪）"
if "$PYTHON" verify_signals.py \
    --all \
    --force \
    >> "$LOG_FILE" 2>&1; then
  log "Step 2/3  完成"
else
  log "Step 2/3  失败，退出"
  exit 1
fi

# ── Step 3: 生成看板报告 ──────────────────────────────────────
log "Step 3/3  运行 verify_signals.py --report（生成报告）"
if "$PYTHON" verify_signals.py \
    --report \
    --all \
    --force \
    >> "$LOG_FILE" 2>&1; then
  log "Step 3/3  完成"
else
  log "Step 3/3  失败"
  exit 1
fi

log "========================================"
log "每日任务全部完成"
log "========================================"

# 只保留最近 30 天的日志
find "$LOG_DIR" -name "daily_scan_*.log" -mtime +30 -delete 2>/dev/null || true
