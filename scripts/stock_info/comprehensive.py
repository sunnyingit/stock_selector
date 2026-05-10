"""
综合基本面数据获取（非财务维度）
使用 StockDataAnalyzer 获取市场和公司信息，并适配 base_analysis.py 期望的结构。
"""

import os
import sys

_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)

from stock_info.base import StockDataAnalyzer  # noqa: E402
from stock_info.financial import get_stock_basic_info  # noqa: E402

_analyzer = StockDataAnalyzer(cache_enabled=True, cache_age_hours=24)


def _df_to_records(df, n: int | None = None) -> list:
    """将 DataFrame 转为 records 列表，NaN 替换为空字符串。"""
    if df is None:
        return []
    if hasattr(df, "to_dict"):
        rows = df.head(n) if n else df
        return rows.fillna("").to_dict("records")
    if isinstance(df, list):
        return df[:n] if n else df
    return []


def get_stock_comprehensive_data(ts_code: str, save_to_disk: bool = False) -> dict | None:
    """
    获取股票综合数据，保留 StockDataAnalyzer 的全部返回字段。

    :param ts_code: 股票代码，如 '300750.SZ'
    :param save_to_disk: 保留参数，暂不使用
    :return: 结构化字典，或 None（获取失败时）
    """
    try:
        raw = _analyzer.get_stock_comprehensive_data(ts_code)
    except Exception as e:
        print(f"[综合数据] 获取失败: {e}")
        return None

    if not raw or raw.get("error"):
        return None

    # 优先用 financial 模块的 stock_basic（含 industry/market）
    try:
        basic = get_stock_basic_info(ts_code, use_cache=True)
    except Exception:
        basic = {}

    company_info = raw.get("company_info") or {}
    stock_info = {
        "ts_code": ts_code,
        "name": basic.get("name") or company_info.get("com_name") or company_info.get("name") or ts_code,
        "industry": basic.get("industry") or "未知",
        "market": basic.get("market") or "未知",
    }

    main_business = company_info.get("main_business") or company_info.get("introduction") or ""
    business_scope = company_info.get("business_scope") or ""

    # 全量保留市场行为数据
    daily_records = _df_to_records(raw.get("daily_data"))
    weekly_records = _df_to_records(raw.get("weekly_ma7"))
    shareholder_records = _df_to_records(raw.get("shareholder_trade"))

    return {
        "stock_info": stock_info,
        "data_time": raw.get("update_time"),
        "business": {
            "description": main_business or business_scope,
            "main_products": [],
            "business_lines": [],
            "business_model": "",
            "market_position": "",
            "regional_presence": [],
        },
        "technology": {
            "key_technologies": [],
            "patents": {},
            "rnd_headcount": None,
            "rnd_ratio_estimate": None,
            "tech_independence": "",
            "import_substitution": False,
        },
        "customers_orders": {
            "customer_structure": [],
            "key_customers": [],
            "order_visibility": "",
            "order_acquisition_mode": "",
            "contract_type": [],
        },
        "supply_chain": {
            "upstream": {},
            "key_suppliers": [],
            "production_bottleneck": "",
            "outsourcing": {},
        },
        "policy": {
            "alignment": "",
            "support_programs": [],
            "regulatory_risk": "",
        },
        "governance": {
            "controller": {},
            "pledge": {},
            "recent_shareholding_change": shareholder_records,
            "violations": [],
            "strategy_stability": "",
        },
        "esg": {
            "environmental": {},
            "social": {
                "employees": company_info.get("employees"),
            },
            "governance": {},
        },
        "market_behavior": {
            "latest_price": raw.get("latest_price"),
            "pct_chg":      raw.get("pct_chg"),
            "pre_close":    raw.get("pre_close"),
            "volume_ratio": raw.get("volume_ratio"),
            "total_mv":     raw.get("total_mv"),    # 万元
            "circ_mv":      raw.get("circ_mv"),     # 万元
            "pe_ttm":       raw.get("pe_ttm"),
            "pb":           raw.get("pb"),
            "daily_data":   daily_records,
            "weekly_ma7":   weekly_records,
            "shareholder_trade": shareholder_records,
        },
    }
