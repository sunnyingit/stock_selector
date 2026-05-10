# 安装与启动教程

## 环境要求

| 项目 | 要求 |
|------|------|
| Python | 3.10 及以上（推荐 3.12 / 3.13） |
| 操作系统 | macOS / Linux / Windows |
| 网络 | 需能访问 tushare.pro 和 api.deepseek.com |

---

## 第一步：克隆项目

```bash
git clone <your-repo-url> stock-selector-skill
cd stock-selector-skill
```

---

## 第二步：创建虚拟环境

推荐使用 `uv`（项目已内置 `.venv`）：

```bash
# 安装 uv（若未安装）
curl -Ls https://astral.sh/uv/install.sh | sh

# 创建虚拟环境
uv venv .venv --python 3.12

# 激活虚拟环境
# macOS / Linux
source .venv/bin/activate
# Windows
.venv\Scripts\activate
```

也可以使用标准 `venv`：

```bash
python3 -m venv .venv
source .venv/bin/activate   # macOS / Linux
```

---

## 第三步：安装依赖

```bash
pip install flask tushare openai pandas numpy scipy feedparser
```

各包用途说明：

| 包 | 用途 |
|----|------|
| `flask` | Web 服务器 |
| `tushare` | A 股行情、财务数据接口 |
| `openai` | DeepSeek API 客户端（兼容 OpenAI SDK） |
| `pandas` | 数据处理 |
| `numpy` / `scipy` | 量化计算 |
| `feedparser` | 新闻 RSS 抓取 |

---

## 第四步：配置 API Key

### 4.1 Tushare Token

前往 [tushare.pro](https://tushare.pro) 注册并获取 Token，然后填入以下文件：

```
scripts/stock_info/market.py      # 第 5 行
scripts/stock_info/financial.py   # 对应位置
scripts/stock_info/base.py        # 对应位置
```

将 `pro = ts.pro_api('YOUR_TOKEN')` 中的 token 替换为你自己的。

> 建议使用 5000 积分及以上账户，财务指标（ROE 等）需要 2000 积分接口权限。

### 4.2 DeepSeek API Key

前往 [platform.deepseek.com](https://platform.deepseek.com) 注册并获取 Key，然后：

**方式一：环境变量（推荐）**

```bash
export DEEPSEEK_API_KEY="sk-xxxxxxxxxxxxxxxx"
```

持久化（写入 `~/.zshrc` 或 `~/.bashrc`）：

```bash
echo 'export DEEPSEEK_API_KEY="sk-xxxxxxxxxxxxxxxx"' >> ~/.zshrc
source ~/.zshrc
```

**方式二：直接修改代码**

编辑 `scripts/llm/model/deepseek.py` 第 13 行，将默认 key 替换为你的。

---

## 第五步：启动服务

```bash
# 确保在项目根目录，且已激活虚拟环境
cd stock-selector-skill
source .venv/bin/activate

python scripts/llm/api/server.py
```

启动成功后终端显示：

```
✅ 股票看板服务启动中...
   看板页面:   http://localhost:8080/
   AI 诊断:    http://localhost:8080/ai
   资金流接口: http://localhost:8080/api/moneyflow?q=宁德时代
   ...
```

打开浏览器访问 **http://localhost:8080** 即可使用。

---

## 功能入口

| URL | 功能 |
|-----|------|
| `http://localhost:8080/` | 主看板（AI 诊断 + 每日扫描） |
| `http://localhost:8080/api/fundamental?q=宁德时代` | 公司基本面分析 |
| `http://localhost:8080/api/financial?q=贵州茅台` | 财务报表 AI 分析 |
| `http://localhost:8080/api/moneyflow?q=比亚迪` | 资金流向分析 |
| `http://localhost:8080/api/news?q=宁德时代` | 新闻舆情分析 |
| `http://localhost:8080/api/industry?q=300750` | 板块产业链分析 |
| `http://localhost:8080/api/ustracker?q=宁德时代` | 美股映射跟踪 |

股票输入支持：中文名称（`宁德时代`）、6 位代码（`300750`）、完整代码（`300750.SZ`）。

---

## 缓存说明

AI 分析结果自动缓存到本地，避免重复调用 LLM：

| 接口 | 缓存时长 | 缓存目录 |
|------|---------|---------|
| 基本面分析 | 2 小时 | `scripts/llm/stock/results/` |
| 财务报表分析 | 6 小时 | `scripts/llm/stock/financial_results/` |
| 新闻舆情 | 5 分钟 | `scripts/llm/stock/news_results/` |
| 板块产业链 | 1 小时 | `scripts/llm/stock/industry_results/` |
| 美股跟踪 | 1 小时 | `scripts/llm/stock/us_tracker_results/` |

---

## 常见问题

**Q: 启动报 `ModuleNotFoundError`**

确保在项目根目录执行，且虚拟环境已激活：
```bash
cd stock-selector-skill
source .venv/bin/activate
python scripts/llm/api/server.py
```

**Q: tushare 接口返回空数据**

非交易日或交易时间外部分接口返回空，属正常情况，系统会自动查找最近交易日数据。若持续为空，检查 Token 积分是否充足。

**Q: DeepSeek 接口超时**

AI 分析首次调用耗时 30~90 秒（LLM 推理），属正常情况。结果缓存后再次请求会立即返回。

**Q: 端口 8080 被占用**

修改 `scripts/llm/api/server.py` 最后一行的端口号：
```python
app.run(host="0.0.0.0", port=8081, debug=False)
```

---

## 目录结构

```
stock-selector-skill/
├── scripts/
│   ├── app/                    # 前端页面
│   │   └── report_dashboard.html
│   ├── llm/
│   │   ├── api/server.py       # Flask API 服务入口
│   │   ├── model/deepseek.py   # DeepSeek 客户端
│   │   └── stock/              # 各模块 AI 分析逻辑
│   ├── stock_info/             # Tushare 数据获取
│   └── stock_picker/           # 选股策略
├── .venv/                      # Python 虚拟环境
└── INSTALLATION.md             # 本文档
```
