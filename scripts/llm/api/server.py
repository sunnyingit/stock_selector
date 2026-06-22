"""
股票看板 + AI 资金流分析一体化服务

启动:
    python scripts/llm/api/server.py

访问:
    http://localhost:8080/               → report_dashboard.html 看板
    http://localhost:8080/ai             → ai.html 诊断页
    http://localhost:8080/api/moneyflow?q=宁德时代
    http://localhost:8080/api/moneyflow?q=300750
    http://localhost:8080/api/moneyflow?q=300750.SZ
    POST /api/moneyflow  {"q": "600519.SH"}
"""

import glob
import json
import os
import re
import sys
import time
from flask import Flask, jsonify, request, send_file, send_from_directory

# ── 路径：scripts/llm/api/ → scripts/ ────────────────────────────────────────
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from llm.stock.money_flow_analysis import RESULTS_DIR, analyze_moneyflow_ai          # noqa: E402
from llm.stock.financial_analysis import RESULTS_DIR as FIN_RESULTS_DIR, analyze_financial_ai  # noqa: E402
from llm.stock.news_analysis import RESULTS_DIR as NEWS_RESULTS_DIR, analyze_news_ai           # noqa: E402
from llm.stock.industry_analysis import RESULTS_DIR as IND_RESULTS_DIR, analyze_industry_ai    # noqa: E402
from llm.stock.base_analysis import RESULTS_DIR as BASE_RESULTS_DIR, analyze_company_fundamental  # noqa: E402
from llm.stock.us_tracker import RESULTS_DIR as US_RESULTS_DIR, analyze_us_mapping_ai           # noqa: E402
from llm.dapan.diting import RESULTS_DIR as DAPAN_RESULTS_DIR, CONTEXT_DIR, analyze_dapan       # noqa: E402
from llm.dapan.etf import RESULTS_DIR as ETF_RESULTS_DIR, analyze_etf                            # noqa: E402

_STOCK_LIST_PATH = os.path.join(_SCRIPTS_DIR, "stock_picker", "a_stock_list_basic.json")
_APP_DIR = os.path.join(_SCRIPTS_DIR, "app")

# 缓存股票列表（进程级别，避免每次请求都读文件）
_stock_map: dict[str, str] = {}   # stock_name / stock_code → ts_code
_name_map:  dict[str, str] = {}   # ts_code → stock_name


def _load_stock_map() -> None:
    global _stock_map, _name_map
    if _stock_map or not os.path.exists(_STOCK_LIST_PATH):
        return
    with open(_STOCK_LIST_PATH, "r", encoding="utf-8") as f:
        stocks = json.load(f)
    for s in stocks:
        ts = s.get("ts_code", "")
        name = s.get("stock_name", "")
        if name:
            _stock_map[name] = ts
            if ts:
                _name_map[ts] = name
        if s.get("stock_code"):
            _stock_map[s["stock_code"]] = ts


def _resolve(query: str) -> str | None:
    """将股票名称 / 6位代码 / ts_code 统一转为 ts_code，找不到返回 None"""
    query = query.strip()

    # 已经是标准 ts_code：600519.SH / 000001.SZ
    if re.fullmatch(r"\d{6}\.[A-Z]{2}", query):
        return query

    # 6 位纯数字代码 → 判断交易所
    if re.fullmatch(r"\d{6}", query):
        if query[:2] in ("60", "68"):
            return f"{query}.SH"
        return f"{query}.SZ"

    # 名称 / 简称 → 查本地股票列表
    _load_stock_map()
    return _stock_map.get(query)


def _latest_cache(ts_code: str) -> tuple[dict, str, float] | None:
    """读取该股票最新的本地缓存分析文件，返回 (ai_analysis, cache_file_name, age_seconds)"""
    code = ts_code.replace(".", "")
    files = sorted(
        glob.glob(os.path.join(RESULTS_DIR, f"{code}_ai_moneyflow_*.json")),
        reverse=True,
    )
    if not files:
        return None
    filepath = files[0]
    age = time.time() - os.path.getmtime(filepath)
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    ai_result = data.get("ai_analysis", data)
    return ai_result, os.path.basename(filepath), age


# ── Flask app ─────────────────────────────────────────────────────────────────
app = Flask(__name__)


@app.after_request
def _cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


# ── 页面路由 ──────────────────────────────────────────────────────────────────

@app.route("/", methods=["GET"])
def dashboard():
    """主看板页面"""
    return send_file(os.path.join(_APP_DIR, "report_dashboard.html"))


@app.route("/ai", methods=["GET"])
def ai_page():
    """AI 诊断页面"""
    return send_file(os.path.join(_APP_DIR, "ai.html"))


@app.route("/<path:filename>", methods=["GET"])
def static_files(filename):
    """
    通用静态文件路由，从 scripts/ 根目录提供文件。
    report_dashboard.html 中的相对路径 ../stock_picker/verify_reports/
    在浏览器解析为 /stock_picker/verify_reports/，由此路由处理。
    """
    return send_from_directory(_SCRIPTS_DIR, filename)


# ── API 路由 ──────────────────────────────────────────────────────────────────

@app.route("/api/moneyflow", methods=["GET", "POST"])
def moneyflow():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        query = body.get("q") or body.get("code") or body.get("name", "")
    else:
        query = request.args.get("q") or request.args.get("code") or request.args.get("name", "")

    query = (query or "").strip()
    if not query:
        return jsonify({"error": "缺少参数，请传入 q=股票名称或代码"}), 400

    ts_code = _resolve(query)
    if not ts_code:
        return jsonify({"error": f"未找到股票: {query}"}), 404

    # 优先返回 6 小时内的缓存
    cache = _latest_cache(ts_code)
    if cache:
        ai_result, cache_file, age = cache
        if age < _FLOW_CACHE_TTL:
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "data": ai_result,
            })

    try:
        result = analyze_moneyflow_ai(ts_code)
        return jsonify({
            "status": "ok",
            "source": "live",
            "ts_code": ts_code,
            "data": result,
        })
    except Exception as exc:
        if cache:
            ai_result, cache_file, age = cache
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "live_error": str(exc),
                "data": ai_result,
            })
        return jsonify({
            "status": "error",
            "ts_code": ts_code,
            "error": str(exc),
        }), 500


@app.route("/api/moneyflow/cache", methods=["GET"])
def list_cache():
    """列出所有已缓存的分析文件"""
    query = (request.args.get("q") or request.args.get("code") or "").strip()
    if query:
        ts_code = _resolve(query)
        pattern = os.path.join(RESULTS_DIR, f"{ts_code.replace('.','')}_ai_moneyflow_*.json") if ts_code else None
    else:
        pattern = os.path.join(RESULTS_DIR, "*_ai_moneyflow_*.json")

    files = sorted(glob.glob(pattern or ""), reverse=True) if pattern else []
    items = []
    for f in files:
        name = os.path.basename(f)
        m = re.match(r"(.+)_ai_moneyflow_(\d{8}_\d{6})\.json", name)
        items.append({
            "file": name,
            "code": m.group(1) if m else name,
            "time": m.group(2) if m else "",
        })
    return jsonify({"count": len(items), "files": items})


_FLOW_CACHE_TTL = 6 * 3600  # 资金流缓存有效期：6小时
_FIN_CACHE_TTL  = 6 * 3600  # 财务分析缓存有效期：6小时


def _latest_financial_cache(ts_code: str) -> tuple[dict, str, float] | None:
    """返回 (ai_analysis, filename, age_seconds)，文件不存在时返回 None。"""
    code = ts_code.replace(".", "")
    files = sorted(
        glob.glob(os.path.join(FIN_RESULTS_DIR, f"{code}_ai_financial_*.json")),
        reverse=True,
    )
    if not files:
        return None
    filepath = files[0]
    age = time.time() - os.path.getmtime(filepath)
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("ai_analysis", data), os.path.basename(filepath), age


@app.route("/api/financial", methods=["GET", "POST"])
def financial():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        query = body.get("q") or body.get("code") or body.get("name", "")
        price = body.get("price") or body.get("current_price")
    else:
        query = request.args.get("q") or request.args.get("code") or request.args.get("name", "")
        price = request.args.get("price") or request.args.get("current_price")

    query = (query or "").strip()
    if not query:
        return jsonify({"error": "缺少参数，请传入 q=股票名称或代码"}), 400

    ts_code = _resolve(query)
    if not ts_code:
        return jsonify({"error": f"未找到股票: {query}"}), 404

    current_price = float(price) if price else None

    # 优先返回 6 小时内的缓存
    cache = _latest_financial_cache(ts_code)
    if cache:
        cached_result, cache_file, age = cache
        if age < _FIN_CACHE_TTL:
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "data": cached_result,
            })

    # 缓存过期或不存在，调用实时分析
    try:
        result = analyze_financial_ai(ts_code, current_price=current_price, print_report=False)
        return jsonify({
            "status": "ok",
            "source": "live",
            "ts_code": ts_code,
            "data": result,
        })
    except Exception as exc:
        # 实时调用失败，降级到任意旧缓存
        if cache:
            cached_result, cache_file, age = cache
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "live_error": str(exc),
                "data": cached_result,
            })
        return jsonify({
            "status": "error",
            "ts_code": ts_code,
            "error": str(exc),
        }), 500


_NEWS_CACHE_TTL = 1 * 3600  # 新闻分析缓存有效期：1小时


def _latest_news_cache(ts_code: str, stock_name: str) -> tuple[dict, str, float] | None:
    """返回 (ai_analysis, filename, age_seconds)，文件不存在时返回 None。"""
    code = ts_code.replace(".", "") if ts_code else stock_name
    files = sorted(
        glob.glob(os.path.join(NEWS_RESULTS_DIR, f"{code}_news_analysis_*.json")),
        reverse=True,
    )
    if not files:
        return None
    filepath = files[0]
    age = time.time() - os.path.getmtime(filepath)
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("ai_analysis", data), os.path.basename(filepath), age


@app.route("/api/news", methods=["GET", "POST"])
def news():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        query = body.get("q") or body.get("code") or body.get("name", "")
    else:
        query = request.args.get("q") or request.args.get("code") or request.args.get("name", "")

    query = (query or "").strip()
    if not query:
        return jsonify({"error": "缺少参数，请传入 q=股票名称或代码"}), 400

    ts_code = _resolve(query)
    if not ts_code:
        return jsonify({"error": f"未找到股票: {query}"}), 404

    _load_stock_map()
    stock_name = _name_map.get(ts_code) or ts_code.split(".")[0]

    # 优先返回 5 分钟内的缓存
    cache = _latest_news_cache(ts_code, stock_name)
    if cache:
        cached_result, cache_file, age = cache
        if age < _NEWS_CACHE_TTL:
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "stock_name": stock_name,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "data": cached_result,
            })

    # 缓存过期或不存在，调用实时分析
    try:
        result = analyze_news_ai(ts_code=ts_code, stock_name=stock_name)
        return jsonify({
            "status": "ok",
            "source": "live",
            "ts_code": ts_code,
            "stock_name": stock_name,
            "data": result,
        })
    except Exception as exc:
        # 实时调用失败，降级到任意旧缓存
        if cache:
            cached_result, cache_file, age = cache
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "stock_name": stock_name,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "live_error": str(exc),
                "data": cached_result,
            })
        return jsonify({
            "status": "error",
            "ts_code": ts_code,
            "error": str(exc),
        }), 500


_IND_CACHE_TTL = 6 * 3600  # 行业分析缓存有效期：6小时


def _latest_industry_cache(ts_code: str) -> tuple[dict, str, float] | None:
    """返回 (ai_analysis, filename, age_seconds)，文件不存在时返回 None。"""
    code = ts_code.replace(".", "")
    files = sorted(
        glob.glob(os.path.join(IND_RESULTS_DIR, f"{code}_industry_*.json")),
        reverse=True,
    )
    if not files:
        return None
    filepath = files[0]
    age = time.time() - os.path.getmtime(filepath)
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("ai_analysis", data), os.path.basename(filepath), age


@app.route("/api/industry", methods=["GET", "POST"])
def industry():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        query = body.get("q") or body.get("code") or body.get("name", "")
        price = body.get("price") or body.get("current_price")
    else:
        query = request.args.get("q") or request.args.get("code") or request.args.get("name", "")
        price = request.args.get("price") or request.args.get("current_price")

    query = (query or "").strip()
    if not query:
        return jsonify({"error": "缺少参数，请传入 q=股票名称或代码"}), 400

    ts_code = _resolve(query)
    if not ts_code:
        return jsonify({"error": f"未找到股票: {query}"}), 404

    current_price = float(price) if price else None

    # 优先返回 1 小时内的缓存
    cache = _latest_industry_cache(ts_code)
    if cache:
        cached_result, cache_file, age = cache
        if age < _IND_CACHE_TTL:
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "data": cached_result,
            })

    # 缓存过期或不存在，调用实时分析
    try:
        result = analyze_industry_ai(ts_code, current_price=current_price)
        return jsonify({
            "status": "ok",
            "source": "live",
            "ts_code": ts_code,
            "data": result,
        })
    except Exception as exc:
        # 实时调用失败，降级到任意旧缓存
        if cache:
            cached_result, cache_file, age = cache
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "live_error": str(exc),
                "data": cached_result,
            })
        return jsonify({
            "status": "error",
            "ts_code": ts_code,
            "error": str(exc),
        }), 500


_FUND_CACHE_TTL = 6 * 3600  # 基本面缓存有效期：6小时


def _latest_base_cache(ts_code: str) -> tuple[dict, str, float] | None:
    """返回 (result_dict, filename, age_seconds)，文件不存在时返回 None。"""
    code = ts_code.replace(".", "")
    files = sorted(
        glob.glob(os.path.join(BASE_RESULTS_DIR, f"{code}_fundamental_*.json")),
        reverse=True,
    )
    if not files:
        return None
    filepath = files[0]
    age = time.time() - os.path.getmtime(filepath)
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    result = {
        "stock_info": data.get("stock_info") or {"ts_code": ts_code},
        "comprehensive_data": data.get("comprehensive_data", {}),
        "valuation_metrics": data.get("valuation_metrics", {}),
        "ai_analysis": data.get("ai_analysis", data),
    }
    return result, os.path.basename(filepath), age


@app.route("/api/fundamental", methods=["GET", "POST"])
def fundamental():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        query = body.get("q") or body.get("code") or body.get("name", "")
    else:
        query = request.args.get("q") or request.args.get("code") or request.args.get("name", "")

    query = (query or "").strip()
    if not query:
        return jsonify({"error": "缺少参数，请传入 q=股票名称或代码"}), 400

    ts_code = _resolve(query)
    if not ts_code:
        return jsonify({"error": f"未找到股票: {query}"}), 404

    # 优先返回 2 小时内的缓存，避免重复调用 LLM
    cache = _latest_base_cache(ts_code)
    if cache:
        cached_result, cache_file, age = cache
        if age < _FUND_CACHE_TTL:
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "data": cached_result,
            })

    # 缓存过期或不存在，调用实时分析
    try:
        result = analyze_company_fundamental(ts_code)
        return jsonify({
            "status": "ok",
            "source": "live",
            "ts_code": ts_code,
            "data": result,
        })
    except Exception as exc:
        # 实时调用失败，降级到任意版本的缓存（即使已过期）
        if cache:
            cached_result, cache_file, age = cache
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "live_error": str(exc),
                "data": cached_result,
            })
        return jsonify({
            "status": "error",
            "ts_code": ts_code,
            "error": str(exc),
        }), 500


_US_CACHE_TTL = 1 * 3600  # 美股跟踪缓存有效期：1小时


def _latest_us_cache(ts_code: str) -> tuple[dict, str, float] | None:
    """返回 (ai_analysis, filename, age_seconds)，文件不存在时返回 None。"""
    code = ts_code.replace(".", "")
    files = sorted(
        glob.glob(os.path.join(US_RESULTS_DIR, f"{code}_us_tracker_*.json")),
        reverse=True,
    )
    if not files:
        return None
    filepath = files[0]
    age = time.time() - os.path.getmtime(filepath)
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("ai_analysis", data), os.path.basename(filepath), age


@app.route("/api/ustracker", methods=["GET", "POST"])
def ustracker():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        query = body.get("q") or body.get("code") or body.get("name", "")
        price = body.get("price") or body.get("current_price")
    else:
        query = request.args.get("q") or request.args.get("code") or request.args.get("name", "")
        price = request.args.get("price") or request.args.get("current_price")

    query = (query or "").strip()
    if not query:
        return jsonify({"error": "缺少参数，请传入 q=股票名称或代码"}), 400

    ts_code = _resolve(query)
    if not ts_code:
        return jsonify({"error": f"未找到股票: {query}"}), 404

    current_price = float(price) if price else None

    # 优先返回 1 小时内的缓存
    cache = _latest_us_cache(ts_code)
    if cache:
        cached_result, cache_file, age = cache
        if age < _US_CACHE_TTL:
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "data": cached_result,
            })

    # 缓存过期或不存在，调用实时分析
    try:
        result = analyze_us_mapping_ai(ts_code, current_price=current_price)
        return jsonify({
            "status": "ok",
            "source": "live",
            "ts_code": ts_code,
            "data": result,
        })
    except Exception as exc:
        # 实时调用失败，降级到任意旧缓存
        if cache:
            cached_result, cache_file, age = cache
            return jsonify({
                "status": "cached",
                "source": "cache",
                "ts_code": ts_code,
                "cache_file": cache_file,
                "cache_age_seconds": int(age),
                "live_error": str(exc),
                "data": cached_result,
            })
        return jsonify({
            "status": "error",
            "ts_code": ts_code,
            "error": str(exc),
        }), 500


_DAPAN_CACHE_TTL = 6 * 3600  # 大盘分析缓存有效期：6小时


def _latest_dapan_cache(trade_date: str | None) -> tuple[dict, str, float] | None:
    """返回 (result_dict, filename, age_seconds)，文件不存在时返回 None。"""
    if trade_date:
        pattern = os.path.join(DAPAN_RESULTS_DIR, f"dapan_{trade_date}_*.json")
    else:
        pattern = os.path.join(DAPAN_RESULTS_DIR, "dapan_*.json")
    files = sorted(glob.glob(pattern), reverse=True)
    if not files:
        return None
    filepath = files[0]
    cache_mtime = os.path.getmtime(filepath)
    age = time.time() - cache_mtime

    # 源数据 context_*.json 比分析缓存更新时，让缓存失效，强制重新分析
    ctx_files = sorted(glob.glob(os.path.join(CONTEXT_DIR, "context_*.json")), reverse=True)
    if ctx_files and os.path.getmtime(ctx_files[0]) > cache_mtime:
        return None

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data, os.path.basename(filepath), age


@app.route("/api/dapan", methods=["GET", "POST"])
def dapan():
    """
    大盘资金分析接口。

    GET  /api/dapan                   → 分析最新 context 文件
    GET  /api/dapan?date=20260619     → 分析指定日期
    GET  /api/dapan?force=1           → 强制重新分析（忽略缓存）
    """
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        trade_date = body.get("date") or body.get("trade_date")
        force      = bool(body.get("force", False))
    else:
        trade_date = request.args.get("date") or request.args.get("trade_date")
        force      = request.args.get("force", "0") not in ("0", "", "false", "False")

    trade_date = (trade_date or "").strip() or None

    # 未指定日期时：自动确保最新交易日数据（陈旧则后台采集），无需手动跑脚本
    if not trade_date:
        try:
            from llm.dapan.diting import ensure_fresh_context  # noqa: E402
            ensure_fresh_context()
        except Exception as exc:
            print(f"[/api/dapan] 自动采集失败（用现有数据）: {exc}")

    # 检查 context 文件是否存在
    if trade_date:
        ctx_path = os.path.join(CONTEXT_DIR, f"context_{trade_date}.json")
        if not os.path.exists(ctx_path):
            return jsonify({
                "status": "error",
                "error": f"context 文件不存在: context_{trade_date}.json",
            }), 404
    else:
        import glob as _glob
        ctx_files = sorted(_glob.glob(os.path.join(CONTEXT_DIR, "context_*.json")), reverse=True)
        if not ctx_files:
            return jsonify({
                "status": "error",
                "error": "数据采集失败，未生成 context 文件，请检查 tushare token/网络",
            }), 404

    # 优先返回缓存
    if not force:
        cache = _latest_dapan_cache(trade_date)
        if cache:
            data, cache_file, age = cache
            if age < _DAPAN_CACHE_TTL:
                return jsonify({
                    "status":             "cached",
                    "source":             "cache",
                    "trade_date":         data.get("trade_date"),
                    "cache_file":         cache_file,
                    "cache_age_seconds":  int(age),
                    "data":               data,
                })

    # 调用实时分析
    try:
        result = analyze_dapan(trade_date)
        return jsonify({
            "status":     "ok",
            "source":     "live",
            "trade_date": result["trade_date"],
            "data":       result,
        })
    except Exception as exc:
        cache = _latest_dapan_cache(trade_date)
        if cache:
            data, cache_file, age = cache
            return jsonify({
                "status":            "cached",
                "source":            "cache",
                "trade_date":        data.get("trade_date"),
                "cache_file":        cache_file,
                "cache_age_seconds": int(age),
                "live_error":        str(exc),
                "data":              data,
            })
        return jsonify({
            "status": "error",
            "error":  str(exc),
        }), 500


_ETF_CACHE_TTL = 6 * 3600  # ETF分析缓存有效期：6小时


_PLATES_FILE = os.path.join(_SCRIPTS_DIR, "dapan", "capital_raw_data", "plates_data.json")


def _latest_etf_cache() -> tuple[dict, str, float] | None:
    files = sorted(glob.glob(os.path.join(ETF_RESULTS_DIR, "etf_*.json")), reverse=True)
    files = [f for f in files if "combined" not in os.path.basename(f)]
    if not files:
        return None
    filepath = files[0]
    age = time.time() - os.path.getmtime(filepath)

    # 如果源数据 plates_data.json 比分析缓存更新，让缓存失效，强制重新分析
    if os.path.exists(_PLATES_FILE):
        plates_mtime = os.path.getmtime(_PLATES_FILE)
        cache_mtime  = os.path.getmtime(filepath)
        if plates_mtime > cache_mtime:
            return None

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data, os.path.basename(filepath), age


@app.route("/api/dapan/etf", methods=["GET", "POST"])
def dapan_etf():
    """
    ETF板块走势分析接口。
    GET  /api/dapan/etf          → 分析最新数据（6h 内命中缓存）
    GET  /api/dapan/etf?force=1  → 强制重新分析
    """
    force = request.args.get("force", "0") not in ("0", "", "false", "False")
    if request.method == "POST":
        body  = request.get_json(silent=True) or {}
        force = bool(body.get("force", force))

    # 自动确保最新交易日数据（陈旧则采集），无需手动跑脚本
    try:
        from llm.dapan.etf import ensure_fresh_plates  # noqa: E402
        ensure_fresh_plates()
    except Exception as exc:
        print(f"[/api/dapan/etf] 自动采集失败（用现有数据）: {exc}")

    if not force:
        cache = _latest_etf_cache()
        if cache:
            data, cache_file, age = cache
            if age < _ETF_CACHE_TTL:
                return jsonify({
                    "status":            "cached",
                    "source":            "cache",
                    "trade_date":        data.get("trade_date"),
                    "cache_file":        cache_file,
                    "cache_age_seconds": int(age),
                    "data":              data,
                })

    try:
        result = analyze_etf()
        return jsonify({
            "status":     "ok",
            "source":     "live",
            "trade_date": result["trade_date"],
            "data":       result,
        })
    except Exception as exc:
        cache = _latest_etf_cache()
        if cache:
            data, cache_file, age = cache
            return jsonify({
                "status":            "cached",
                "source":            "cache",
                "trade_date":        data.get("trade_date"),
                "cache_file":        cache_file,
                "cache_age_seconds": int(age),
                "live_error":        str(exc),
                "data":              data,
            })
        return jsonify({"status": "error", "error": str(exc)}), 500


_CHAT_SYSTEM = """你是一位专业的A股投资顾问，擅长个股分析、板块研判、大盘趋势、投资策略与风险管理。
回答要点：
- 专业、客观、有数据支撑，不夸大不承诺收益
- 涉及个股时分析基本面/技术面/资金面，给出逻辑而非简单买卖指令
- 结构清晰，重点突出，适当使用分点
- 必要时提示风险，强调投资决策需独立判断
- 不构成投资建议，仅供参考"""


@app.route("/api/chat", methods=["POST", "GET"])
def chat_api():
    """通用 AI 投顾对话接口。"""
    from llm.model.deepseek import chat as _chat  # noqa: E402

    if request.method == "POST":
        body   = request.get_json(silent=True) or {}
        prompt = body.get("q") or body.get("prompt") or body.get("message", "")
    else:
        prompt = request.args.get("q") or request.args.get("prompt") or request.args.get("message", "")

    prompt = (prompt or "").strip()
    if not prompt:
        return jsonify({"status": "error", "error": "请输入咨询内容"}), 400

    try:
        answer = _chat(prompt, system=_CHAT_SYSTEM)
        return jsonify({"status": "ok", "answer": answer})
    except Exception as exc:
        return jsonify({"status": "error", "error": str(exc)}), 500


@app.route("/api/chat/stream", methods=["GET", "POST"])
def chat_stream_api():
    """流式 AI 投顾对话（SSE）。前端用 EventSource / fetch reader 消费。"""
    from llm.model.deepseek import chat_stream_iter  # noqa: E402
    from flask import Response

    if request.method == "POST":
        body   = request.get_json(silent=True) or {}
        prompt = body.get("q") or body.get("prompt") or body.get("message", "")
    else:
        prompt = request.args.get("q") or request.args.get("prompt") or request.args.get("message", "")

    prompt = (prompt or "").strip()
    if not prompt:
        return jsonify({"status": "error", "error": "请输入咨询内容"}), 400

    def _gen():
        try:
            for piece in chat_stream_iter(prompt, system=_CHAT_SYSTEM):
                yield f"data: {json.dumps({'delta': piece}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

    return Response(_gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    print("✅ 股票看板服务启动中...")
    print(f"   看板页面:   http://localhost:8080/")
    print(f"   AI 诊断:    http://localhost:8080/ai")
    print(f"   资金流接口: http://localhost:8080/api/moneyflow?q=宁德时代")
    print(f"   财务分析:   http://localhost:8080/api/financial?q=宁德时代")
    print(f"   新闻分析:   http://localhost:8080/api/news?q=宁德时代")
    print(f"   行业分析:   http://localhost:8080/api/industry?q=宁德时代")
    print(f"   公司基本面: http://localhost:8080/api/fundamental?q=宁德时代")
    print(f"   美股跟踪:   http://localhost:8080/api/ustracker?q=宁德时代")
    print(f"   大盘分析:   http://localhost:8080/api/dapan")
    print(f"   ETF板块:    http://localhost:8080/api/dapan/etf")
    print(f"   大盘分析:   http://localhost:8080/api/dapan?date=20260619")
    print(f"   缓存目录:   {RESULTS_DIR}")
    # threaded=True：允许并发处理请求，避免首页多个接口同时请求时被排队阻塞
    app.run(host="0.0.0.0", port=8080, debug=False, threaded=True)
