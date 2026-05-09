# 股票智能选股Skill

基于量化指标的多策略股票筛选工具，支持A股、港股、美股市场。

## 快速开始

### 1. 安装依赖

```bash
pip install pandas numpy scipy yfinance --break-system-packages
```

### 2. 基础使用

扫描A股市场，查找V型反转机会：
```bash
cd /mnt/skills/user/stock-selector-skill
python scripts/stock_scanner.py --strategy all  --max-stocks  1000 --pool a_stock_top100

```

扫描美股科技股，查找强势突破：
```bash
python3 scripts/stock_scanner.py --pool us_tech --strategy breakout
```

### 3. 查看结果

结果会保存在两个位置：
- `/home/claude/stock_scan_results/` - 工作目录
- `/mnt/user-data/outputs/` - 可下载目录

## 支持的策略

### V型反转 (reversal)
- **目标**: 捕捉超跌反弹
- **适合**: 前期大跌、基本面改善的股票
- **条件**: 长期下跌 + 止跌信号 + 突破均线 + 放量 + 资金流入

### 强势突破 (breakout)
- **目标**: 捕捉趋势延续
- **适合**: 科技成长股、牛市强势股
- **条件**: 长期上涨 + 短期回调 + 突破新高 + 放量 + 资金流入 + 频繁创新高

### 回踩均线 (pullback)
- **目标**: 捕捉均线支撑买点
- **适合**: 稳健上涨股、蓝筹白马
- **条件**: 上升趋势 + 均线多头排列 + 回踩均线 + 缩量 + 反弹放量 + 资金流入

### 突破平台 (platform)
- **目标**: 捕捉横盘后突破
- **适合**: 牛市强势股、概念题材股
- **条件**: 前期上涨 + 横盘整理 + 突破平台 + 暴量 + 资金流入

## 支持的市场

| 股票池 | 代码 | 说明 |
|--------|------|------|
| A股TOP100 | `a_stock_top100` | 沪深市值前100 |
| 港股TOP50 | `hk_stock_top50` | 港股通标的前50 |
| 美股科技 | `us_tech` | 美股科技龙头20只 |

## 常用命令

### 查看策略说明
```bash
python3 scripts/explain_strategy.py reversal
python3 scripts/explain_strategy.py breakout
```

### 多市场扫描
```bash
python3 scripts/stock_scanner.py \
    --pool a_stock_top100,hk_stock_top50,us_tech \
    --strategy all
```

### 限制扫描数量（测试用）
```bash
python3 scripts/stock_scanner.py \
    --pool a_stock_top100 \
    --strategy reversal \
    --max-stocks 30
```

### 调整数据周期
```bash
python3 scripts/stock_scanner.py \
    --pool us_tech \
    --strategy breakout \
    --period 3mo  # 3个月/6个月(6mo)/1年(1y)
```

## 输出说明

CSV结果包含以下列：

- **symbol**: 股票代码
- **strategy**: 触发的策略
- **signal_price**: 信号价格
- **latest_price**: 最新价格
- **stop_loss**: 建议止损价
- **take_profit**: 建议止盈价
- **signal_strength**: 信号强度(0-1)
- **conditions_detail**: 条件详情(JSON)

## 参数调优

查看详细的参数说明和调优建议：
```bash
view references/parameter_tuning.md
```

常见调整：
- **更激进**: 降低阈值，减少确认天数
- **更保守**: 提高阈值，增加确认天数

## 目录结构

```
stock-selector-skill/
├── SKILL.md                    # Skill配置文件
├── README.md                   # 本文件
├── scripts/
│   ├── stock_scanner.py        # 主扫描脚本
│   └── explain_strategy.py     # 策略说明脚本
└── references/
    └── parameter_tuning.md     # 参数调优指南
```

## 使用示例

### 示例1: 每日选股例行
```bash
# 早盘扫描A股
python3 scripts/stock_scanner.py --pool a_stock_top100 --strategy all

# 查看结果并分析条件详情
# 结果在 /mnt/user-data/outputs/
```

### 示例2: 周末复盘
```bash
# 扫描全市场
python3 scripts/stock_scanner.py \
    --pool a_stock_top100,hk_stock_top50,us_tech \
    --strategy all \
    --period 1y  # 看更长周期

# 结合基本面筛选优质标的
```

### 示例3: 策略研究
```bash
# 了解策略逻辑
python3 scripts/explain_strategy.py reversal

# 调整参数测试
# 编辑 scripts/stock_scanner.py 中的参数

# 重新扫描验证
python3 scripts/stock_scanner.py --pool a_stock_top100 --strategy reversal
```

## 注意事项

⚠️ **重要提示**：
1. 本工具仅供参考，不构成投资建议
2. 需结合基本面、市场环境综合判断
3. 严格执行止损止盈纪律
4. 注意分散投资，控制仓位
5. 市场有风险，投资需谨慎

## 故障排查

### 问题1: ModuleNotFoundError
```bash
# 重新安装依赖
pip install pandas numpy scipy yfinance --break-system-packages
```

### 问题2: 数据下载失败
- 检查网络连接
- 减少`--max-stocks`数量
- 某些股票代码可能已退市

### 问题3: 没有找到信号
- 参数可能过于严格
- 尝试更宽松的设置
- 查看`references/parameter_tuning.md`

## 扩展功能

可基于现有框架扩展：
- [ ] 回测系统（评估历史准确率）
- [ ] 实时监控（定时扫描+通知）
- [ ] 自定义策略（添加新筛选逻辑）
- [ ] 可视化图表（K线+指标图）
- [ ] 基本面集成（财务数据筛选）

## 更新日志

### v1.1.0 (2024-02-04)
- ✅ 新增回踩均线策略
- ✅ 新增突破平台策略
- ✅ 完善策略说明文档
- ✅ 统一所有策略的debug输出格式

### v1.0.0 (2024-02-04)
- ✅ 初始版本
- ✅ 支持V型反转策略
- ✅ 支持强势突破策略
- ✅ 支持A股/港股/美股
- ✅ 统一debug输出格式
- ✅ 完整参数说明文档
