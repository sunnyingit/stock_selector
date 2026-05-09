"""
整合获取单只股票的新闻、资金流向和财务报表，异步并发执行，返回 JSON。

用法:
    import asyncio
    from stock.fetch_all import fetch_stock_full_info

    result = asyncio.run(fetch_stock_full_info("600519.SH", stock_name="贵州茅台"))
"""

import asyncio
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

try:
    from stock.news import get_stock_news_rss
    from stock.money_flow import get_stock_moneyflow_analysis
    from stock.financial import get_complete_financial_report
except ModuleNotFoundError:
    import sys, os
    sys.path.insert(0, os.path.dirname(__file__))
    from news import get_stock_news_rss
    from money_flow import get_stock_moneyflow_analysis
    from financial import get_complete_financial_report


def _plain_code(ts_code: str) -> str:
    """从 '600519.SH' 提取 '600519'"""
    return ts_code.split(".")[0]


async def fetch_stock_full_info(
    ts_code: str,
    stock_name: str | None = None,
    news_max: int = 10,
    executor: ThreadPoolExecutor | None = None,
) -> dict:
    """
    异步并发获取指定股票的新闻、资金流向和财务报表。

    :param ts_code:    tushare 格式股票代码，如 '600519.SH'
    :param stock_name: 股票名称（用于新闻搜索），如 '贵州茅台'；为 None 时只用代码搜索
    :param news_max:   最多获取新闻条数
    :param executor:   可选的线程池，None 时使用默认池
    :return: 包含 news / money_flow / financial 三部分的 JSON 字典
    """
    loop = asyncio.get_event_loop()
    plain = _plain_code(ts_code)

    def fetch_news():
        return get_stock_news_rss(plain, stock_name, max_results=news_max)

    def fetch_money_flow():
        return get_stock_moneyflow_analysis(ts_code, save_json=False, print_report=False)

    def fetch_financial():
        return get_complete_financial_report(ts_code, use_cache=True, cache_days=7, save_to_disk=False)

    news_fut = loop.run_in_executor(executor, fetch_news)
    mf_fut = loop.run_in_executor(executor, fetch_money_flow)
    fin_fut = loop.run_in_executor(executor, fetch_financial)

    news_result, mf_result, fin_result = await asyncio.gather(
        news_fut, mf_fut, fin_fut, return_exceptions=True
    )

    def safe(val, label):
        if isinstance(val, Exception):
            return {"error": str(val), "source": label}
        return val

    return {
        "ts_code": ts_code,
        "stock_name": stock_name,
        "fetch_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "news": safe(news_result, "news"),
        "money_flow": safe(mf_result, "money_flow"),
        "financial": safe(fin_result, "financial"),
    }


if __name__ == "__main__":
    import json

    result = asyncio.run(fetch_stock_full_info("600519.SH", stock_name="贵州茅台"))
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
