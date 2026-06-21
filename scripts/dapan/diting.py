"""
A股数据中台 - 完整版 v2.0
功能：采集、存储、归档原始数据，供AI分析使用
特点：增量追加 + 自动去重 + 定期归档

v2.0 新增维度：
  - 情绪指标：涨停/跌停/炸板 + 连板梯队（limit_list_d）
  - 市场宽度：全市场涨跌家数 + A/D Ratio（daily 全量）
  - 赚钱效应：涨幅3%/5%家数 vs 跌幅3%/5%家数（daily 全量）
  - 题材热度：连板龙头 + 所属行业聚类（limit_list_d × stock_basic）
"""

import tushare as ts
import pandas as pd
import json
import shutil
import collections
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Dict, List, Tuple
import warnings
warnings.filterwarnings('ignore')

# ─────────────────────────────────────────────────────────────
#  配 置 区
# ─────────────────────────────────────────────────────────────

TUSHARE_TOKEN = "474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee"

# 目录配置
DATA_DIR    = Path("./capital_raw_data")
ARCHIVE_DIR = DATA_DIR / "archive"
BACKUP_DIR  = DATA_DIR / "backup"

# 数据保留策略
KEEP_DAYS    = 365
COLLECT_DAYS = 30

# ── 数据文件定义 ──────────────────────────────────────────────
RAW_FILES = {
    # 原有
    "northbound":    DATA_DIR / "northbound_raw.csv",
    "margin":        DATA_DIR / "margin_raw.csv",
    "index_sh":      DATA_DIR / "index_sh_raw.csv",
    "index_sz":      DATA_DIR / "index_sz_raw.csv",
    "valuation":     DATA_DIR / "valuation_raw.csv",
    "insider":       DATA_DIR / "insider_raw.csv",
    # v2.0 新增
    "limit_up":      DATA_DIR / "limit_up_raw.csv",      # 涨停明细
    "limit_down":    DATA_DIR / "limit_down_raw.csv",    # 跌停明细
    "limit_break":   DATA_DIR / "limit_break_raw.csv",   # 炸板明细
    "market_daily":  DATA_DIR / "market_daily_raw.csv",  # 全市场日线涨跌幅
    "stock_basic":   DATA_DIR / "stock_basic_cache.csv", # 股票基础信息(行业)
}

FUND_FILE_PATTERN  = "fund_portfolio_{period}.csv"
FUND_LATEST_FILE   = DATA_DIR / "fund_portfolio_latest.csv"
CONTEXT_FILE_PATTERN = "context_{trade_date}.json"

# 量能阈值（亿元，沪深合计）
VOL_THRESHOLDS = {
    "very_low":  3000,
    "low":       5000,
    "normal_lo": 7000,
    "normal_hi": 10000,
    "high":      15000,
    "very_high": 20000,
}

# 情绪阈值（涨停家数判断市场情绪）
SENTIMENT_THRESHOLDS = {
    "极冷":  30,   # <30家：冰点
    "冷淡":  60,   # 30-60家：冷淡
    "中性":  100,  # 60-100家：中性
    "活跃":  150,  # 100-150家：活跃
    "热烈":  200,  # 150-200家：热烈
    "过热":  300,  # >200家：过热预警
}

# ─────────────────────────────────────────────────────────────
#  初 始 化
# ─────────────────────────────────────────────────────────────

def init():
    DATA_DIR.mkdir(exist_ok=True)
    ARCHIVE_DIR.mkdir(exist_ok=True)
    BACKUP_DIR.mkdir(exist_ok=True)
    ts.set_token(TUSHARE_TOKEN)
    return ts.pro_api()


def get_today():
    today = datetime.today()
    if today.weekday() >= 5:
        today = today - timedelta(days=today.weekday() - 4)
    return today


# ─────────────────────────────────────────────────────────────
#  工 具 函 数
# ─────────────────────────────────────────────────────────────

def _append_data(df: pd.DataFrame, path: Path, key_col: str = "trade_date"):
    """增量追加数据（自动去重）"""
    if path.exists():
        existing = pd.read_csv(path, dtype=str)
        if key_col in existing.columns and key_col in df.columns:
            new_keys = df[key_col].astype(str).tolist()
            existing = existing[~existing[key_col].isin(new_keys)]
        combined = pd.concat([existing, df.astype(str)], ignore_index=True)
    else:
        combined = df.astype(str)
    combined.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"  ✅ 已保存 {len(df)} 条 -> {path.name}")


def _overwrite_data(df: pd.DataFrame, path: Path):
    df.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"  ✅ 已覆盖保存 {len(df)} 条 -> {path.name}")


def _read_data(path: Path) -> pd.DataFrame:
    if path.exists():
        return pd.read_csv(path, dtype=str)
    return pd.DataFrame()


def _append_data_multi_key(df: pd.DataFrame, path: Path, key_cols: List[str]):
    """多列联合去重追加（用于每日涨停明细，key=trade_date+ts_code）"""
    if path.exists():
        existing = pd.read_csv(path, dtype=str)
        df_str = df.astype(str)
        # 生成联合key
        existing["__key__"] = existing[key_cols].agg("_".join, axis=1)
        df_str["__key__"]   = df_str[key_cols].agg("_".join, axis=1)
        new_keys = set(df_str["__key__"].tolist())
        existing = existing[~existing["__key__"].isin(new_keys)].drop(columns=["__key__"])
        df_str = df_str.drop(columns=["__key__"])
        combined = pd.concat([existing, df_str], ignore_index=True)
    else:
        combined = df.astype(str)
    combined.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"  ✅ 已保存 {len(df)} 条 -> {path.name}")


# ─────────────────────────────────────────────────────────────
#  数 据 采 集 层  ── 原 有 函 数
# ─────────────────────────────────────────────────────────────

def collect_northbound(pro, start_date: str, end_date: str) -> pd.DataFrame:
    """北向资金"""
    print(f"[采集] 北向资金 {start_date} ~ {end_date}")
    try:
        df = pro.moneyflow_hsgt(
            start_date=start_date, end_date=end_date,
            fields="trade_date,hgt,sgt,ggt_ss,ggt_sz,north_money,south_money"
        )
        if df is not None and not df.empty:
            df = df.sort_values("trade_date").reset_index(drop=True)
            _append_data(df, RAW_FILES["northbound"])
            return df
        print("  ⚠️ 无数据")
        return pd.DataFrame()
    except Exception as e:
        print(f"  ❌ 采集失败: {e}")
        return pd.DataFrame()


def collect_margin(pro, start_date: str, end_date: str) -> pd.DataFrame:
    """两融余额"""
    print(f"[采集] 两融余额 {start_date} ~ {end_date}")
    try:
        df_sh = pro.margin(start_date=start_date, end_date=end_date, exchange_id="SSE",
                           fields="trade_date,rzye,rqye,rzrqye,rzmre,rzche,rqmcl,rqchl")
        df_sz = pro.margin(start_date=start_date, end_date=end_date, exchange_id="SZSE",
                           fields="trade_date,rzye,rqye,rzrqye,rzmre,rzche,rqmcl,rqchl")
        if df_sh is not None and df_sz is not None and not df_sh.empty and not df_sz.empty:
            df = pd.merge(df_sh, df_sz, on="trade_date", suffixes=("_sh", "_sz"))
            df = df.sort_values("trade_date").reset_index(drop=True)
            _append_data(df, RAW_FILES["margin"])
            return df
        print("  ⚠️ 无数据")
        return pd.DataFrame()
    except Exception as e:
        print(f"  ❌ 采集失败: {e}")
        return pd.DataFrame()


def collect_index(pro, start_date: str, end_date: str) -> Dict:
    """上证 + 深证日线"""
    results = {}
    for ts_code, key in [("000001.SH", "index_sh"), ("399001.SZ", "index_sz")]:
        name = "上证指数" if key == "index_sh" else "深证成指"
        print(f"[采集] {name} {start_date} ~ {end_date}")
        try:
            df = pro.index_daily(
                ts_code=ts_code, start_date=start_date, end_date=end_date,
                fields="trade_date,open,high,low,close,vol,amount"
            )
            if df is not None and not df.empty:
                df = df.sort_values("trade_date").reset_index(drop=True)
                _append_data(df, RAW_FILES[key])
                results[key] = df
            else:
                print("  ⚠️ 无数据")
                results[key] = pd.DataFrame()
        except Exception as e:
            print(f"  ❌ 采集失败: {e}")
            results[key] = pd.DataFrame()
    return results


def collect_valuation(pro, start_date: str, end_date: str) -> pd.DataFrame:
    """上证估值（积分不足跳过）"""
    print(f"[采集] 指数估值 -> 积分不足，已跳过")
    return pd.DataFrame()


def collect_insider(pro, start_date: str, end_date: str) -> pd.DataFrame:
    """产业资本增减持"""
    print(f"[采集] 产业资本增减持 {start_date} ~ {end_date}")
    try:
        df = pro.stk_holdertrade(
            start_date=start_date, end_date=end_date,
            fields="ann_date,ts_code,holder_name,holder_type,"
                   "in_de,change_vol,change_ratio,after_share,"
                   "after_ratio,avg_price,total_share,reason"
        )
        if df is not None and not df.empty:
            df = df.sort_values("ann_date").reset_index(drop=True)
            _append_data(df, RAW_FILES["insider"], key_col="ann_date")
            return df
        print("  ⚠️ 无数据")
        return pd.DataFrame()
    except Exception as e:
        print(f"  ❌ 采集失败: {e}")
        return pd.DataFrame()


def collect_fund(pro, period: str) -> pd.DataFrame:
    """公募基金重仓股（季报）"""
    print(f"[采集] 公募基金重仓股 {period}")
    try:
        df = pro.fund_portfolio(
            period=period,
            fields="ts_code,ann_date,end_date,symbol,mkv,amount,stk_mkv_ratio,stk_float_ratio"
        )
        if df is not None and not df.empty:
            path = DATA_DIR / FUND_FILE_PATTERN.format(period=period)
            _overwrite_data(df, path)
            _overwrite_data(df, FUND_LATEST_FILE)
            return df
        print("  ⚠️ 无数据")
        return pd.DataFrame()
    except Exception as e:
        print(f"  ❌ 采集失败: {e}")
        return pd.DataFrame()


# ─────────────────────────────────────────────────────────────
#  数 据 采 集 层  ── v2.0 新 增 函 数
# ─────────────────────────────────────────────────────────────

def _get_trading_dates(start_date: str, end_date: str) -> List[str]:
    """
    从已有的 index_sh 数据中提取交易日列表，避免额外接口调用。
    如果本地无数据，则按自然日回退（可能包含非交易日，采集时自动返回空）。
    """
    df = _read_data(RAW_FILES["index_sh"])
    if not df.empty and "trade_date" in df.columns:
        dates = df[
            (df["trade_date"] >= start_date) &
            (df["trade_date"] <= end_date)
        ]["trade_date"].sort_values().unique().tolist()
        if dates:
            return dates
    # 降级：生成自然日列表
    s = datetime.strptime(start_date, "%Y%m%d")
    e = datetime.strptime(end_date,   "%Y%m%d")
    return [
        (s + timedelta(days=i)).strftime("%Y%m%d")
        for i in range((e - s).days + 1)
        if (s + timedelta(days=i)).weekday() < 5  # 跳过周末
    ]


def collect_limit_data(pro, start_date: str, end_date: str) -> Dict[str, pd.DataFrame]:
    """
    【v2.0 新增】采集涨停/跌停/炸板明细
    接口：limit_list_d
    积分门槛：5000积分（门槛，不消耗）；5000分以下无权限调取
    频次上限：5000分 → 200次/分钟，每天1万次上限；8000分+ → 无每日上限
    返回: {"up": df, "down": df, "break": df}

    存储策略：
      - limit_up_raw.csv     涨停股明细（含连板次数）
      - limit_down_raw.csv   跌停股明细
      - limit_break_raw.csv  炸板股明细

    字段说明（Tushare limit_list_d）：
      ts_code      股票代码
      trade_date   交易日
      name         股票名称
      close        收盘价
      pct_chg      涨跌幅
      amp          振幅
      fc_ratio     封单比例（封单量/流通盘）
      fl_ratio     封单金额占比
      fd_amount    封单金额（万元）
      limit_times  连板次数（1=首板，2=二连板，以此类推）
      limit        涨停类型（涨停/地天板等）
      first_time   首次封板时间
      last_time    最后封板时间
      open_times   开板次数
      strth        封板强度
      mean_amount  近10日均成交额（万元）
    """
    print(f"[采集] 涨跌停/炸板数据 {start_date} ~ {end_date}")

    trading_dates = _get_trading_dates(start_date, end_date)
    results: Dict[str, List[pd.DataFrame]] = {"up": [], "down": [], "break": []}
    type_map = {"up": "U", "down": "D", "break": "Z"}
    type_name = {"up": "涨停", "down": "跌停", "break": "炸板"}

    for trade_date in trading_dates:
        for key, limit_type in type_map.items():
            try:
                df = pro.limit_list_d(
                    trade_date=trade_date,
                    limit_type=limit_type,
                    fields="ts_code,trade_date,name,close,pct_chg,amp,"
                           "fc_ratio,fl_ratio,fd_amount,limit_times,limit,"
                           "first_time,last_time,open_times,strth,mean_amount"
                )
                if df is not None and not df.empty:
                    results[key].append(df)
            except Exception as e:
                print(f"  ⚠️ {trade_date} {type_name[key]} 采集失败: {e}")

    final: Dict[str, pd.DataFrame] = {}
    for key in ["up", "down", "break"]:
        if results[key]:
            combined = pd.concat(results[key], ignore_index=True).sort_values("trade_date")
            _append_data_multi_key(combined, RAW_FILES[f"limit_{key}"],
                                   key_cols=["trade_date", "ts_code"])
            final[key] = combined
            print(f"  ✅ {type_name[key]}：共 {len(combined)} 条记录，"
                  f"覆盖 {combined['trade_date'].nunique()} 个交易日")
        else:
            final[key] = pd.DataFrame()

    return final


def collect_market_breadth(pro, start_date: str, end_date: str) -> pd.DataFrame:
    """
    【v2.0 新增】采集全市场日线行情（仅 pct_chg），用于计算市场宽度和赚钱效应
    接口：daily
    积分门槛：120积分即可调取（注册填资料即得），无每日总量限制
    频次上限：基础积分 500次/分钟，5000分+ 频次更高
    存储：market_daily_raw.csv（聚合汇总，非原始明细）

    注意：全市场日线数据量大，每次按交易日采集并聚合统计后只存汇总表，
          不存原始5000+条/天的明细（节省磁盘 + 提速）。
          汇总字段见 _calc_breadth_stats()。
    """
    print(f"[采集] 全市场宽度数据 {start_date} ~ {end_date}")

    trading_dates = _get_trading_dates(start_date, end_date)
    daily_stats: List[Dict] = []

    for trade_date in trading_dates:
        try:
            df = pro.daily(
                trade_date=trade_date,
                fields="ts_code,trade_date,pct_chg,close,pre_close,vol,amount"
            )
            if df is not None and not df.empty:
                # 实时计算统计量，只存汇总（不存原始明细）
                stats = _calc_breadth_stats(df, trade_date)
                daily_stats.append(stats)
        except Exception as e:
            print(f"  ⚠️ {trade_date} 市场宽度采集失败: {e}")

    if daily_stats:
        df_stats = pd.DataFrame(daily_stats).sort_values("trade_date")
        _append_data(df_stats, RAW_FILES["market_daily"])
        print(f"  ✅ 市场宽度：共 {len(df_stats)} 个交易日汇总")
        return df_stats
    else:
        print("  ⚠️ 无数据")
        return pd.DataFrame()


def _calc_breadth_stats(df_raw: pd.DataFrame, trade_date: str) -> Dict:
    """
    从单日全市场日线原始数据，计算市场宽度 + 赚钱效应 + 亏钱效应统计
    pct_chg 单位：% （Tushare 原始值，如 3.52 表示涨3.52%）
    """
    df = df_raw.copy()
    df["pct_chg"] = pd.to_numeric(df["pct_chg"], errors="coerce")
    df = df.dropna(subset=["pct_chg"])

    total = len(df)

    # 市场宽度
    up_count   = int((df["pct_chg"] > 0).sum())
    down_count = int((df["pct_chg"] < 0).sum())
    flat_count = int((df["pct_chg"] == 0).sum())
    ad_ratio   = round(up_count / down_count, 3) if down_count > 0 else None

    # 赚钱效应（上涨梯队）
    up1_count  = int((df["pct_chg"] >= 1).sum())
    up3_count  = int((df["pct_chg"] >= 3).sum())
    up5_count  = int((df["pct_chg"] >= 5).sum())
    up9_count  = int((df["pct_chg"] >= 9).sum())   # 近似涨停（非一字板）

    # 亏钱效应（下跌梯队）
    dn1_count  = int((df["pct_chg"] <= -1).sum())
    dn3_count  = int((df["pct_chg"] <= -3).sum())
    dn5_count  = int((df["pct_chg"] <= -5).sum())
    dn9_count  = int((df["pct_chg"] <= -9).sum())  # 近似跌停

    # 赚钱效应得分：简单计算（涨幅3%+占比 vs 跌幅3%+占比）
    earn_score = round((up3_count - dn3_count) / total * 100, 2) if total > 0 else 0

    return {
        "trade_date": trade_date,
        # 市场宽度
        "total":      total,
        "up":         up_count,
        "down":       down_count,
        "flat":       flat_count,
        "ad_ratio":   ad_ratio,         # A/D Ratio，>1 偏多
        # 赚钱效应
        "up1":        up1_count,        # 涨幅1%+
        "up3":        up3_count,        # 涨幅3%+
        "up5":        up5_count,        # 涨幅5%+
        "up9":        up9_count,        # 涨幅9%+（准涨停）
        # 亏钱效应
        "dn1":        dn1_count,
        "dn3":        dn3_count,
        "dn5":        dn5_count,
        "dn9":        dn9_count,
        # 综合得分（正=赚钱效应强，负=亏钱效应强）
        "earn_score": earn_score,
    }


def update_stock_basic(pro) -> pd.DataFrame:
    """
    【v2.0 新增】更新股票基础信息缓存（行业分类）
    接口：stock_basic（免费）
    更新频率：每月一次即可，run_daily 会检查是否需要更新
    """
    print("[采集] 股票基础信息（行业分类）")
    try:
        df = pro.stock_basic(
            exchange="",
            list_status="L",
            fields="ts_code,symbol,name,area,industry,market,list_date"
        )
        if df is not None and not df.empty:
            _overwrite_data(df, RAW_FILES["stock_basic"])
            print(f"  ✅ 已更新 {len(df)} 只股票基础信息")
            return df
        print("  ⚠️ 无数据")
        return pd.DataFrame()
    except Exception as e:
        print(f"  ❌ 采集失败: {e}")
        return pd.DataFrame()


# ─────────────────────────────────────────────────────────────
#  量 能 分 析 辅 助（原有）
# ─────────────────────────────────────────────────────────────

def _calc_volume_signal(amount_yi: float, ma5: float, ma20: float) -> str:
    if amount_yi >= VOL_THRESHOLDS["very_high"]:
        level = f"极度放量（{amount_yi:.0f}亿，市场过热预警）"
    elif amount_yi >= VOL_THRESHOLDS["high"]:
        level = f"明显放量（{amount_yi:.0f}亿，市场活跃）"
    elif amount_yi >= VOL_THRESHOLDS["normal_hi"]:
        level = f"正常偏高（{amount_yi:.0f}亿）"
    elif amount_yi >= VOL_THRESHOLDS["normal_lo"]:
        level = f"正常区间（{amount_yi:.0f}亿）"
    elif amount_yi >= VOL_THRESHOLDS["low"]:
        level = f"偏低（{amount_yi:.0f}亿，市场观望）"
    elif amount_yi >= VOL_THRESHOLDS["very_low"]:
        level = f"明显萎缩（{amount_yi:.0f}亿，市场冷淡）"
    else:
        level = f"极度萎缩（{amount_yi:.0f}亿，市场极度冷淡）"

    vol_ratio = amount_yi / ma5 if ma5 > 0 else 1.0
    if vol_ratio >= 2.0:
        ratio_desc = f"量比{vol_ratio:.2f}（异常放量）"
    elif vol_ratio >= 1.5:
        ratio_desc = f"量比{vol_ratio:.2f}（明显放大）"
    elif vol_ratio >= 1.2:
        ratio_desc = f"量比{vol_ratio:.2f}（温和放大）"
    elif vol_ratio >= 0.8:
        ratio_desc = f"量比{vol_ratio:.2f}（持平）"
    elif vol_ratio >= 0.5:
        ratio_desc = f"量比{vol_ratio:.2f}（萎缩）"
    else:
        ratio_desc = f"量比{vol_ratio:.2f}（大幅萎缩）"

    return f"{level}；{ratio_desc}"


def _calc_vol_trend(series: pd.Series, window: int = 5) -> str:
    if len(series) < window:
        return "数据不足"
    recent = series.tail(window).values
    diffs  = [recent[i] - recent[i-1] for i in range(1, len(recent))]
    up     = sum(1 for d in diffs if d > 0)
    down   = sum(1 for d in diffs if d < 0)
    if up >= window - 1:
        return f"连续{window}日放量趋势"
    elif down >= window - 1:
        return f"连续{window}日缩量趋势"
    elif up > down:
        return "量能温和扩张"
    else:
        return "量能温和收缩"


# ─────────────────────────────────────────────────────────────
#  情 绪 & 宽 度 分 析 辅 助  ── v2.0 新 增
# ─────────────────────────────────────────────────────────────

def _analyze_limit_board(df_up: pd.DataFrame, df_down: pd.DataFrame,
                         df_break: pd.DataFrame, trade_date: str) -> Dict:
    """
    分析单日涨跌停情绪数据，返回结构化统计

    返回字段：
      date              交易日
      up_count          涨停家数
      down_count        跌停家数
      break_count       炸板家数
      bomb_rate         炸板率（炸板/（涨停+炸板），衡量封板失败率）
      limit_board_tiers 连板梯队 {连板数: 家数}
      multi_board       3连板以上家数（强情绪信号）
      sentiment_level   情绪级别（极冷/冷淡/中性/活跃/热烈/过热）
      leaders           连板龙头列表（3板+，附行业信息）
      avg_fd_amount     平均封单金额（万元，衡量封单质量）
      strong_limit      强封（open_times=0）家数
    """
    result: Dict = {
        "trade_date":          trade_date,
        "up_count":            0,
        "down_count":          0,
        "break_count":         0,
        "bomb_rate":           None,
        "limit_board_tiers":   {},
        "multi_board_count":   0,    # 3连板+
        "sentiment_level":     "数据缺失",
        "leaders":             [],
        "avg_fd_amount_wan":   None,
        "strong_limit_count":  0,    # 强封（全天未开板）
    }

    # ── 涨停统计 ──
    if not df_up.empty:
        day_up = df_up[df_up["trade_date"].astype(str) == str(trade_date)]
        result["up_count"] = len(day_up)

        if not day_up.empty:
            # 连板梯队
            day_up["limit_times"] = pd.to_numeric(
                day_up["limit_times"], errors="coerce").fillna(1).astype(int)
            tiers = dict(
                sorted(collections.Counter(day_up["limit_times"].tolist()).items())
            )
            result["limit_board_tiers"] = tiers
            result["multi_board_count"]  = int(
                day_up["limit_times"].apply(lambda x: 1 if x >= 3 else 0).sum()
            )

            # 强封（open_times == 0，全天未开板）
            if "open_times" in day_up.columns:
                day_up["open_times"] = pd.to_numeric(day_up["open_times"], errors="coerce")
                result["strong_limit_count"] = int((day_up["open_times"] == 0).sum())

            # 平均封单金额
            if "fd_amount" in day_up.columns:
                fd = pd.to_numeric(day_up["fd_amount"], errors="coerce").dropna()
                if not fd.empty:
                    result["avg_fd_amount_wan"] = round(float(fd.mean()), 2)

            # 连板龙头（3板+）
            leaders_df = day_up[day_up["limit_times"] >= 3].sort_values(
                "limit_times", ascending=False
            ).head(10)
            result["leaders"] = leaders_df[
                [c for c in ["ts_code", "name", "limit_times", "close", "pct_chg", "limit"]
                 if c in leaders_df.columns]
            ].to_dict("records")

        # 情绪级别
        up_n = result["up_count"]
        if up_n < SENTIMENT_THRESHOLDS["极冷"]:
            result["sentiment_level"] = "极冷"
        elif up_n < SENTIMENT_THRESHOLDS["冷淡"]:
            result["sentiment_level"] = "冷淡"
        elif up_n < SENTIMENT_THRESHOLDS["中性"]:
            result["sentiment_level"] = "中性"
        elif up_n < SENTIMENT_THRESHOLDS["活跃"]:
            result["sentiment_level"] = "活跃"
        elif up_n < SENTIMENT_THRESHOLDS["过热"]:
            result["sentiment_level"] = "热烈"
        else:
            result["sentiment_level"] = "过热预警"

    # ── 跌停统计 ──
    if not df_down.empty:
        day_down = df_down[df_down["trade_date"].astype(str) == str(trade_date)]
        result["down_count"] = len(day_down)

    # ── 炸板统计 ──
    if not df_break.empty:
        day_break = df_break[df_break["trade_date"].astype(str) == str(trade_date)]
        result["break_count"] = len(day_break)

    # ── 炸板率 ──
    total_attempted = result["up_count"] + result["break_count"]
    if total_attempted > 0:
        result["bomb_rate"] = round(result["break_count"] / total_attempted * 100, 1)

    return result


def _analyze_breadth(df_breadth: pd.DataFrame, trade_date: str,
                     lookback: int = 20) -> Dict:
    """
    从市场宽度汇总表，提取当日及近期趋势数据

    返回字段：
      today             当日宽度统计
      trend             近N日趋势（AD Ratio均值、赚钱效应均分）
      breadth_signal    市场宽度信号（偏多/中性/偏空）
    """
    result: Dict = {
        "trade_date": trade_date,
        "today":      {},
        "trend":      {},
        "breadth_signal": "数据缺失",
    }
    if df_breadth.empty:
        return result

    df = df_breadth.copy()
    for col in ["up", "down", "flat", "total", "up3", "dn3",
                "ad_ratio", "earn_score", "up5", "dn5", "up9", "dn9"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.sort_values("trade_date")
    recent = df[df["trade_date"] <= str(trade_date)].tail(lookback)

    if recent.empty:
        return result

    cur = recent.iloc[-1]

    # 当日数据
    result["today"] = {
        "total":      int(cur.get("total", 0)) if pd.notna(cur.get("total")) else None,
        "up":         int(cur.get("up", 0))    if pd.notna(cur.get("up")) else None,
        "down":       int(cur.get("down", 0))  if pd.notna(cur.get("down")) else None,
        "flat":       int(cur.get("flat", 0))  if pd.notna(cur.get("flat")) else None,
        "ad_ratio":   round(float(cur["ad_ratio"]), 3)   if pd.notna(cur.get("ad_ratio")) else None,
        "earn_score": round(float(cur["earn_score"]), 2) if pd.notna(cur.get("earn_score")) else None,
        # 赚钱效应梯队
        "up3":  int(cur.get("up3", 0)) if pd.notna(cur.get("up3")) else None,
        "up5":  int(cur.get("up5", 0)) if pd.notna(cur.get("up5")) else None,
        "up9":  int(cur.get("up9", 0)) if pd.notna(cur.get("up9")) else None,
        # 亏钱效应梯队
        "dn3":  int(cur.get("dn3", 0)) if pd.notna(cur.get("dn3")) else None,
        "dn5":  int(cur.get("dn5", 0)) if pd.notna(cur.get("dn5")) else None,
        "dn9":  int(cur.get("dn9", 0)) if pd.notna(cur.get("dn9")) else None,
    }

    # 近期趋势
    if len(recent) >= 5:
        result["trend"] = {
            "ad_ratio_5d_avg":    round(float(recent.tail(5)["ad_ratio"].mean()), 3)
                                  if "ad_ratio" in recent.columns else None,
            "ad_ratio_20d_avg":   round(float(recent["ad_ratio"].mean()), 3)
                                  if "ad_ratio" in recent.columns else None,
            "earn_score_5d_avg":  round(float(recent.tail(5)["earn_score"].mean()), 2)
                                  if "earn_score" in recent.columns else None,
            "earn_score_20d_avg": round(float(recent["earn_score"].mean()), 2)
                                  if "earn_score" in recent.columns else None,
            "up3_5d_avg":         round(float(recent.tail(5)["up3"].mean()), 0)
                                  if "up3" in recent.columns else None,
        }

    # 宽度信号判断
    ad = result["today"].get("ad_ratio")
    es = result["today"].get("earn_score")
    if ad is not None and es is not None:
        if ad >= 2.0 and es >= 5:
            result["breadth_signal"] = "强烈偏多（普涨格局）"
        elif ad >= 1.5 or es >= 3:
            result["breadth_signal"] = "偏多"
        elif ad >= 1.0 and es >= 0:
            result["breadth_signal"] = "中性偏多"
        elif ad >= 0.8 or es >= -2:
            result["breadth_signal"] = "中性"
        elif ad >= 0.5:
            result["breadth_signal"] = "偏空（普跌格局）"
        else:
            result["breadth_signal"] = "强烈偏空"

    return result


def _enrich_leaders_with_industry(leaders: List[Dict]) -> List[Dict]:
    """
    为连板龙头附加行业信息（从 stock_basic 缓存中查找）
    如果缓存不存在则跳过
    """
    if not leaders:
        return leaders

    df_basic = _read_data(RAW_FILES["stock_basic"])
    if df_basic.empty or "industry" not in df_basic.columns:
        return leaders

    industry_map = df_basic.set_index("ts_code")["industry"].to_dict()
    area_map     = df_basic.set_index("ts_code").get("area", pd.Series()).to_dict()

    for item in leaders:
        code = item.get("ts_code", "")
        item["industry"] = industry_map.get(code, "未知")
        item["area"]     = area_map.get(code, "")

    return leaders


def _group_leaders_by_industry(leaders: List[Dict]) -> Dict[str, List[str]]:
    """
    按行业聚类连板龙头，用于题材热度判断
    返回：{行业: [股票名称列表]}
    """
    grouped: Dict[str, List[str]] = {}
    for item in leaders:
        industry = item.get("industry", "其他")
        name     = item.get("name", item.get("ts_code", ""))
        boards   = item.get("limit_times", 1)
        grouped.setdefault(industry, []).append(f"{name}({boards}板)")

    # 按行业内家数降序排列
    return dict(sorted(grouped.items(), key=lambda x: len(x[1]), reverse=True))


def _group_limits_by_industry(df: pd.DataFrame, date: str, with_boards: bool = True) -> Dict[str, List[str]]:
    """
    把某日全部涨停/跌停股按行业分组。
    返回：{行业: ["股票名(N板)", ...]}，行业内按连板数降序，行业间按家数降序。
    """
    if df is None or df.empty or "trade_date" not in df.columns:
        return {}
    day = df[df["trade_date"].astype(str) == str(date)].copy()
    if day.empty:
        return {}

    df_basic = _read_data(RAW_FILES["stock_basic"])
    industry_map = (df_basic.set_index("ts_code")["industry"].to_dict()
                    if not df_basic.empty and "industry" in df_basic.columns else {})

    def _boards(row):
        try:
            return int(float(row.get("limit_times", 1) or 1))
        except (ValueError, TypeError):
            return 1

    rows = []
    for _, r in day.iterrows():
        code = r.get("ts_code", "")
        rows.append({
            "name":     r.get("name", code),
            "industry": industry_map.get(code, "未知"),
            "boards":   _boards(r),
        })

    grouped: Dict[str, List[tuple]] = {}
    for it in rows:
        grouped.setdefault(it["industry"], []).append((it["name"], it["boards"]))

    out: Dict[str, List[str]] = {}
    for ind, items in grouped.items():
        items.sort(key=lambda x: x[1], reverse=True)  # 行业内按板数降序
        out[ind] = [f"{n}({b}板)" if with_boards and b > 1 else n for n, b in items]

    # 行业间按家数降序
    return dict(sorted(out.items(), key=lambda x: len(x[1]), reverse=True))


# ─────────────────────────────────────────────────────────────
#  数 据 导 出 层 （供AI分析使用）
# ─────────────────────────────────────────────────────────────

def export_context(trade_date: str, lookback_days: int = 60) -> Dict:
    """导出结构化市场上下文（JSON），包含全部维度"""
    print(f"\n[导出] 生成 {trade_date} 市场数据上下文...")

    context = {
        "meta": {
            "export_date":  trade_date,
            "lookback_days": lookback_days,
            "data_time":    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "data_source":  "Tushare Pro",
            "version":      "2.0"
        },
        "data": {}
    }

    # ── 1. 北向资金 ──────────────────────────────────────────
    df = _read_data(RAW_FILES["northbound"])
    if not df.empty:
        df["north_money"] = pd.to_numeric(df["north_money"], errors="coerce")
        df = df.dropna(subset=["north_money"]).tail(lookback_days)
        if not df.empty:
            context["data"]["northbound"] = {
                "latest": df.iloc[-1].to_dict(),
                "summary": {
                    "mean_5d":            round(float(df.tail(5)["north_money"].mean()), 2),
                    "mean_20d":           round(float(df.tail(20)["north_money"].mean()), 2),
                    "sum_20d":            round(float(df.tail(20)["north_money"].sum()), 2),
                    "positive_days_20d":  int((df.tail(20)["north_money"] > 0).sum()),
                    "max":                round(float(df["north_money"].max()), 2),
                    "min":                round(float(df["north_money"].min()), 2),
                    "sample_count":       len(df)
                }
            }

    # ── 2. 两融余额 ──────────────────────────────────────────
    df = _read_data(RAW_FILES["margin"])
    if not df.empty:
        for col in ["rzye", "rqye", "rzrqye"]:
            if f"{col}_sh" in df.columns and f"{col}_sz" in df.columns:
                df[col] = (pd.to_numeric(df[f"{col}_sh"], errors="coerce") +
                           pd.to_numeric(df[f"{col}_sz"], errors="coerce"))
        df["rzye"] = pd.to_numeric(df["rzye"], errors="coerce")
        df = df.dropna(subset=["rzye"]).tail(lookback_days)
        if not df.empty:
            context["data"]["margin"] = {
                "latest": df.iloc[-1].to_dict(),
                "summary": {
                    "mean_5d":      round(float(df.tail(5)["rzye"].mean()), 2),
                    "mean_20d":     round(float(df.tail(20)["rzye"].mean()), 2),
                    "max":          round(float(df["rzye"].max()), 2),
                    "min":          round(float(df["rzye"].min()), 2),
                    "sample_count": len(df)
                }
            }

    # ── 3. 量能分析（沪深合计）────────────────────────────────
    df_sh = _read_data(RAW_FILES["index_sh"])
    df_sz = _read_data(RAW_FILES["index_sz"])

    if not df_sh.empty and not df_sz.empty:
        for df_tmp in [df_sh, df_sz]:
            for col in ["open", "high", "low", "close", "vol", "amount"]:
                df_tmp[col] = pd.to_numeric(df_tmp[col], errors="coerce")

        df_sh = df_sh.dropna(subset=["close"]).tail(lookback_days)
        df_sz = df_sz.dropna(subset=["close"]).tail(lookback_days)

        merged = pd.merge(
            df_sh[["trade_date","open","high","low","close","vol","amount"]].rename(
                columns={c: f"{c}_sh" for c in ["open","high","low","close","vol","amount"]}),
            df_sz[["trade_date","close","vol","amount"]].rename(
                columns={c: f"{c}_sz" for c in ["close","vol","amount"]}),
            on="trade_date"
        ).sort_values("trade_date").reset_index(drop=True)

        merged["amount_total_yi"] = (
            merged["amount_sh"].fillna(0) + merged["amount_sz"].fillna(0)
        ) / 1000000

        merged["vol_ma5"]  = merged["amount_total_yi"].rolling(5).mean()
        merged["vol_ma10"] = merged["amount_total_yi"].rolling(10).mean()
        merged["vol_ma20"] = merged["amount_total_yi"].rolling(20).mean()
        merged["vol_ratio"] = merged["amount_total_yi"] / merged["vol_ma5"]
        merged["close_ma5"]  = merged["close_sh"].rolling(5).mean()
        merged["close_ma20"] = merged["close_sh"].rolling(20).mean()

        cur  = merged.iloc[-1]
        prev = merged.iloc[-2] if len(merged) >= 2 else cur

        price_up   = float(cur["close_sh"]) > float(prev["close_sh"])
        vol_expand = float(cur["amount_total_yi"]) > float(cur["vol_ma5"])

        if price_up and vol_expand:
            vol_price_match = "量价齐升（做多信号）"
        elif price_up and not vol_expand:
            vol_price_match = "缩量上涨（需警惕持续性）"
        elif not price_up and vol_expand:
            vol_price_match = "放量下跌（做空信号，卖压较重）"
        else:
            vol_price_match = "缩量下跌（市场分歧，抛压有限）"

        context["data"]["volume"] = {
            "daily_detail": [
                {
                    "trade_date":       row["trade_date"],
                    "close_sh":         round(float(row["close_sh"]), 2),
                    "amount_total_yi":  round(float(row["amount_total_yi"]), 2),
                    "vol_ma5":          round(float(row["vol_ma5"]), 2) if pd.notna(row["vol_ma5"]) else None,
                    "vol_ma20":         round(float(row["vol_ma20"]), 2) if pd.notna(row["vol_ma20"]) else None,
                    "vol_ratio":        round(float(row["vol_ratio"]), 3) if pd.notna(row["vol_ratio"]) else None,
                }
                for _, row in merged.tail(20).iterrows()
            ],
            "latest": {
                "trade_date":      cur["trade_date"],
                "sh_close":        round(float(cur["close_sh"]), 2),
                "amount_sh_yi":    round(float(cur["amount_sh"]) / 1000000, 2),
                "amount_sz_yi":    round(float(cur["amount_sz"]) / 1000000, 2),
                "amount_total_yi": round(float(cur["amount_total_yi"]), 2),
                "vol_ratio":       round(float(cur["vol_ratio"]), 3) if pd.notna(cur["vol_ratio"]) else None,
                "vol_ma5_yi":      round(float(cur["vol_ma5"]), 2)   if pd.notna(cur["vol_ma5"]) else None,
                "vol_ma10_yi":     round(float(cur["vol_ma10"]), 2)  if pd.notna(cur["vol_ma10"]) else None,
                "vol_ma20_yi":     round(float(cur["vol_ma20"]), 2)  if pd.notna(cur["vol_ma20"]) else None,
            },
            "summary": {
                "mean_5d_yi":       round(float(merged.tail(5)["amount_total_yi"].mean()), 2),
                "mean_20d_yi":      round(float(merged.tail(20)["amount_total_yi"].mean()), 2),
                "max_60d_yi":       round(float(merged["amount_total_yi"].max()), 2),
                "min_60d_yi":       round(float(merged["amount_total_yi"].min()), 2),
                "vol_5d_trend":     _calc_vol_trend(merged["amount_total_yi"], window=5),
                "vol_signal":       _calc_volume_signal(
                    float(cur["amount_total_yi"]),
                    float(cur["vol_ma5"]) if pd.notna(cur["vol_ma5"]) else float(cur["amount_total_yi"]),
                    float(cur["vol_ma20"]) if pd.notna(cur["vol_ma20"]) else float(cur["amount_total_yi"])
                ),
                "vol_price_match":  vol_price_match,
                "days_above_1w_yi": int((merged.tail(20)["amount_total_yi"] >= 10000).sum()),
                "sample_count":     len(merged)
            }
        }

        sh = merged[["trade_date","close_sh","open_sh","high_sh","low_sh",
                     "close_ma5","close_ma20"]].copy()
        sh = sh.rename(columns={c: c.replace("_sh","") for c in sh.columns})
        current = sh.iloc[-1]
        context["data"]["index"] = {
            "latest": {k: (round(float(v), 2) if pd.notna(v) else None)
                       for k, v in current.items()},
            "summary": {
                "change_5d":    round(float((current["close"] - sh.iloc[-5]["close"]) / sh.iloc[-5]["close"] * 100), 2) if len(sh) >= 5 else None,
                "change_20d":   round(float((current["close"] - sh.iloc[-20]["close"]) / sh.iloc[-20]["close"] * 100), 2) if len(sh) >= 20 else None,
                "above_ma5":    bool(current["close"] > current["close_ma5"])  if pd.notna(current["close_ma5"]) else None,
                "above_ma20":   bool(current["close"] > current["close_ma20"]) if pd.notna(current["close_ma20"]) else None,
                "sample_count": len(sh)
            }
        }

    elif not df_sh.empty:
        df_sh["close"] = pd.to_numeric(df_sh["close"], errors="coerce")
        df_sh = df_sh.dropna(subset=["close"]).tail(lookback_days)
        if not df_sh.empty:
            df_sh["ma20"] = df_sh["close"].rolling(20).mean()
            current = df_sh.iloc[-1]
            context["data"]["index"] = {
                "latest": current.to_dict(),
                "summary": {
                    "change_5d":  round(float((current["close"] - df_sh.iloc[-5]["close"]) / df_sh.iloc[-5]["close"] * 100), 2) if len(df_sh) >= 5 else None,
                    "change_20d": round(float((current["close"] - df_sh.iloc[-20]["close"]) / df_sh.iloc[-20]["close"] * 100), 2) if len(df_sh) >= 20 else None,
                    "ma20":       round(float(current["ma20"]), 2) if pd.notna(current.get("ma20")) else None,
                    "sample_count": len(df_sh),
                    "note": "深证数据缺失，仅上证量能"
                }
            }

    # ── 4. 估值数据 ──────────────────────────────────────────
    df = _read_data(RAW_FILES["valuation"])
    if not df.empty:
        df["pe_ttm"] = pd.to_numeric(df["pe_ttm"], errors="coerce")
        df = df.dropna(subset=["pe_ttm"]).tail(lookback_days)
        if not df.empty:
            context["data"]["valuation"] = {
                "latest": df.iloc[-1].to_dict(),
                "summary": {
                    "mean_pe":      round(float(df["pe_ttm"].mean()), 2),
                    "min_pe":       round(float(df["pe_ttm"].min()), 2),
                    "max_pe":       round(float(df["pe_ttm"].max()), 2),
                    "sample_count": len(df)
                }
            }

    # ── 5. 产业资本 ──────────────────────────────────────────
    df = _read_data(RAW_FILES["insider"])
    if not df.empty:
        df["ann_date_dt"] = pd.to_datetime(df["ann_date"], format="%Y%m%d")
        cutoff_7d  = datetime.strptime(trade_date, "%Y%m%d") - timedelta(days=7)
        cutoff_30d = datetime.strptime(trade_date, "%Y%m%d") - timedelta(days=30)
        context["data"]["insider"] = {
            "last_7d": {
                "buy":   int(df[df["ann_date_dt"] >= cutoff_7d]["in_de"].str.strip().isin(["增持","买入","增加"]).sum()),
                "sell":  int(df[df["ann_date_dt"] >= cutoff_7d]["in_de"].str.strip().isin(["减持","卖出","减少"]).sum()),
                "total": int(len(df[df["ann_date_dt"] >= cutoff_7d])),
            },
            "last_30d": {
                "buy":   int(df[df["ann_date_dt"] >= cutoff_30d]["in_de"].str.strip().isin(["增持","买入","增加"]).sum()),
                "sell":  int(df[df["ann_date_dt"] >= cutoff_30d]["in_de"].str.strip().isin(["减持","卖出","减少"]).sum()),
                "total": int(len(df[df["ann_date_dt"] >= cutoff_30d]))
            }
        }

    # ── 6. 公募基金 ──────────────────────────────────────────
    if FUND_LATEST_FILE.exists():
        df = pd.read_csv(FUND_LATEST_FILE, dtype=str)
        if not df.empty:
            context["data"]["fund"] = {
                "report_date":  df.iloc[0]["end_date"] if "end_date" in df.columns else None,
                "stock_count":  int(df["symbol"].nunique()) if "symbol" in df.columns else 0,
                "sample_count": len(df)
            }

    # ── 7. 【v2.0 新增】情绪指标（涨跌停 + 连板梯队）────────
    df_up    = _read_data(RAW_FILES["limit_up"])
    df_down  = _read_data(RAW_FILES["limit_down"])
    df_break = _read_data(RAW_FILES["limit_break"])

    if not df_up.empty or not df_down.empty or not df_break.empty:
        # export 日期可能领先于实际数据（如周六导出周五，但数据只到周四），
        # 取原始数据里最新的交易日做分析
        _s_dates = [d["trade_date"].astype(str).max()
                    for d in (df_up, df_down, df_break)
                    if not d.empty and "trade_date" in d.columns]
        s_date = max(_s_dates) if _s_dates else trade_date

        sentiment = _analyze_limit_board(df_up, df_down, df_break, s_date)

        # 附加行业信息到连板龙头
        sentiment["leaders"] = _enrich_leaders_with_industry(sentiment["leaders"])
        sentiment["theme_map"] = _group_leaders_by_industry(sentiment["leaders"])

        # 全部涨停/跌停按行业分组（供前端展示个股+板块）
        sentiment["up_by_industry"]   = _group_limits_by_industry(df_up,   s_date, with_boards=True)
        sentiment["down_by_industry"] = _group_limits_by_industry(df_down, s_date, with_boards=False)

        # 近5日情绪趋势
        sentiment["trend_5d"] = _calc_sentiment_trend(df_up, df_down, df_break, s_date, days=5)

        context["data"]["sentiment"] = sentiment
        print(f"  📊 情绪：涨停{sentiment['up_count']}家 / 跌停{sentiment['down_count']}家 / "
              f"炸板{sentiment['break_count']}家 / 炸板率{sentiment.get('bomb_rate', '-')}% / "
              f"情绪:{sentiment['sentiment_level']}")
    else:
        context["data"]["sentiment"] = {"note": "涨跌停数据未采集，请运行 collect_limit_data()"}

    # ── 8. 【v2.0 新增】市场宽度 + 赚钱效应 ─────────────────
    df_breadth = _read_data(RAW_FILES["market_daily"])
    if not df_breadth.empty:
        # 同理用宽度数据里最新交易日
        b_date = (df_breadth["trade_date"].astype(str).max()
                  if "trade_date" in df_breadth.columns else trade_date)
        breadth = _analyze_breadth(df_breadth, b_date, lookback=20)
        context["data"]["market_breadth"] = breadth

        today = breadth.get("today", {})
        print(f"  📊 宽度：涨{today.get('up','-')}家 / 跌{today.get('down','-')}家 / "
              f"A/D={today.get('ad_ratio','-')} / 信号:{breadth.get('breadth_signal','-')}")
    else:
        context["data"]["market_breadth"] = {"note": "市场宽度数据未采集，请运行 collect_market_breadth()"}

    # 保存JSON
    json_path = DATA_DIR / CONTEXT_FILE_PATTERN.format(trade_date=trade_date)
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(context, f, ensure_ascii=False, indent=2, default=str)
    print(f"  ✅ 已保存上下文 -> {json_path.name}")

    return context


def _calc_sentiment_trend(df_up: pd.DataFrame, df_down: pd.DataFrame,
                          df_break: pd.DataFrame, end_date: str, days: int = 5) -> List[Dict]:
    """
    计算近N日情绪走势（每日涨停/跌停/炸板家数变化，用于判断情绪升温/降温）
    """
    trend = []
    end_dt = datetime.strptime(str(end_date), "%Y%m%d")

    all_dates = set()
    for df in [df_up, df_down, df_break]:
        if not df.empty and "trade_date" in df.columns:
            all_dates.update(df["trade_date"].astype(str).unique())

    # 取最近N个交易日（含当日）
    recent_dates = sorted([
        d for d in all_dates
        if datetime.strptime(d, "%Y%m%d") <= end_dt
    ])[-days:]

    for d in recent_dates:
        up_n   = len(df_up[df_up["trade_date"].astype(str)   == d]) if not df_up.empty   else 0
        down_n = len(df_down[df_down["trade_date"].astype(str) == d]) if not df_down.empty else 0
        brk_n  = len(df_break[df_break["trade_date"].astype(str) == d]) if not df_break.empty else 0
        bomb   = round(brk_n / (up_n + brk_n) * 100, 1) if (up_n + brk_n) > 0 else None
        trend.append({
            "trade_date": d,
            "up":         up_n,
            "down":       down_n,
            "break":      brk_n,
            "bomb_rate":  bomb,
        })

    return trend


# ─────────────────────────────────────────────────────────────
#  归 档 层
# ─────────────────────────────────────────────────────────────

def archive_old_data(keep_days: int = KEEP_DAYS) -> Dict:
    print(f"\n{'='*60}")
    print(f"  📦 开始归档（保留最近 {keep_days} 天数据）")
    print(f"{'='*60}")

    year = datetime.now().year
    archive_year_dir = ARCHIVE_DIR / str(year)
    archive_year_dir.mkdir(parents=True, exist_ok=True)
    backup_dir = BACKUP_DIR / datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir.mkdir(parents=True, exist_ok=True)

    archived_count = 0
    archived_files = []

    for file_path in DATA_DIR.glob("*_raw.csv"):
        if file_path.name.startswith("fund_portfolio") or file_path.name == "stock_basic_cache.csv":
            continue
        print(f"\n  处理 {file_path.name}...")
        df = pd.read_csv(file_path, dtype=str)

        date_col = "trade_date" if "trade_date" in df.columns else (
            "ann_date" if "ann_date" in df.columns else None
        )
        if not date_col:
            continue

        df["__date__"] = pd.to_datetime(df[date_col], format="%Y%m%d")
        cutoff = datetime.now() - timedelta(days=keep_days)
        old = df[df["__date__"] < cutoff]
        new = df[df["__date__"] >= cutoff]

        if not old.empty:
            shutil.copy2(file_path, backup_dir / file_path.name)
            archive_path = archive_year_dir / file_path.name
            old_clean = old.drop(columns=["__date__"])
            if archive_path.exists():
                existing = pd.read_csv(archive_path, dtype=str)
                pd.concat([existing, old_clean], ignore_index=True).to_csv(
                    archive_path, index=False, encoding="utf-8-sig")
            else:
                old_clean.to_csv(archive_path, index=False, encoding="utf-8-sig")

            new_clean = new.drop(columns=["__date__"])
            new_clean.to_csv(file_path, index=False, encoding="utf-8-sig")
            archived_count += len(old)
            archived_files.append(file_path.name)
            print(f"    ✅ 归档 {len(old)} 条，主文件保留 {len(new)} 条")
        else:
            print(f"    ⏭️  无需归档")

    result = {
        "archived_count": archived_count,
        "archived_files": archived_files,
        "archive_dir":    str(archive_year_dir),
        "backup_dir":     str(backup_dir)
    }

    print(f"\n{'='*60}")
    print(f"  ✅ 归档完成！共归档 {archived_count} 条")
    print(f"  📁 归档目录: {archive_year_dir}")
    print(f"  💾 备份目录: {backup_dir}")
    print(f"{'='*60}\n")
    return result


def clean_old_archives(years_to_keep: int = 3):
    print(f"\n🧹 清理 {years_to_keep} 年前的归档数据...")
    current_year = datetime.now().year
    deleted_count = 0
    for d in ARCHIVE_DIR.iterdir():
        if d.is_dir() and d.name.isdigit() and int(d.name) < current_year - years_to_keep:
            shutil.rmtree(d)
            deleted_count += 1
            print(f"  🗑️  已删除: {d.name}")
    print(f"✅ 清理完成，删除了 {deleted_count} 个旧归档目录")


# ─────────────────────────────────────────────────────────────
#  数 据 检 查 层
# ─────────────────────────────────────────────────────────────

def check_data_quality() -> Dict:
    print(f"\n{'='*60}")
    print(f"  🔍 数据质量检查")
    print(f"{'='*60}")
    result = {}

    for name, path in RAW_FILES.items():
        print(f"\n  📄 {name}:")
        if path.exists():
            df = pd.read_csv(path, dtype=str)
            print(f"     记录数: {len(df)}")
            date_col = "trade_date" if "trade_date" in df.columns else None
            if date_col:
                df[date_col] = pd.to_datetime(df[date_col], format="%Y%m%d")
                print(f"     日期范围: {df[date_col].min().strftime('%Y-%m-%d')} ~ {df[date_col].max().strftime('%Y-%m-%d')}")
                expected = (df[date_col].max() - df[date_col].min()).days
                density  = len(df) / expected * 100 if expected > 0 else 0
                print(f"     数据密度: {density:.1f}%")
                result[name] = {"count": len(df), "density": round(density, 1)}
        else:
            print(f"     ⚠️ 文件不存在")
            result[name] = {"error": "file not found"}

    if FUND_LATEST_FILE.exists():
        df = pd.read_csv(FUND_LATEST_FILE, dtype=str)
        print(f"\n  📄 公募基金最新季报: {len(df)} 条")
        result["fund"] = {"count": len(df)}

    print(f"\n{'='*60}\n")
    return result


# ─────────────────────────────────────────────────────────────
#  主 流 程
# ─────────────────────────────────────────────────────────────

def run_daily(days_back: int = COLLECT_DAYS) -> Dict:
    pro = init()
    today     = get_today()
    end_date  = today.strftime("%Y%m%d")
    start_date = (today - timedelta(days=days_back)).strftime("%Y%m%d")

    print("\n" + "="*60)
    print("  📊 A股数据中台 v2.0 - 增量采集")
    print("="*60)
    print(f"  采集区间: {start_date} ~ {end_date}")
    print(f"  数据目录: {DATA_DIR}")
    print("="*60 + "\n")

    results = {}

    # ── 原有维度 ──
    results["northbound"] = collect_northbound(pro, start_date, end_date)
    results["margin"]     = collect_margin(pro, start_date, end_date)
    index_results         = collect_index(pro, start_date, end_date)
    results["index_sh"]   = index_results.get("index_sh", pd.DataFrame())
    results["index_sz"]   = index_results.get("index_sz", pd.DataFrame())
    results["valuation"]  = collect_valuation(pro, start_date, end_date)
    results["insider"]    = collect_insider(pro, start_date, end_date)

    # ── v2.0 新增维度 ──
    limit_results            = collect_limit_data(pro, start_date, end_date)
    results["limit_up"]      = limit_results.get("up",    pd.DataFrame())
    results["limit_down"]    = limit_results.get("down",  pd.DataFrame())
    results["limit_break"]   = limit_results.get("break", pd.DataFrame())
    results["market_breadth"] = collect_market_breadth(pro, start_date, end_date)

    # 股票基础信息：每月更新一次
    stock_basic_path = RAW_FILES["stock_basic"]
    need_refresh_basic = (
        not stock_basic_path.exists() or
        (datetime.now() - datetime.fromtimestamp(stock_basic_path.stat().st_mtime)).days > 30
    )
    if need_refresh_basic:
        results["stock_basic"] = update_stock_basic(pro)
    else:
        print("[跳过] 股票基础信息（30天内已更新）")
        results["stock_basic"] = _read_data(stock_basic_path)

    # 公募基金（按季报）
    m, y = today.month, today.year
    period = (
        f"{y-1}1231" if m <= 3 else
        f"{y}0331"   if m <= 6 else
        f"{y}0630"   if m <= 9 else
        f"{y}0930"
    )
    results["fund"] = collect_fund(pro, period)

    # 导出上下文
    context = export_context(end_date, lookback_days=60)

    summary = {
        "date":      end_date,
        "collected": {k: len(v) if v is not None and not v.empty else 0
                      for k, v in results.items()},
        "context":   context
    }

    print("\n" + "="*60)
    print("  ✅ 数据采集完成！v2.0")
    print("="*60)
    print(f"\n📊 采集统计:")
    for name, count in summary["collected"].items():
        flag = "🆕" if name in ["limit_up","limit_down","limit_break","market_breadth","stock_basic"] else "  "
        print(f"  {flag} {name}: {count} 条")

    print(f"\n📁 数据目录: {DATA_DIR}")
    print(f"📋 上下文文件: context_{end_date}.json")
    print("\n💡 v2.0 新增维度:")
    print("  🆕 limit_up_raw.csv       涨停明细（含连板梯队）")
    print("  🆕 limit_down_raw.csv     跌停明细")
    print("  🆕 limit_break_raw.csv    炸板明细")
    print("  🆕 market_daily_raw.csv   市场宽度汇总（涨跌家数/A/D Ratio/赚钱效应得分）")
    print("  🆕 stock_basic_cache.csv  股票行业信息（题材聚类用）")
    print("\n⚠️  积分门槛说明（积分是永久门槛，不消耗不扣减）:")
    print("     limit_list_d : 需 5000 积分才可调取（不足5000则无法使用此接口）")
    print("     daily 全量   : 仅需 120 积分，注册填资料即可达到，无每日总量限制")
    print("="*60 + "\n")

    return summary


# ─────────────────────────────────────────────────────────────
#  命 令 行 入 口
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        command = sys.argv[1].lower()
        if command == "archive":
            keep_days = int(sys.argv[2]) if len(sys.argv) > 2 else KEEP_DAYS
            archive_old_data(keep_days)
        elif command == "check":
            check_data_quality()
        elif command == "clean":
            years = int(sys.argv[2]) if len(sys.argv) > 2 else 3
            clean_old_archives(years)
        elif command == "full":
            run_daily()
            archive_old_data()
        elif command == "sentiment":
            # 单独采集情绪数据（积分不足时的降级方案）
            pro = init()
            today = get_today()
            end_date   = today.strftime("%Y%m%d")
            start_date = (today - timedelta(days=7)).strftime("%Y%m%d")
            collect_limit_data(pro, start_date, end_date)
        elif command == "breadth":
            # 单独采集市场宽度数据
            pro = init()
            today = get_today()
            end_date   = today.strftime("%Y%m%d")
            start_date = (today - timedelta(days=7)).strftime("%Y%m%d")
            collect_market_breadth(pro, start_date, end_date)
        else:
            print(f"❌ 未知命令: {command}")
            print("可用命令: archive / check / clean / full / sentiment / breadth")
    else:
        run_daily()
