# 股票选股Skill - 安装和配置指南

## 📋 系统要求

- Python 3.6+
- 网络连接（用于下载股票数据）
- 足够的存储空间（约50MB）

## 📥 安装步骤

### 步骤1: 下载skill包

skill包已经为你准备好了：
- 位置: `/mnt/user-data/outputs/stock-selector-skill.tar.gz`
- 大小: 约15KB

### 步骤2: 解压到正确位置

```bash
# 进入user skills目录
cd /mnt/skills/user

# 解压skill包
tar -xzf /mnt/user-data/outputs/stock-selector-skill.tar.gz

# 重命名（如果需要）
mv stock-selector-skill stock-selector
```

### 步骤3: 安装Python依赖

```bash
pip install pandas numpy scipy yfinance --break-system-packages
```

**预期输出**:
```
Successfully installed pandas-2.x.x numpy-1.x.x scipy-1.x.x yfinance-0.x.x
```

### 步骤4: 验证安装

```bash
cd /mnt/skills/user/stock-selector

# 测试脚本是否可执行
python3 scripts/stock_scanner.py --help

# 应该看到帮助信息
```

## 🧪 测试功能

### 快速测试

扫描5只美股科技股（速度快）：
```bash
python3 scripts/stock_scanner.py \
    --pool us_tech \
    --strategy reversal \
    --max-stocks 5
```

**预期结果**:
- 显示扫描进度
- 可能找到0-5只符合条件的股票
- 结果保存在 `/mnt/user-data/outputs/`

### 完整测试

如果快速测试成功，可以进行完整扫描：
```bash
python3 scripts/stock_scanner.py \
    --pool a_stock_top100 \
    --strategy all \
    --max-stocks 30
```

## 📁 目录结构说明

安装后的目录结构：
```
/mnt/skills/user/stock-selector/
├── SKILL.md                    # Skill配置（Claude会自动读取）
├── README.md                   # 详细说明
├── QUICKSTART.md               # 快速开始指南
├── scripts/
│   ├── stock_scanner.py        # 主扫描脚本 ⭐
│   └── explain_strategy.py     # 策略说明脚本
└── references/
    └── parameter_tuning.md     # 参数调优指南
```

## 🔧 配置说明

### 默认配置

skill使用内置的默认参数，开箱即用。主要配置包括：

**股票池**:
- `a_stock_top100`: A股市值前100（约500只）
- `hk_stock_top50`: 港股通前50
- `us_tech`: 美股科技20只

**策略参数**:
- V型反转: 适度保守的参数
- 强势突破: 平衡型参数

### 自定义配置

如需修改参数，编辑 `scripts/stock_scanner.py`:

```python
def __init__(self):
    # 在这里修改参数
    self.reversal_params = {
        'slope_threshold': -0.005,  # 改为 -0.003 会更宽松
        'volume_ratio': 1.4,        # 改为 1.2 会更宽松
        # ...
    }
```

详细的参数说明请查看：
```bash
view references/parameter_tuning.md
```

## 🌐 网络配置

### 数据源

skill使用 `yfinance` 从Yahoo Finance获取数据：
- A股: 需要能访问Yahoo Finance
- 港股: 需要能访问Yahoo Finance
- 美股: 需要能访问Yahoo Finance

### 代理设置（可选）

如果需要使用代理：

```python
# 在 stock_scanner.py 顶部添加
import os
os.environ['HTTP_PROXY'] = 'http://your-proxy:port'
os.environ['HTTPS_PROXY'] = 'http://your-proxy:port'
```

## 📊 输出配置

### 默认输出位置

扫描结果会保存在两个位置：

1. **工作目录**: 
   - 路径: `/home/claude/stock_scan_results/`
   - 用途: 历史记录，方便回顾

2. **输出目录**: 
   - 路径: `/mnt/user-data/outputs/`
   - 用途: 可下载，方便分享

### 修改输出位置

在命令中指定：
```bash
python3 scripts/stock_scanner.py \
    --pool us_tech \
    --strategy all \
    --output-dir /your/custom/path
```

## ⚡ 性能优化

### 扫描速度

默认设置：
- 每只股票间隔 0.5 秒
- 防止请求过快被限制

**加速方法**（谨慎使用）:
```python
# 修改 stock_scanner.py 中的 scan 方法
results = scanner.scan(
    pool_names=pools,
    strategies=strategies,
    delay=0.2  # 从 0.5 改为 0.2
)
```

### 内存优化

如果扫描大量股票遇到内存问题：
- 使用 `--max-stocks` 限制数量
- 分批扫描不同的股票池

## 🔐 安全建议

1. **数据隐私**: 扫描结果包含个人选股偏好，注意保护
2. **定期清理**: 定期清理 `/home/claude/stock_scan_results/` 的历史文件
3. **备份重要结果**: 将重要的扫描结果保存到安全位置

## 🐛 常见问题解决

### 问题1: ImportError: No module named 'pandas'

**原因**: 依赖未安装
**解决**:
```bash
pip install pandas numpy scipy yfinance --break-system-packages
```

### 问题2: Permission denied

**原因**: 脚本无执行权限
**解决**:
```bash
chmod +x /mnt/skills/user/stock-selector/scripts/*.py
```

### 问题3: 下载数据超时

**原因**: 网络问题或股票代码无效
**解决**:
- 检查网络连接
- 减少 `--max-stocks` 数量
- 使用更短的周期 `--period 3mo`

### 问题4: 没有找到任何股票

**原因**: 参数过于严格或市场条件不符
**解决**:
- 查看 `references/parameter_tuning.md` 调整参数
- 尝试不同的策略
- 检查市场是否处于极端行情

## 📞 获取帮助

### 查看文档
```bash
# 查看README
view README.md

# 查看快速指南
view QUICKSTART.md

# 查看参数调优
view references/parameter_tuning.md

# 查看策略说明
python3 scripts/explain_strategy.py reversal
python3 scripts/explain_strategy.py breakout
```

### 命令行帮助
```bash
python3 scripts/stock_scanner.py --help
```

## 🎯 下一步

安装完成后，建议：

1. ✅ 阅读快速开始指南: `view QUICKSTART.md`
2. ✅ 运行快速测试验证功能
3. ✅ 查看策略说明了解逻辑
4. ✅ 开始你的第一次扫描！

---

祝你使用愉快！📈
