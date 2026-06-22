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
#!/bin/bash
# 每日选股 + 收益跟踪定时任务
# crontab 配置（收盘后执行，仅周一到周五）：
#   0 16 * * 1-5 /Users/lisun/Downloads/stock-selector-skill/scripts/daily_scan.sh

set -uo pipefail   # 去掉 -e，改用显式错误处理，避免 tee 写盘失败误杀整个任务

# ── 路径配置 ──────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PICKER_DIR="$SCRIPT_DIR/stock_picker"
PYTHON="$PROJECT_ROOT/.venv/bin/python3"
LOG_DIR="$SCRIPT_DIR/logs"
LOG_FILE="$LOG_DIR/daily_scan_$(date +%Y%m%d).log"
TUSHARE_TOKEN="your_token_here"   # ← 替换为你的 token

mkdir -p "$LOG_DIR"

# ── 日志函数（写文件失败不影响主流程）────────────────────────
log() {
  local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
  echo "$msg"
  echo "$msg" >> "$LOG_FILE" || true
}

# ── 执行并记录日志，返回退出码 ───────────────────────────────
run_step() {
  local label="$1"; shift
  log "$label 开始"
  if "$@" >> "$LOG_FILE" 2>&1; then
    log "$label 完成 ✅"
    return 0
  else
    log "$label 失败 ❌（退出码: $?）"
    return 1
  fi
}

log "========================================"
log "开始每日扫描任务"
log "========================================"

cd "$PICKER_DIR"

# ── 前置检查：Python 环境 ─────────────────────────────────────
if [ ! -f "$PYTHON" ]; then
  log "❌ Python 不存在: $PYTHON"
  exit 1
fi

# ── Step 0: 检查今日是否为交易日 ─────────────────────────────
log "Step 0/3  检查交易日"
TODAY=$(date +%Y%m%d)
IS_TRADE_DAY=$("$PYTHON" - <<EOF 2>/dev/null
import tushare as ts
ts.set_token('$TUSHARE_TOKEN')
pro = ts.pro_api()
df = pro.trade_cal(exchange='SSE', start_date='$TODAY', end_date='$TODAY')
print(int(df.iloc[0]['is_open']) if not df.empty else 0)
EOF
)

if [ "${IS_TRADE_DAY:-0}" != "1" ]; then
  log "今日（$TODAY）非交易日，跳过全部任务"
  exit 0
fi
log "今日为交易日，继续执行"

# ── Step 1: 扫描选股 ──────────────────────────────────────────
if ! run_step "Step 1/3  save_signals.py（扫描全市场）" \
    "$PYTHON" save_signals.py \
      --pool a_stock_top100 \
      --strategy all \
      --max-stocks 4000 \
      --period 6mo; then
  log "Step 1 失败，终止任务"
  exit 1
fi

# ── Step 2: 更新所有批次的收益跟踪 ───────────────────────────
# 注意：不加 --force，避免反复重置 completed 状态导致 verdict 被污染
if ! run_step "Step 2/3  verify_returns.py（更新收益跟踪）" \
    "$PYTHON" verify_returns.py \
      --all; then
  log "Step 2 失败，仍尝试生成报告"
  # 不 exit，尽量输出报告
fi

# ── Step 3: 生成看板报告 ──────────────────────────────────────
# --report-all 包含追踪中的信号；--all 和 --force 在 report 模式下无效，不传
run_step "Step 3/4  verify_returns.py --report-all（生成报告）" \
    "$PYTHON" verify_returns.py \
      --report-all || true   # 报告生成失败不影响整体退出码

# ── Step 4: AI 批量诊断 ───────────────────────────────────────
# --all 覆盖所有在跟踪批次；--only-new 只诊断新股票，已诊断的在跟踪期内冻结
# （收益/最新价由 Step 2 每天更新，AI 分析结论只在首次扫描时生成一次）
run_step "Step 4/4  ai_batch_analyze.py（AI 批量诊断）" \
    "$PYTHON" ai_batch_analyze.py \
      --all \
      --only-new \
      --modules fund fin flow news ind \
      --workers 3 || true   # AI 分析失败不影响整体退出码

log "========================================"
log "每日任务全部完成"
log "========================================"

# ── 清理 30 天以前的日志 ──────────────────────────────────────
find "$LOG_DIR" -name "daily_scan_*.log" -mtime +30 -delete 2>/dev/null || true
