# 股票选股Skill - 快速使用指南

## 📦 安装

### 1. 解压skill包
```bash
cd /mnt/skills/user
tar -xzf stock-selector-skill.tar.gz
mv stock-selector-skill stock-selector
```

### 2. 安装依赖
```bash
pip install pandas numpy scipy yfinance --break-system-packages
```

## 🚀 快速开始

### 最简单的用法

扫描A股，查找V型反转机会：
```bash
cd /mnt/skills/user/stock-selector
python3 scripts/stock_scanner.py --pool a_stock_top100 --strategy reversal
```

### 常用命令

**1. 扫描美股科技股（强势突破）**
```bash
python3 scripts/stock_scanner.py --pool us_tech --strategy breakout
```

**2. 扫描港股（所有策略）**
```bash
python3 scripts/stock_scanner.py --pool hk_stock_top50 --strategy all
```

**3. 多市场扫描**
```bash
python3 scripts/stock_scanner.py \
    --pool a_stock_top100,hk_stock_top50,us_tech \
    --strategy all
```

**4. 限制扫描数量（快速测试）**
```bash
python3 scripts/stock_scanner.py \
    --pool a_stock_top100 \
    --strategy reversal \
    --max-stocks 20
```

## 📊 查看策略说明

```bash
# V型反转策略
python3 scripts/explain_strategy.py reversal

# 强势突破策略
python3 scripts/explain_strategy.py breakout
```

## 📁 结果文件位置

扫描结果会保存在两个地方：

1. **工作目录**: `/home/claude/stock_scan_results/`
2. **下载目录**: `/mnt/user-data/outputs/`

文件名格式: `{股票池}_{策略}_{日期}.csv`

例如: `a_stock_top100_reversal_20240204.csv`

## 📖 输出列说明

| 列名 | 说明 |
|------|------|
| symbol | 股票代码 |
| strategy | 触发的策略名称 |
| signal_price | 信号产生时的价格 |
| latest_price | 最新价格 |
| stop_loss | 建议止损价 |
| take_profit | 建议止盈价 |
| signal_strength | 信号强度 (0-1，越大越强) |
| conditions_detail | 各项条件详情 (JSON格式) |

## 🎯 四种策略对比

### V型反转 (reversal)
- **目标**: 抓底部反弹
- **特点**: 前期大跌，现在止跌企稳
- **风险**: 中等
- **持仓周期**: 5-15天
- **适合**: 超跌股、困境反转

### 强势突破 (breakout)
- **目标**: 捕捉趋势延续
- **特点**: 一直在涨，短暂休整后继续涨
- **风险**: 较低（顺势而为）
- **持仓周期**: 10-30天
- **适合**: 成长股、牛市强势股

### 回踩均线 (pullback)
- **目标**: 抓均线支撑买点
- **特点**: 上涨途中回踩均线后再启动
- **风险**: 低（趋势明确）
- **持仓周期**: 10-25天
- **适合**: 稳健股、蓝筹白马

### 突破平台 (platform)
- **目标**: 捕捉横盘后突破
- **特点**: 长时间整理后突然爆发
- **风险**: 中等（假突破风险）
- **持仓周期**: 15-40天
- **适合**: 强势股、题材股

## ⚙️ 参数调整

如需调整策略参数，查看详细文档：
```bash
view references/parameter_tuning.md
```

常见调整场景：
- **更激进**（选出更多股票）：降低各项阈值
- **更保守**（精选优质股）：提高各项阈值

## 🔍 实战案例

### 场景1: 每日早盘选股
```bash
# 扫描A股和港股
python3 scripts/stock_scanner.py \
    --pool a_stock_top100,hk_stock_top50 \
    --strategy all \
    --max-stocks 50

# 查看结果，结合基本面分析
```

### 场景2: 周末全市场复盘
```bash
# 全市场、全策略、长周期
python3 scripts/stock_scanner.py \
    --pool a_stock_top100,hk_stock_top50,us_tech \
    --strategy all \
    --period 1y
```

### 场景3: 专注美股科技股
```bash
# 只看强势突破
python3 scripts/explain_strategy.py breakout
python3 scripts/stock_scanner.py \
    --pool us_tech \
    --strategy breakout \
    --period 6mo
```

## ⚠️ 注意事项

1. **仅供参考**: 量化指标不保证成功
2. **结合基本面**: 需配合公司财务、行业分析
3. **执行纪律**: 严格遵守止损止盈
4. **分散投资**: 不要集中单一标的
5. **市场环境**: 关注大盘趋势和系统性风险

## 🐛 故障排查

**问题1: 找不到yfinance模块**
```bash
pip install yfinance --break-system-packages
```

**问题2: 没有找到任何股票**
- 参数可能过于严格
- 查看 `references/parameter_tuning.md` 调整参数
- 尝试更换策略或市场

**问题3: 下载数据失败**
- 检查网络连接
- 减少 `--max-stocks` 数量
- 某些股票可能已退市或暂停交易

## 📚 更多文档

- **完整说明**: `view SKILL.md`
- **参数调优**: `view references/parameter_tuning.md`
- **README**: `view README.md`

## 💡 使用技巧

1. **先小范围测试**: 使用 `--max-stocks 10` 快速验证
2. **定期运行**: 建议每周运行一次，寻找新机会
3. **记录跟踪**: 保存历史扫描结果，验证策略有效性
4. **组合使用**: 两种策略互补，构建多样化组合
5. **参数调优**: 根据实际效果定期调整参数

## 🎓 学习路径

1. **初级**: 使用默认参数扫描，理解策略逻辑
2. **中级**: 查看条件详情，理解每个指标含义
3. **高级**: 调整参数，优化策略表现
4. **专家**: 添加自定义策略，集成基本面数据

---

🎉 现在开始使用吧！祝你选股顺利！
