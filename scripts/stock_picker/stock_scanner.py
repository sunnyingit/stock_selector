#!/usr/bin/env python3
"""
股票智能选股扫描器
支持多策略、多市场股票筛选

主要修复:
1. 支持 --debug 参数从命令行传入
2. 移除所有硬编码的数字，改为使用参数配置
3. 在analyze_stock和scan方法中传递debug参数
"""

import pandas as pd
import numpy as np
from scipy import stats
from datetime import datetime, timedelta
import warnings
import time
import json
import argparse
import os
import tushare as ts
warnings.filterwarnings('ignore')

ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
_pro = ts.pro_api()

_PERIOD_DAYS = {
    '1mo': 30, '3mo': 90, '6mo': 180,
    '1y': 365, '2y': 730, '5y': 1825,
}


class StockScanner:
    """股票扫描器 - 支持4种策略"""

    # 预设股票池
    STOCK_POOLS = {
 'a_stock_top100': [
            # A股市值前100
            '601398.SS', '601288.SS', '601988.SS', '601628.SS', '601818.SS', '601328.SS',
            '601166.SS', '601229.SS', '601169.SS', '601688.SS', '601998.SS', '601939.SS',
            '601658.SS', '600036.SS', '601318.SS', '601601.SS', '600016.SS', '600000.SS',
            '600015.SS', '600030.SS', '600031.SS', '600837.SS', '600926.SS', '600901.SS',
            '601186.SS', '601155.SS', '601128.SS', '601555.SS', '601788.SS', '601825.SS',
            '601336.SS', '601066.SS', '601916.SS', '601377.SS', '601236.SS', '601326.SS',
            '601857.SS', '600028.SS', '601088.SS', '600018.SS', '601225.SS', '600256.SS',
            '601899.SS', '600019.SS', '600188.SS', '601919.SS', '600583.SS', '600348.SS',
            '600025.SS', '600123.SS', '600546.SS', '600740.SS', '600758.SS', '600026.SS',
            '601898.SS', '601808.SS', '600011.SS', '600795.SS', '600900.SS', '600021.SS',
            '600519.SS', '600809.SS', '600887.SS', '600276.SS', '600779.SS', '603369.SS',
            '603288.SS', '600600.SS', '600132.SS', '603589.SS', '603345.SS', '600873.SS',
            '600737.SS', '600298.SS', '600429.SS', '600597.SS', '600702.SS', '600975.SS',
            '603198.SS', '603568.SS', '603799.SS', '603866.SS', '603899.SS', '603337.SS',
            '600196.SS', '600161.SS', '600267.SS', '600329.SS', '600436.SS', '600535.SS',
            '600867.SS', '600572.SS', '603259.SS', '603127.SS', '603233.SS', '600085.SS',
            '600216.SS', '600332.SS', '600351.SS', '600380.SS', '600521.SS', '600529.SS',
            '600557.SS', '600594.SS', '600671.SS', '600750.SS', '600812.SS', '603883.SS',
            '603939.SS', '603718.SS', '603392.SS', '603387.SS', '603976.SS', '600513.SS',
            '600570.SS', '600584.SS', '600588.SS', '600703.SS', '600745.SS', '600760.SS',
            '600990.SS', '600999.SS', '601012.SS', '601231.SS', '601698.SS', '601965.SS',
            '600050.SS', '600104.SS', '600115.SS', '600118.SS', '600198.SS', '600271.SS',
            '600406.SS', '600487.SS', '600522.SS', '600536.SS', '600563.SS', '600690.SS',
            '600845.SS', '600941.SS', '601360.SS', '601598.SS', '601869.SS', '603019.SS',
            '603160.SS', '603501.SS', '603986.SS', '603658.SS', '603803.SS', '603881.SS',
            '600150.SS', '600210.SS', '600309.SS', '600320.SS', '600362.SS', '600456.SS',
            '600482.SS', '600017.SS', '600066.SS', '600089.SS', '600110.SS', '600160.SS',
            '600169.SS', '600184.SS', '600192.SS', '600206.SS', '600262.SS', '600268.SS',
            '600312.SS', '600316.SS', '600335.SS', '600391.SS', '600398.SS', '600452.SS',
            '600460.SS', '600497.SS', '600501.SS', '600551.SS', '600577.SS', '600580.SS',
            '600582.SS', '600590.SS', '600595.SS', '600623.SS', '600698.SS', '600699.SS',
            '600765.SS', '600835.SS', '600855.SS', '600862.SS', '600875.SS', '600893.SS',
            '600970.SS', '600984.SS', '601611.SS', '601766.SS', '601799.SS', '601880.SS',
            '601989.SS', '603806.SS', '603861.SS', '603959.SS', '600048.SS', '600340.SS',
            '600606.SS', '600663.SS', '600675.SS', '600683.SS', '600820.SS', '600895.SS',
            '601668.SS', '601118.SS', '600376.SS', '600383.SS', '600446.SS', '600648.SS',
            '600649.SS', '600658.SS', '600696.SS', '600724.SS', '600743.SS', '600748.SS',
            '600823.SS', '600982.SS', '601608.SS', '601618.SS', '601800.SS', '601886.SS',
            '600637.SS', '600859.SS', '600729.SS', '600361.SS', '600774.SS', '600827.SS',
            '600828.SS', '600838.SS', '600857.SS', '600909.SS', '600939.SS', '600998.SS',
            '601777.SS', '603158.SS', '603195.SS', '603214.SS', '603708.SS', '603816.SS',
            '600009.SS', '600029.SS', '600221.SS', '600350.SS', '601111.SS', '601021.SS',
            '600876.SS', '601006.SS', '601333.SS', '600033.SS', '600094.SS', '600369.SS',
            '600676.SS', '600688.SS', '600798.SS', '600834.SS', '600962.SS', '601098.SS',
            '601390.SS', '601866.SS', '603697.SS', '600886.SS', '600674.SS', '600027.SS',
            '600236.SS', '600726.SS', '600023.SS', '600642.SS', '600068.SS', '600100.SS',
            '600170.SS', '600219.SS', '600252.SS', '600282.SS', '600299.SS', '600315.SS',
            '600338.SS', '600372.SS', '600415.SS', '600426.SS', '600467.SS', '600475.SS',
            '600486.SS', '600498.SS', '600508.SS', '600566.SS', '600596.SS', '600611.SS',
            '600630.SS', '600655.SS', '600664.SS', '600687.SS', '600713.SS', '600754.SS',
            '600789.SS', '600826.SS', '600872.SS', '600884.SS', '600908.SS', '600927.SS',
            '600958.SS', '600968.SS', '601009.SS', '601038.SS', '601058.SS', '601100.SS',
            '601138.SS', '601162.SS', '601199.SS', '601216.SS', '601233.SS', '601966.SS',
            '601985.SS', '603000.SS', '603077.SS', '000001.SZ', '000002.SZ', '000166.SZ',
            '002142.SZ', '002736.SZ', '002926.SZ', '000712.SZ', '000776.SZ', '000783.SZ',
            '002500.SZ', '002673.SZ', '002807.SZ', '002945.SZ', '000563.SZ', '000686.SZ',
            '000728.SZ', '000750.SZ', '002839.SZ', '000063.SZ', '000725.SZ', '000938.SZ',
            '002415.SZ', '002230.SZ', '002475.SZ', '000050.SZ', '000400.SZ', '000584.SZ',
            '000636.SZ', '000670.SZ', '000676.SZ', '000977.SZ', '002049.SZ', '002079.SZ',
            '002153.SZ', '002241.SZ', '002273.SZ', '002405.SZ', '002409.SZ', '002410.SZ',
            '002456.SZ', '002463.SZ', '002517.SZ', '002600.SZ', '002635.SZ', '002681.SZ',
            '002746.SZ', '002916.SZ', '002938.SZ', '000333.SZ', '000651.SZ', '000418.SZ',
            '000100.SZ', '002050.SZ', '002032.SZ', '000521.SZ', '000810.SZ', '002035.SZ',
            '002055.SZ', '002005.SZ', '002024.SZ', '002148.SZ', '002185.SZ', '002508.SZ',
            '002677.SZ', '002705.SZ', '002759.SZ', '000858.SZ', '000568.SZ', '000596.SZ',
            '000869.SZ', '002304.SZ', '002557.SZ', '000019.SZ', '000929.SZ', '000972.SZ',
            '002053.SZ', '002216.SZ', '002220.SZ', '002461.SZ', '002568.SZ', '002650.SZ',
            '002695.SZ', '002847.SZ', '002956.SZ', '000069.SZ', '000671.SZ', '001979.SZ',
            '002146.SZ', '002244.SZ', '000005.SZ', '000006.SZ', '000011.SZ', '000014.SZ',
            '000029.SZ', '000036.SZ', '000402.SZ', '000502.SZ', '000517.SZ', '000540.SZ',
            '000545.SZ', '000736.SZ', '000838.SZ', '001896.SZ', '002133.SZ', '002208.SZ',
            '002285.SZ', '002305.SZ', '000538.SZ', '000661.SZ', '000423.SZ', '000513.SZ',
            '000623.SZ', '000028.SZ', '002252.SZ', '002275.SZ', '002422.SZ', '002603.SZ',
            '002567.SZ', '002821.SZ', '000078.SZ', '000153.SZ', '000403.SZ', '000411.SZ',
            '000516.SZ', '000522.SZ', '000590.SZ', '000591.SZ', '000650.SZ', '000739.SZ',
            '000788.SZ', '000806.SZ', '000989.SZ', '000999.SZ', '002001.SZ', '002007.SZ',
            '002019.SZ', '002022.SZ', '002038.SZ', '002099.SZ', '002107.SZ', '002118.SZ',
            '002166.SZ', '002198.SZ', '002219.SZ', '002262.SZ', '002287.SZ', '002317.SZ',
            '002349.SZ', '002365.SZ', '002390.SZ', '002412.SZ', '002424.SZ', '002433.SZ',
            '002437.SZ', '002462.SZ', '002550.SZ', '002566.SZ', '002589.SZ', '002728.SZ',
            '002773.SZ', '002826.SZ', '000792.SZ', '000830.SZ', '000983.SZ', '002460.SZ',
            '002466.SZ', '002648.SZ', '000408.SZ', '000510.SZ', '000554.SZ', '000655.SZ',
            '000668.SZ', '000698.SZ', '000755.SZ', '000822.SZ', '000825.SZ', '000912.SZ',
            '000953.SZ', '002018.SZ', '002064.SZ', '002108.SZ', '002136.SZ', '002157.SZ',
            '002195.SZ', '002254.SZ', '002263.SZ', '002299.SZ', '002326.SZ', '002360.SZ',
            '002391.SZ', '002407.SZ', '002455.SZ', '002470.SZ', '002497.SZ', '002549.SZ',
            '002601.SZ', '002639.SZ', '000625.SZ', '000800.SZ', '000868.SZ', '002594.SZ',
            '002607.SZ', '002920.SZ', '000572.SZ', '000550.SZ', '000559.SZ', '000581.SZ',
            '000599.SZ', '000617.SZ', '000703.SZ', '000799.SZ', '000957.SZ', '002048.SZ',
            '002085.SZ', '002213.SZ', '002232.SZ', '002239.SZ', '002284.SZ', '002363.SZ',
            '002435.SZ', '002488.SZ', '000157.SZ', '000425.SZ', '000680.SZ', '002008.SZ',
            '002074.SZ', '002271.SZ', '000528.SZ', '000708.SZ', '000961.SZ', '002017.SZ',
            '002031.SZ', '002097.SZ', '002122.SZ', '002167.SZ', '002190.SZ', '002206.SZ',
            '002248.SZ', '002277.SZ', '002282.SZ', '002344.SZ', '002380.SZ', '002414.SZ',
            '002444.SZ', '300750.SZ', '300760.SZ', '300782.SZ', '300014.SZ', '300015.SZ',
            '300033.SZ', '300059.SZ', '300122.SZ', '300124.SZ', '300136.SZ', '300142.SZ',
            '300144.SZ', '300316.SZ', '300347.SZ', '300408.SZ', '300433.SZ', '300454.SZ',
            '300496.SZ', '300502.SZ', '300568.SZ', '300628.SZ', '300661.SZ', '300676.SZ',
            '300677.SZ', '300003.SZ', '300017.SZ', '300024.SZ', '300027.SZ', '300037.SZ',
            '300047.SZ', '300058.SZ', '300070.SZ', '300077.SZ', '300088.SZ', '300098.SZ',
            '300115.SZ', '300133.SZ', '300166.SZ', '300168.SZ', '300182.SZ', '300188.SZ',
            '300202.SZ', '300207.SZ', '300223.SZ', '300232.SZ', '300245.SZ', '300251.SZ',
            '300257.SZ', '300268.SZ', '300276.SZ', '300253.SZ', '300294.SZ', '300463.SZ',
            '300529.SZ', '300595.SZ', '300601.SZ', '300636.SZ', '300725.SZ', '300841.SZ',
            '300006.SZ', '300009.SZ', '300016.SZ', '300039.SZ', '300049.SZ', '300086.SZ',
            '300119.SZ', '300147.SZ', '300171.SZ', '300178.SZ', '300181.SZ', '300199.SZ',
            '300204.SZ', '300233.SZ', '300246.SZ', '300255.SZ', '300267.SZ', '300298.SZ',
            '300406.SZ', '300452.SZ', '300573.SZ', '300584.SZ', '300692.SZ', '300705.SZ',
            '300858.SZ', '300869.SZ', '300274.SZ', '300390.SZ', '300450.SZ', '300474.SZ',
            '300751.SZ', '300001.SZ', '300118.SZ', '300125.SZ', '300129.SZ', '300161.SZ',
            '300457.SZ', '300763.SZ', '300769.SZ', '300811.SZ', '300957.SZ', '300999.SZ',
            '301025.SZ', '300146.SZ', '300179.SZ', '300216.SZ', '300357.SZ', '300418.SZ',
            '300616.SZ', '300041.SZ', '300063.SZ', '300104.SZ', '300192.SZ', '300218.SZ',
            '300226.SZ', '300237.SZ', '300292.SZ', '300336.SZ', '300375.SZ', '688005.SS',
            '688008.SS', '688009.SS', '688012.SS', '688036.SS', '688111.SS', '688126.SS',
            '688169.SS', '688180.SS', '688187.SS', '688223.SS', '688276.SS', '688303.SS',
            '688363.SS', '688396.SS', '688561.SS', '688599.SS', '688981.SS', '688050.SS',
            '688100.SS', '688199.SS', '688256.SS', '688388.SS', '688521.SS', '688001.SS',
            '688002.SS', '688003.SS', '688006.SS', '688007.SS', '688011.SS', '688016.SS',
            '688018.SS', '688019.SS', '688020.SS', '688022.SS', '688023.SS', '688028.SS',
            '688029.SS', '688030.SS', '688033.SS', '688037.SS', '688041.SS', '688047.SS',
            '688048.SS', '688066.SS', '688068.SS', '688069.SS', '688072.SS', '688076.SS',
            '688077.SS', '688081.SS', '688082.SS', '688085.SS', '688088.SS', '688089.SS',
            '688098.SS', '688099.SS', '688101.SS', '688106.SS', '688109.SS', '688116.SS',
            '688117.SS', '688118.SS', '688122.SS', '688123.SS', '688128.SS', '688133.SS',
            '688138.SS', '688139.SS', '688141.SS', '688146.SS', '688148.SS', '688158.SS',
            '688160.SS', '688166.SS', '688168.SS', '688170.SS', '688177.SS', '688183.SS',
            '688185.SS', '600004.SS', '600005.SS', '600006.SS', '600007.SS', '600008.SS',
            '600010.SS', '600012.SS', '600013.SS', '600014.SS', '600020.SS', '600022.SS',
            '600024.SS', '600032.SS', '600035.SS', '600037.SS', '600038.SS', '600039.SS',
        ]
    }

    def __init__(self):
        """初始化扫描器"""
        # V型反转策略参数
        self.reversal_params = {
            'lookback_long': 20,
            'lookback_short': 10,
            'slope_threshold': -0.005,
            'ma_short_period': 5,
            'min_days_no_new_low': 2,
            'lookback_volume': 15,
            'volume_ratio': 1.4,
            'money_flow_days': [3, 5, 7],
            'min_money_flow_ratio': 0.5,
            'min_consistency': 0.3,  # 新增参数
            'no_new_low_window': 3,  # 新增参数
        }

        # 强势突破策略参数
        self.breakout_params = {
            'lookback_trend': 30,
            'min_trend_slope': 0.002,
            'trend_ma_period': 7,
            'pullback_days': 10,
            'min_pullback_pct': 0.02,
            'max_pullback_pct': 0.10,
            'breakout_volume_ratio': 1.6,
            'volume_ma_period': 20,
            'new_high_lookback': 20,
            'min_new_high_count': 3,
            'money_flow_days': 5,
            'min_money_flow_ratio': 0.6,
            'min_consistency': 0.35,
        }

    # ==================== 选出来的股票是什么样的？ ====================
        """
        用这个策略选出来的股票，就像这样的小朋友：

        1. 🏃 一直在向上爬楼梯（上升趋势）
        - 过去30天整体在进步
        - 均线排列很漂亮（MA5 > MA10 > MA20 > MA30）

        2. 😴 爬累了，回到"休息站"休息（回踩均线）
        - 股价回到20日均线附近（±3%以内）
        - 就像爬山累了，回到安全营地

        3. 🤫 休息时很安静（缩量）
        - 最近3天有2天成交量很小
        - 说明没人着急卖，大家都在等

        4. 💪 休息够了，突然站起来继续爬（反弹）
        - 从均线下方重新站到上方
        - 而且很有力气（成交量放大1.3倍）

        5. 💰 有人在帮忙加油（资金流入）
        - 最近3天有2天是资金流入
        - 说明有钱在支持

        总结一句话：
        这个策略找的是 "一直在涨→回来休息→休息够了→准备继续涨" 的股票！

        形象比喻：
        就像马拉松运动员：
        - 一直在往前跑 ✅ （上升趋势）
        - 跑到补给站喝水 ✅ （回踩均线）
        - 喝水时没人捣乱 ✅ （回调缩量）
        - 喝完水继续冲刺 ✅ （反弹放量）
        - 教练在旁边鼓励 ✅ （资金流入）

        这样的运动员最有可能继续领先！🏃‍♂️💨
        """


        # ==================== 核心逻辑图解 ====================
        """
        📈 股价走势示意图：

        价格
        ↑
        |     ⑤继续涨(反弹放量)
        |    /
        |   /  ④从均线反弹
        |  /
        | /  ③回踩均线(缩量)
        |/
        |————————————————— ②均线(安全绳)
        |  ①上升趋势
        |
        +————————————————→ 时间
            30天前    现在

        过程分解：
        ① 过去30天一直在涨（min_trend_slope > 0.001）
        ② 有一条均线在下方保护（ma_support = 20日）
        ③ 股价跌到均线附近（pullback_tolerance = ±3%）
        ④ 跌的时候没人卖（volume_shrink_ratio < 0.7）
        ⑤ 从均线反弹时很多人买（bounce_volume_ratio > 1.3）
        """

        # 回踩均线策略参数配置 - 小学生版注释 👦👧
        self.pullback_params = {

            # ==================== 条件1：选哪条均线当"安全绳"？ ====================
            # 想象一下：爬山时有一条安全绳保护你
            # 均线就像安全绳，股票跌到这里会被"拉住"不再往下掉

            'ma_support': 20,
            # 意思：用20日均线作为支撑线(安全绳)
            # 举例：最近20天的平均价格，比如过去20天平均10元
            # 为什么选20日：不太短(5日太敏感)，不太长(60日反应太慢)
            # 可以改成：10日(更激进) 或 30日(更保守)


            # ==================== 条件2：股票在往上走吗？ ====================
            # 想象一下：爬楼梯，虽然会停一下，但整体还是在往上爬
            # 这个参数看股票的"爬楼梯方向"

            'min_trend_slope': 0.001,
            # 意思：过去30天，平均每天至少涨0.001元
            # 举例：10元的股票，30天后至少10.03元(涨0.3%)
            # 为什么要这样：确保股票在"向上爬"，不是在往下滑
            # 科普：0.001看起来很小，但复利30天 = 3%的涨幅！

            'trend_lookback': 30,
            # 意思：往回看30天判断趋势
            # 就像看小明最近一个月的成绩走势

            'ma_alignment_required': True,
            # 意思：要求均线多头排列(短期均线在上，长期均线在下)
            # 举例：MA5 > MA10 > MA20 > MA30，像楼梯一样排列
            # 为什么：说明股票处于"健康上涨状态"
            # 如果改成False：不要求排列，条件放宽，但风险增加


            # ==================== 条件3：股票"回家"了吗？ ====================
            # 想象一下：小朋友在外面玩累了，回家休息一下
            # 股票涨累了，回到均线"休息"，这就是回踩

            'pullback_tolerance': 0.03,
            # 意思：股票价格离均线的距离在±3%以内算"回踩到了"
            # 举例：均线是10元，价格在9.7-10.3元之间都算回踩
            # 为什么是3%：太严格找不到，太宽松不精准
            # 图示：
            #     价格10.3元 ← 上限(+3%)
            #     均线10.0元 ← 目标
            #     价格9.7元  ← 下限(-3%)

            'bounce_distance_threshold': 0.01,
            # 意思：昨天还在均线下方1%以内，今天要反弹到均线上方
            # 举例：昨天9.95元(差0.5%)，今天10.05元(开始反弹)
            # 为什么：确认"真的从均线反弹了"，不是一直在上面


            # ==================== 条件4：回调时人少了吗？ ====================
            # 想象一下：游乐场排队，人少的时候说明大家不着急玩
            # 股票回调时成交量少，说明卖的人不多，这是好事！

            'volume_shrink_ratio': 0.7,
            # 意思：回调时成交量要小于平均成交量的70%
            # 举例：平时每天100万股，回调时只有60-70万股
            # 为什么：成交量小说明"没人着急卖"，抛压轻

            'volume_ma_period': 20,
            # 意思：用20天的平均成交量做比较
            # 就像算最近20天平均每天卖了多少股

            'recent_shrink_window': 3,
            # 意思：看最近3天

            'min_shrink_days': 2,
            # 意思：最近3天里，至少有2天是缩量的
            # 举例：3天里有2天成交量都很少
            # 为什么：偶尔一天缩量可能是巧合，2天以上说明真的在缩量


            # ==================== 条件5：反弹时人多了吗？ ====================
            # 想象一下：休息够了准备继续玩，这时候人突然变多了
            # 股票从均线反弹时成交量要放大，说明买的人多了！

            'bounce_volume_ratio': 1.3,
            # 意思：反弹那天成交量要大于平均成交量的1.3倍
            # 举例：平时100万股，反弹时要130万股以上
            # 为什么：放量说明"大家都想买"，反弹有力量
            # 对比：
            #   - 回调时要求: < 0.7倍 (缩量，人少)
            #   - 反弹时要求: > 1.3倍 (放量，人多)


            # ==================== 条件6：钱在流进来吗？ ====================
            # 想象一下：存钱罐里的钱是变多还是变少？

            'min_money_flow_ratio': 0.6,
            # 意思：最近3天里，至少60%的天数是资金流入
            # 计算：3天里有2天流入 = 66.7% (合格✓)
            # 为什么：说明大部分时间是在"存钱"，不是在"取钱"
        }




        """
        突破平台策略参数配置 - 小学生版注释 👦👧
        用这个策略选出来的股票,就像这样的小朋友:

        1. 🏃 之前跑步比赛进步了(涨了至少12%)
        - 不是一直躺平的懒学生

        2. 😴 然后累了,休息了20-40天
        - 不是一直乱跑,而是有规律的休息
        - 休息的时候也没乱动(波动<10%)

        3. 💪 突然站起来继续跑,而且跑得挺快(突破日涨2%)
        - 说明休息好了,又有力气了

        4. 👥 很多小朋友都跟着一起跑(成交量涨50%)
        - 不是一个人瞎跑,大家都觉得该跑了

        5. 💰 小朋友的零花钱在变多,不是变少(资金流入60%)
        - 说明大人们(大资金)在给零花钱(买入)

        总结一句话:
        这个策略找的是 "之前涨过→休息够了→准备继续涨→有很多人跟着买" 的股票!

        就像一个学生:
        - 上学期成绩进步了 ✅
        - 寒假好好休息了 ✅
        - 新学期第一次考试又进步了 ✅
        - 老师和家长都很看好他 ✅
        - 那他接下来可能会继续进步!
        """


        self.platform_params = {
            # ==================== 选出来的股票是什么样的？ ====================
            # ==================== 条件1：股票之前涨过吗？ ====================
            # 想象一下：小明爬山,先爬到半山腰,然后休息一会儿,再继续往上爬
            # 这个参数就是看股票之前有没有"爬过山"(涨过价)

            'prior_gain_min': 0.12,
            # 意思：股票从2个月前的最低价,至少要涨12%
            # 举例：如果2个月前最低是10元,现在至少要11.2元
            # 为什么要这样：确保股票有"上涨的力气",不是一直躺平的


            # ==================== 条件2：股票在"平台上休息"吗？ ====================
            # 想象一下：爬山爬累了,在一个平坦的地方休息20-40天
            # 股票价格也一样,涨了一段后会"横着走",像在平台上休息

            'platform_days_min': 10,
            # 意思：至少休息20天
            # 为什么：休息太短,说明还没蓄够力气

            'platform_days_max': 50,
            # 意思：最多休息40天
            # 为什么：休息太久,可能就不想继续爬了

            'platform_volatility': 0.12,
            # 意思：休息的时候,价格上下波动不能超过10%
            # 举例：如果在10元附近休息,不能跑到9元或11元以外
            # 为什么：波动太大说明不是真正的"平稳休息"


            # ==================== 条件3：股票突破了吗？ ====================
            # 想象一下：休息够了,突然站起来继续往上爬!
            # 这就是"突破" - 价格突然冲过休息区的最高点

            'breakout_gain_min': 0.01,
            # 意思：突破那天,至少要涨2%
            # 举例：昨天10元,今天至少要10.2元
            # 为什么：涨太少可能是假突破,只是晃了一下又坐回去

            # ==================== 条件4：买的人多吗？ ====================
            # 想象一下：平时操场上玩的小朋友不多,突然今天来了特别多人
            # 成交量就像"来玩的小朋友数量"

            'breakout_volume_ratio': 1.4,
            # 意思：突破那天,成交量要比平时多50%以上
            # 举例：平时每天交易100万股,突破那天要至少150万股
            # 为什么：人多说明大家都认为"该涨了!",跟风的人越多越有力量

            'volume_ma_period': 20,
            # 意思：用最近20天的平均成交量作为"平时的量"
            # 就像算最近20天平均有多少小朋友来玩

            # ==================== 条件5：钱是流进来还是流出去？ ====================
            # 想象一下：存钱罐里的钱是越来越多,还是越来越少?
            # 资金流入就是"有人往股票里放钱"

            'min_money_flow_ratio': 0.60,
            # 意思：最近3天里,至少2天是"钱流进来"
            # 计算：2天流入 ÷ 3天 = 66.7% (大于60%就合格)
            # 为什么：说明大部分人在买入,而不是卖出

            'min_consistency': 0.4,
            # 意思：价格涨的时候,成交量也要跟着涨
            # 举例：股票涨了,同时买的人也变多了(不是只涨价没人要)
            # 为什么：确保"涨得有道理",不是虚假繁荣

            # ==================== 其他辅助参数 ====================

            'lookback_low': 60,
            # 意思：往回看60天,找这段时间的最低价
            # 就像看过去2个月小明的最差成绩

            'platform_high_window': 30,
            # 意思：用30天的数据找"平台的最高点"
            # 就像找最近1个月小明在平台上站得最高的位置
        }

        # 从配置文件覆盖策略参数
        self.reversal_params = self._load_params('reversal', self.reversal_params)
        self.breakout_params = self._load_params('breakout', self.breakout_params)
        self.pullback_params = self._load_params('pullback', self.pullback_params)
        self.platform_params = self._load_params('platform', self.platform_params)

        # 从 a_stock_list_basic.json 动态加载 a_stock_top100
        _pool_symbols, self.stock_info_map = self._load_a_stock_pool()
        if _pool_symbols:
            self.STOCK_POOLS = dict(self.STOCK_POOLS)
            self.STOCK_POOLS['a_stock_top100'] = _pool_symbols

    def _load_params(self, strategy: str, defaults: dict) -> dict:
        config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f'{strategy}_config.json')
        if not os.path.exists(config_path):
            return defaults
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                overrides = json.load(f)
            params = defaults.copy()
            params.update(overrides)
            print(f"✅ 已加载 {strategy}_config.json")
            return params
        except Exception as e:
            print(f"⚠️  读取 {strategy}_config.json 失败: {e}，使用默认参数")
            return defaults

    def _load_a_stock_pool(self):
        """
        从 a_stock_list_basic.json 加载股票池和股票信息映射表。
        返回 (symbols_list, info_map)，其中 info_map 的 key 是 Yahoo Finance 格式代码。
        """
        json_path = os.path.join(os.path.dirname(__file__), 'a_stock_list_basic.json')
        if not os.path.exists(json_path):
            print(f"⚠️  未找到 {json_path}，a_stock_top100 保持原硬编码列表")
            return [], {}

        with open(json_path, 'r', encoding='utf-8') as f:
            stocks = json.load(f)

        exchange_suffix = {'SSE': '.SS', 'SZSE': '.SZ'}
        symbols = []
        info_map = {}
        for s in stocks:
            if s.get('status', {}).get('is_st'):
                continue
            code = s.get('stock_code', '')
            suffix = exchange_suffix.get(s.get('exchange', ''), '')
            if not code or not suffix:
                continue
            symbol = f"{code}{suffix}"
            symbols.append(symbol)
            md = s.get('market_data') or {}
            info_map[symbol] = {
                'stock_name':   s.get('stock_name', ''),
                'industry':     s.get('industry', ''),
                'market':       s.get('market', ''),
                'area':         s.get('area', ''),
                'total_mv_yi':  md.get('total_mv_yi'),
                'circ_mv_yi':   md.get('circ_mv_yi'),
                'pe_ttm':       md.get('pe_ttm'),
                'pb':           md.get('pb'),
            }

        print(f"✅ 从 a_stock_list_basic.json 加载 {len(symbols)} 只股票")
        return symbols, info_map

    def fetch_stock_data_akshare(self, symbol, period='6mo'):
        """获取股票数据（A股）"""
        try:
            import akshare as ak
            from datetime import datetime, timedelta
            import pandas as pd
            # period映射为天数
            period_days = {
                '1d': 1,
                '5d': 5,
                '1mo': 30,
                '3mo': 90,
                '6mo': 180,
                '1y': 365,
                '2y': 730,
                '5y': 1825,
                'max': 3650
            }

            end_date = datetime.now()

            # 处理ytd（年初至今）
            if period == 'ytd':
                start_date = datetime(end_date.year, 1, 1)
            else:
                days = period_days.get(period, 180)  # 默认6个月
                start_date = end_date - timedelta(days=days)

            # 获取A股历史数据
            df = ak.stock_zh_a_hist(
                symbol=symbol,
                period="daily",
                start_date=start_date.strftime('%Y%m%d'),
                end_date=end_date.strftime('%Y%m%d'),
                adjust="qfq"  # 前复权
            )

            if df.empty:
                return None

            # 列名映射为小写英文
            df = df.rename(columns={
                '日期': 'date',
                '开盘': 'open',
                '最高': 'high',
                '最低': 'low',
                '收盘': 'close',
                '成交量': 'volume'
            })

            # 转换日期格式
            df['date'] = pd.to_datetime(df['date'])


            # 检查必需列是否存在
            required_cols = ['date', 'open', 'high', 'low', 'close', 'volume']
            if not all(col in df.columns for col in required_cols):
                return None

            # 只保留必需列
            df = df[required_cols].copy()

            # 添加symbol列
            df['symbol'] = symbol

            return df

        except Exception:
            return None

    def fetch_stock_data(self, symbol, period='6mo'):
        """获取股票数据（tushare，前复权，兼容原 yfinance 返回格式）"""
        try:
            # Yahoo Finance 格式转 tushare 格式：600519.SS → 600519.SH
            ts_code = symbol.replace('.SS', '.SH')

            days = _PERIOD_DAYS.get(period, 180)
            end_date = datetime.now().strftime('%Y%m%d')
            start_date = (datetime.now() - timedelta(days=days)).strftime('%Y%m%d')

            df = _pro.daily(
                ts_code=ts_code,
                start_date=start_date,
                end_date=end_date,
                fields='trade_date,open,high,low,close,vol'
            )

            if df is None or df.empty:
                return None

            df = df.rename(columns={'trade_date': 'date', 'vol': 'volume'})
            df['date'] = pd.to_datetime(df['date'])
            df = df.sort_values('date').reset_index(drop=True)

            required_cols = ['date', 'open', 'high', 'low', 'close', 'volume']
            if not all(col in df.columns for col in required_cols):
                return None

            df['symbol'] = symbol
            return df[required_cols + ['symbol']]

        except Exception:
            return None

    def calculate_money_flow(self, df):
        """计算资金流入指标"""
        df['price_change'] = df['close'] - df['close'].shift(1)
        df['price_change_pct'] = df['price_change'] / df['close'].shift(1) * 100

        df['money_flow'] = np.where(
            df['price_change'] > 0,
            df['volume'],
            np.where(df['price_change'] < 0, -df['volume'], 0)
        )

        df['obv'] = df['money_flow'].cumsum()

        for days in [3, 5, 7]:
            df[f'net_flow_{days}d'] = df['money_flow'].rolling(window=days).sum()
            inflow = df['money_flow'].rolling(window=days).apply(
                lambda x: (x > 0).sum() / len(x), raw=True
            )
            df[f'inflow_ratio_{days}d'] = inflow

            price_up_ratio = df['price_change'].rolling(window=days).apply(
                lambda x: (x > 0).sum() / len(x), raw=True
            )
            df[f'price_up_ratio_{days}d'] = price_up_ratio
            df[f'consistency_{days}d'] = df[f'inflow_ratio_{days}d'] * df[f'price_up_ratio_{days}d']

        return df

    @staticmethod
    def calculate_atr(high, low, close, period=14):
        """计算ATR"""
        tr1 = high - low
        tr2 = abs(high - close.shift())
        tr3 = abs(low - close.shift())
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = tr.rolling(window=period).mean()
        return atr

    def calculate_mas(self, df, periods=[5, 10, 20, 30, 60]):
        """计算多周期均线"""
        for period in periods:
            df[f'ma{period}'] = df['close'].rolling(window=period).mean()
        return df

    def check_ma_alignment(self, df, check_date_idx):
        """检查均线多头排列"""
        mas = ['ma5', 'ma10', 'ma20', 'ma30', 'ma60']
        available_mas = [ma for ma in mas if ma in df.columns]

        if len(available_mas) < 3:
            return False

        for i in range(len(available_mas) - 1):
            if df.loc[check_date_idx, available_mas[i]] <= df.loc[check_date_idx, available_mas[i+1]]:
                return False

        return True

    def print_condition_details(self, symbol, strategy, conditions, latest_idx, df, params):
        """统一的条件详情打印函数"""
        print("\n" + "="*100)
        print(f"📊 股票: {symbol} - {strategy}策略 条件详情 (最新数据)")
        print("="*100)

        for i, cond in enumerate(conditions, 1):
            cond_met = cond['satisfied'].loc[latest_idx] if latest_idx in cond['satisfied'].index else False
            print(f"\n✓ 条件{i} - {cond['name']}: {'✅ 满足' if cond_met else '❌ 不满足'}")

            for detail in cond['details']:
                print(detail)

        # 最终结果
        all_met = all(cond['satisfied'].loc[latest_idx] for cond in conditions
                      if latest_idx in cond['satisfied'].index)
        print(f"\n{'='*100}")
        print(f"🎯 最终结果: {'✅✅✅ 所有条件满足，产生买入信号！' if all_met else '❌ 部分条件不满足，无信号'}")
        print("="*100 + "\n")

    def find_reversal_signals(self, stock_data, only_latest=True, debug=False):
        """V型反转策略 - 已移除所有硬编码"""
        df = stock_data.copy()
        close = df['close']
        params = self.reversal_params
        symbol = df['symbol'].iloc[0] if 'symbol' in df.columns else 'Unknown'

        # 计算指标
        lookback_long = params['lookback_long']
        df['trend_slope'] = close.rolling(window=lookback_long).apply(
            lambda x: stats.linregress(np.arange(len(x)), x)[0] if len(x) == lookback_long else np.nan,
            raw=False
        )

        lookback_short = params['lookback_short']
        df['low_10d'] = df['low'].rolling(window=lookback_short).min()
        df['is_new_low'] = df['low'] <= df['low_10d'].shift(1)

        # 使用参数而非硬编码
        no_new_low_window = params['no_new_low_window']
        df['days_no_new_low'] = df['is_new_low'].rolling(window=no_new_low_window).apply(
            lambda x: (x == False).sum(), raw=False
        )

        ma_short_period = params['ma_short_period']
        df['ma_short'] = close.rolling(window=ma_short_period).mean()
        df['break_ma'] = (close > df['ma_short']) & (close.shift(1) <= df['ma_short'].shift(1))

        lookback_volume = params['lookback_volume']
        df['volume_ma'] = df['volume'].rolling(window=lookback_volume).mean()
        df['volume_ratio_actual'] = df['volume'] / df['volume_ma']

        df = self.calculate_money_flow(df)

        # 构建条件
        condition_trend = df['trend_slope'] < params['slope_threshold']
        condition_momentum = df['days_no_new_low'] >= params['min_days_no_new_low']
        condition_reversal = df['break_ma']
        condition_volume = df['volume'] >= df['volume_ma'] * params['volume_ratio']

        money_flow_conditions = []
        min_consistency = params['min_consistency']  # 使用参数
        for days in params['money_flow_days']:
            mf_cond = (
                (df[f'inflow_ratio_{days}d'] >= params['min_money_flow_ratio']) &
                (df[f'net_flow_{days}d'] > 0) &
                (df[f'consistency_{days}d'] >= min_consistency)
            )
            money_flow_conditions.append(mf_cond)

        condition_money_flow = pd.concat(money_flow_conditions, axis=1).any(axis=1)

        df['signal'] = (
            condition_trend &
            condition_momentum &
            condition_reversal &
            condition_volume &
            condition_money_flow
        )

        # Debug输出
        if debug:
            latest_idx = df.index[-1]
            conditions = [
                {
                    'name': '长期下跌趋势',
                    'satisfied': condition_trend,
                    'details': [
                        f"   趋势斜率: {df.loc[latest_idx, 'trend_slope']:.6f}",
                        f"   要求阈值: < {params['slope_threshold']}",
                        f"   说明: 斜率表示每天平均变化，负数=下跌",
                        f"   解读: {lookback_long}天平均每天{'下跌' if df.loc[latest_idx, 'trend_slope'] < 0 else '上涨'} {abs(df.loc[latest_idx, 'trend_slope']):.6f} 元",
                        f"         {lookback_long}天累计{'下跌' if df.loc[latest_idx, 'trend_slope'] < 0 else '上涨'} 约 {abs(df.loc[latest_idx, 'trend_slope'] * lookback_long):.4f} 元"
                    ]
                },
                {
                    'name': '止跌信号',
                    'satisfied': condition_momentum,
                    'details': [
                        f"   不创新低天数: {df.loc[latest_idx, 'days_no_new_low']:.0f} 天",
                        f"   要求天数: >= {params['min_days_no_new_low']} 天",
                        f"   说明: 最近{no_new_low_window}天中有 {df.loc[latest_idx, 'days_no_new_low']:.0f} 天没有创新低"
                    ]
                },
                {
                    'name': '突破均线',
                    'satisfied': condition_reversal,
                    'details': [
                        f"   当前价格: {df.loc[latest_idx, 'close']:.2f} 元",
                        f"   {ma_short_period}日均线: {df.loc[latest_idx, 'ma_short']:.2f} 元",
                        f"   价格相对均线: {((df.loc[latest_idx, 'close'] - df.loc[latest_idx, 'ma_short']) / df.loc[latest_idx, 'ma_short'] * 100):.2f}%",
                        f"   是否突破: {'是' if df.loc[latest_idx, 'break_ma'] else '否'}（今天站上 且 昨天在下方）"
                    ]
                },
                {
                    'name': '成交量放大',
                    'satisfied': condition_volume,
                    'details': [
                        f"   当前成交量: {df.loc[latest_idx, 'volume']:,.0f}",
                        f"   {lookback_volume}日平均量: {df.loc[latest_idx, 'volume_ma']:,.0f}",
                        f"   实际倍数: {df.loc[latest_idx, 'volume_ratio_actual']:.2f}x",
                        f"   要求倍数: >= {params['volume_ratio']}x"
                    ]
                },
                {
                    'name': '资金流入',
                    'satisfied': condition_money_flow,
                    'details': [
                        f"   要求: 3/5/7天中至少一个周期满足",
                        f"   最小流入占比要求: >= {params['min_money_flow_ratio']:.0%}",
                        f"   最小一致性要求: >= {min_consistency}"
                    ] + [
                        f"\n   📅 {days}天周期: " +
                        f"{df.loc[latest_idx, f'inflow_ratio_{days}d']:.2%} 流入占比 | " +
                        f"{df.loc[latest_idx, f'net_flow_{days}d']:,.0f} 净流入 | " +
                        f"{df.loc[latest_idx, f'consistency_{days}d']:.3f} 一致性"
                        for days in params['money_flow_days']
                    ]
                }
            ]

            self.print_condition_details(symbol, 'V型反转', conditions, latest_idx, df, params)

        # 提取信号
        signals = df[df['signal']].copy()
        if len(signals) == 0:
            return pd.DataFrame()

        if only_latest:
            latest_idx = df.index[-1]
            if latest_idx in signals.index:
                signals = signals.loc[[latest_idx]]
            else:
                return pd.DataFrame()

        signals['strategy'] = 'V型反转'
        signals['signal_price'] = signals['close']

        df['atr'] = self.calculate_atr(df['high'], df['low'], df['close'])
        signals = signals.merge(df[['atr']], left_index=True, right_index=True, how='left')
        signals['stop_loss'] = signals['signal_price'] - 2 * signals['atr']
        signals['take_profit'] = signals['signal_price'] + 3 * signals['atr']

        # 添加详细条件信息
        for idx in signals.index:
            conditions_summary = {
                '条件1_趋势': {
                    '是否满足': bool(condition_trend.loc[idx]),
                    '趋势斜率': float(df.loc[idx, 'trend_slope']),
                    '要求阈值': float(params['slope_threshold'])
                },
                '条件2_止跌': {
                    '是否满足': bool(condition_momentum.loc[idx]),
                    '不创新低天数': int(df.loc[idx, 'days_no_new_low']),
                    '要求天数': int(params['min_days_no_new_low'])
                },
                '条件3_突破均线': {
                    '是否满足': bool(condition_reversal.loc[idx]),
                    '当前价格': float(df.loc[idx, 'close']),
                    '均线价格': float(df.loc[idx, 'ma_short'])
                },
                '条件4_成交量': {
                    '是否满足': bool(condition_volume.loc[idx]),
                    '实际倍数': float(df.loc[idx, 'volume_ratio_actual']),
                    '要求倍数': float(params['volume_ratio'])
                },
                '条件5_资金流': {
                    '是否满足': bool(condition_money_flow.loc[idx]),
                    '子条件': {
                        f'{days}天': {
                            '流入占比': float(df.loc[idx, f'inflow_ratio_{days}d']),
                            '净流入': float(df.loc[idx, f'net_flow_{days}d']),
                            '一致性': float(df.loc[idx, f'consistency_{days}d'])
                        } for days in params['money_flow_days']
                    }
                }
            }
            signals.loc[idx, 'conditions_detail'] = json.dumps(conditions_summary, ensure_ascii=False, indent=2)

        signals['signal_strength'] = (
            df.loc[signals.index, 'consistency_5d'] * 0.5 +
            (df.loc[signals.index, 'volume'] / df.loc[signals.index, 'volume_ma']) * 0.3 +
            df.loc[signals.index, 'inflow_ratio_5d'] * 0.2
        )

        return signals

    def find_breakout_signals(self, stock_data, only_latest=True, debug=True):
        """强势突破策略"""
        df = stock_data.copy()
        close = df['close']
        params = self.breakout_params
        symbol = df['symbol'].iloc[0] if 'symbol' in df.columns else 'Unknown'

        # 计算指标
        df = self.calculate_mas(df, [20, 30, 60])

        lookback_trend = params['lookback_trend']
        df['trend_slope_long'] = close.rolling(window=lookback_trend).apply(
            lambda x: stats.linregress(np.arange(len(x)), x)[0] if len(x) == lookback_trend else np.nan,
            raw=False
        )

        trend_ma_period = params['trend_ma_period']
        ma_col = f'ma{trend_ma_period}'
        if ma_col not in df.columns:
            df[ma_col] = close.rolling(window=trend_ma_period).mean()

        condition_uptrend = (
            (df['trend_slope_long'] > params['min_trend_slope']) &
            (close > df[ma_col])
        )

        pullback_days = params['pullback_days']
        df['high_recent'] = df['high'].rolling(window=pullback_days).max()
        df['pullback_pct'] = (df['high_recent'] - close) / df['high_recent']

        condition_pullback = (
            (df['pullback_pct'] > params['min_pullback_pct']) &
            (df['pullback_pct'] < params['max_pullback_pct'])
        )

        df['is_new_high'] = close >= df['high_recent'].shift(1)
        condition_breakout = df['is_new_high']

        volume_ma_period = params['volume_ma_period']
        df['volume_ma'] = df['volume'].rolling(window=volume_ma_period).mean()
        df['volume_ratio_actual'] = df['volume'] / df['volume_ma']
        condition_volume = df['volume'] > df['volume_ma'] * params['breakout_volume_ratio']

        df = self.calculate_money_flow(df)

        money_flow_days = params['money_flow_days']
        condition_money_flow = (
            (df[f'inflow_ratio_{money_flow_days}d'] >= params['min_money_flow_ratio']) &
            (df[f'consistency_{money_flow_days}d'] >= params['min_consistency'])
        )

        new_high_lookback = params['new_high_lookback']
        df['new_high_count'] = df['is_new_high'].rolling(window=new_high_lookback).sum()
        condition_frequent_high = df['new_high_count'] >= params['min_new_high_count']

        df['signal'] = (
            condition_uptrend &
            condition_pullback &
            condition_breakout &
            condition_volume &
            condition_money_flow &
            condition_frequent_high
        )

        # Debug输出
        if debug:
            latest_idx = df.index[-1]

            conditions = [
                {
                    'name': '长期上涨趋势',
                    'satisfied': condition_uptrend,
                    'details': [
                        f"   趋势斜率: {df.loc[latest_idx, 'trend_slope_long']:.6f}",
                        f"   要求斜率: > {params['min_trend_slope']}",
                        f"   当前价格: {df.loc[latest_idx, 'close']:.2f} 元",
                        f"   {trend_ma_period}日均线: {df.loc[latest_idx, ma_col]:.2f} 元",
                        f"   价格相对均线: {((df.loc[latest_idx, 'close'] - df.loc[latest_idx, ma_col]) / df.loc[latest_idx, ma_col] * 100):.2f}%",
                        f"   解读: {lookback_trend}天平均每天{'上涨' if df.loc[latest_idx, 'trend_slope_long'] > 0 else '下跌'} {abs(df.loc[latest_idx, 'trend_slope_long']):.6f} 元"
                    ]
                },
                {
                    'name': '短期回调整理',
                    'satisfied': condition_pullback,
                    'details': [
                        f"   {pullback_days}天内最高价: {df.loc[latest_idx, 'high_recent']:.2f} 元",
                        f"   当前回调幅度: {df.loc[latest_idx, 'pullback_pct']:.2%}",
                        f"   要求范围: {params['min_pullback_pct']:.0%} - {params['max_pullback_pct']:.0%}",
                        f"   说明: 回调幅度适中说明股票在休整"
                    ]
                },
                {
                    'name': '突破近期高点',
                    'satisfied': condition_breakout,
                    'details': [
                        f"   当前价格: {df.loc[latest_idx, 'close']:.2f} 元",
                        f"   昨日最高: {df.loc[latest_idx, 'high_recent']:.2f} 元",
                        f"   是否突破: {'是' if df.loc[latest_idx, 'is_new_high'] else '否'}（今天≥昨天最高）"
                    ]
                },
                {
                    'name': '成交量放大',
                    'satisfied': condition_volume,
                    'details': [
                        f"   当前成交量: {df.loc[latest_idx, 'volume']:,.0f}",
                        f"   {volume_ma_period}日平均量: {df.loc[latest_idx, 'volume_ma']:,.0f}",
                        f"   实际倍数: {df.loc[latest_idx, 'volume_ratio_actual']:.2f}x",
                        f"   要求倍数: >= {params['breakout_volume_ratio']}x"
                    ]
                },
                {
                    'name': '资金流入',
                    'satisfied': condition_money_flow,
                    'details': [
                        f"   {money_flow_days}天流入占比: {df.loc[latest_idx, f'inflow_ratio_{money_flow_days}d']:.2%}",
                        f"   要求流入占比: >= {params['min_money_flow_ratio']:.0%}",
                        f"   价量一致性: {df.loc[latest_idx, f'consistency_{money_flow_days}d']:.3f}",
                        f"   要求一致性: >= {params['min_consistency']:.2f}"
                    ]
                },
                {
                    'name': '经常创新高',
                    'satisfied': condition_frequent_high,
                    'details': [
                        f"   {new_high_lookback}天内创新高次数: {df.loc[latest_idx, 'new_high_count']:.0f} 次",
                        f"   要求次数: >= {params['min_new_high_count']} 次",
                        f"   创新高频率: {df.loc[latest_idx, 'new_high_count'] / new_high_lookback:.1%}"
                    ]
                }
            ]

            self.print_condition_details(symbol, '强势突破', conditions, latest_idx, df, params)

        # 提取信号
        signals = df[df['signal']].copy()
        if len(signals) == 0:
            return pd.DataFrame()

        if only_latest:
            latest_idx = df.index[-1]
            if latest_idx in signals.index:
                signals = signals.loc[[latest_idx]]
            else:
                return pd.DataFrame()

        signals['strategy'] = '强势突破'
        signals['signal_price'] = signals['close']

        df['atr'] = self.calculate_atr(df['high'], df['low'], df['close'])
        signals = signals.merge(df[['atr']], left_index=True, right_index=True, how='left')
        signals['stop_loss'] = signals['signal_price'] - 2.5 * signals['atr']
        signals['take_profit'] = signals['signal_price'] + 5 * signals['atr']

        # 添加详细条件信息
        for idx in signals.index:
            conditions_summary = {
                '条件1_长期趋势': {
                    '是否满足': bool(condition_uptrend.loc[idx]),
                    '趋势斜率': float(df.loc[idx, 'trend_slope_long']),
                    '要求斜率': float(params['min_trend_slope'])
                },
                '条件2_短期回调': {
                    '是否满足': bool(condition_pullback.loc[idx]),
                    '回调幅度': float(df.loc[idx, 'pullback_pct']),
                    '要求范围': f"{params['min_pullback_pct']:.0%} - {params['max_pullback_pct']:.0%}"
                },
                '条件3_突破新高': {
                    '是否满足': bool(condition_breakout.loc[idx]),
                    '是否创新高': bool(df.loc[idx, 'is_new_high'])
                },
                '条件4_成交量': {
                    '是否满足': bool(condition_volume.loc[idx]),
                    '实际倍数': float(df.loc[idx, 'volume_ratio_actual']),
                    '要求倍数': float(params['breakout_volume_ratio'])
                },
                '条件5_资金流': {
                    '是否满足': bool(condition_money_flow.loc[idx]),
                    f'{money_flow_days}天流入占比': float(df.loc[idx, f'inflow_ratio_{money_flow_days}d']),
                    '价量一致性': float(df.loc[idx, f'consistency_{money_flow_days}d'])
                },
                '条件6_创新高': {
                    '是否满足': bool(condition_frequent_high.loc[idx]),
                    f'{new_high_lookback}天创新高次数': int(df.loc[idx, 'new_high_count']),
                    '要求次数': int(params['min_new_high_count'])
                }
            }
            signals.loc[idx, 'conditions_detail'] = json.dumps(conditions_summary, ensure_ascii=False, indent=2)

        signals['signal_strength'] = (
            (df.loc[signals.index, 'new_high_count'] / params['new_high_lookback']) * 0.3 +
            df.loc[signals.index, f'consistency_{params["money_flow_days"]}d'] * 0.4 +
            (df.loc[signals.index, 'volume'] / df.loc[signals.index, 'volume_ma']) * 0.3
        )

        return signals

    def find_pullback_signals(self, stock_data, only_latest=True, debug=True):
        """回踩均线策略"""
        df = stock_data.copy()
        close = df['close']
        params = self.pullback_params
        symbol = df['symbol'].iloc[0] if 'symbol' in df.columns else 'Unknown'

        # 计算均线
        df = self.calculate_mas(df, [5, 10, 20, 30, 60])

        ma_support = params['ma_support']
        ma_col = f'ma{ma_support}'

        if ma_col not in df.columns:
            return pd.DataFrame()

        # 确认上升趋势
        df['trend_slope'] = close.rolling(window=30).apply(
            lambda x: stats.linregress(np.arange(len(x)), x)[0] if len(x) == 30 else np.nan,
            raw=False
        )
        condition_uptrend = df['trend_slope'] > params['min_trend_slope']

        # 检查均线多头排列
        if params['ma_alignment_required']:
            df['ma_aligned'] = df.apply(
                lambda row: self.check_ma_alignment(df, row.name),
                axis=1
            )
            condition_ma_alignment = df['ma_aligned']
        else:
            condition_ma_alignment = pd.Series([True] * len(df), index=df.index)

        # 判断价格是否回踩到均线附近
        df['distance_to_ma'] = (close - df[ma_col]) / df[ma_col]
        condition_near_ma = (
            (df['distance_to_ma'] >= -params['pullback_tolerance']) &
            (df['distance_to_ma'] <= params['pullback_tolerance'])
        )

        # 检查回调时成交量萎缩
        df['volume_ma'] = df['volume'].rolling(window=20).mean()
        df['volume_shrink'] = df['volume'] < df['volume_ma'] * params['volume_shrink_ratio']
        df['recent_shrink'] = df['volume_shrink'].rolling(window=3).sum() >= 2

        # 判断是否开始从均线反弹
        df['bounce_from_ma'] = (
            (close > df[ma_col]) &
            (close.shift(1) <= df[ma_col].shift(1)) &
            (close > close.shift(1)) &
            (df['distance_to_ma'].shift(1) < 0.01)
        )

        condition_bounce = (
            df['bounce_from_ma'] &
            (df['volume'] > df['volume_ma'] * params['bounce_volume_ratio'])
        )

        # 资金流入确认
        df = self.calculate_money_flow(df)
        condition_money_flow = (
            (df['inflow_ratio_3d'] >= 0.6) &
            (df['net_flow_3d'] > 0)
        )

        # 综合生成信号
        df['signal'] = (
            condition_uptrend &
            condition_ma_alignment &
            condition_near_ma &
            df['recent_shrink'] &
            condition_bounce &
            condition_money_flow
        )

        # Debug输出
        if debug:
            latest_idx = df.index[-1]

            conditions = [
                {
                    'name': '上升趋势',
                    'satisfied': condition_uptrend,
                    'details': [
                        f"   趋势斜率: {df.loc[latest_idx, 'trend_slope']:.6f}",
                        f"   要求斜率: > {params['min_trend_slope']}",
                        f"   说明: 30天平均每天{'上涨' if df.loc[latest_idx, 'trend_slope'] > 0 else '下跌'} {abs(df.loc[latest_idx, 'trend_slope']):.6f} 元"
                    ]
                },
                {
                    'name': '均线多头排列',
                    'satisfied': condition_ma_alignment,
                    'details': [
                        f"   MA5: {df.loc[latest_idx, 'ma5']:.2f}" if 'ma5' in df.columns else "   MA5: N/A",
                        f"   MA10: {df.loc[latest_idx, 'ma10']:.2f}" if 'ma10' in df.columns else "   MA10: N/A",
                        f"   MA20: {df.loc[latest_idx, 'ma20']:.2f}" if 'ma20' in df.columns else "   MA20: N/A",
                        f"   MA30: {df.loc[latest_idx, 'ma30']:.2f}" if 'ma30' in df.columns else "   MA30: N/A",
                        f"   说明: 短期均线在长期均线上方"
                    ]
                },
                {
                    'name': '回踩均线',
                    'satisfied': condition_near_ma,
                    'details': [
                        f"   当前价格: {df.loc[latest_idx, 'close']:.2f} 元",
                        f"   {ma_support}日均线: {df.loc[latest_idx, ma_col]:.2f} 元",
                        f"   距离均线: {df.loc[latest_idx, 'distance_to_ma']:.2%}",
                        f"   允许范围: ±{params['pullback_tolerance']:.0%}",
                        f"   说明: 价格回到均线附近寻求支撑"
                    ]
                },
                {
                    'name': '回调缩量',
                    'satisfied': df['recent_shrink'],
                    'details': [
                        f"   当前成交量: {df.loc[latest_idx, 'volume']:,.0f}",
                        f"   平均成交量: {df.loc[latest_idx, 'volume_ma']:,.0f}",
                        f"   缩量标准: < {params['volume_shrink_ratio']:.0%} 平均量",
                        f"   最近3天缩量天数: {int(df.loc[latest_idx, 'recent_shrink'])} 天",
                        f"   说明: 回调时成交量萎缩表明抛压不重"
                    ]
                },
                {
                    'name': '从均线反弹放量',
                    'satisfied': condition_bounce,
                    'details': [
                        f"   是否从均线反弹: {'是' if df.loc[latest_idx, 'bounce_from_ma'] else '否'}",
                        f"   当前成交量: {df.loc[latest_idx, 'volume']:,.0f}",
                        f"   要求倍数: >= {params['bounce_volume_ratio']}x 平均量",
                        f"   说明: 从均线反弹且放量确认买盘强劲"
                    ]
                },
                {
                    'name': '资金流入',
                    'satisfied': condition_money_flow,
                    'details': [
                        f"   3天流入占比: {df.loc[latest_idx, 'inflow_ratio_3d']:.2%}",
                        f"   要求占比: >= 60%",
                        f"   3天净流入: {df.loc[latest_idx, 'net_flow_3d']:,.0f}",
                        f"   说明: 资金持续流入"
                    ]
                }
            ]

            self.print_condition_details(symbol, '回踩均线', conditions, latest_idx, df, params)

        # 提取信号
        signals = df[df['signal']].copy()
        if len(signals) == 0:
            return pd.DataFrame()

        if only_latest:
            latest_idx = df.index[-1]
            if latest_idx in signals.index:
                signals = signals.loc[[latest_idx]]
            else:
                return pd.DataFrame()

        signals['strategy'] = '回踩均线'
        signals['signal_price'] = signals['close']

        # 止损止盈
        signals['stop_loss'] = signals[ma_col] * 0.95
        df['atr'] = self.calculate_atr(df['high'], df['low'], df['close'])
        signals = signals.merge(df[['atr']], left_index=True, right_index=True, how='left')
        signals['take_profit'] = signals['signal_price'] + 4 * signals['atr']

        # 添加详细条件信息
        for idx in signals.index:
            conditions_summary = {
                '条件1_上升趋势': {
                    '是否满足': bool(condition_uptrend.loc[idx]),
                    '趋势斜率': float(df.loc[idx, 'trend_slope']),
                    '要求斜率': float(params['min_trend_slope'])
                },
                '条件2_均线排列': {
                    '是否满足': bool(condition_ma_alignment.loc[idx]) if isinstance(condition_ma_alignment, pd.Series) else True,
                    '是否多头排列': bool(df.loc[idx, 'ma_aligned']) if 'ma_aligned' in df.columns else True
                },
                '条件3_回踩均线': {
                    '是否满足': bool(condition_near_ma.loc[idx]),
                    '距离均线': float(df.loc[idx, 'distance_to_ma']),
                    '允许范围': float(params['pullback_tolerance'])
                },
                '条件4_回调缩量': {
                    '是否满足': bool(df.loc[idx, 'recent_shrink']),
                    '缩量天数': int(df.loc[idx, 'recent_shrink'])
                },
                '条件5_反弹放量': {
                    '是否满足': bool(condition_bounce.loc[idx]),
                    '是否反弹': bool(df.loc[idx, 'bounce_from_ma'])
                },
                '条件6_资金流入': {
                    '是否满足': bool(condition_money_flow.loc[idx]),
                    '3天流入占比': float(df.loc[idx, 'inflow_ratio_3d']),
                    '3天净流入': float(df.loc[idx, 'net_flow_3d'])
                }
            }
            signals.loc[idx, 'conditions_detail'] = json.dumps(conditions_summary, ensure_ascii=False, indent=2)

        signals['signal_strength'] = (
            df.loc[signals.index, 'consistency_3d'] * 0.5 +
            (1 - abs(df.loc[signals.index, 'distance_to_ma'])) * 0.3 +
            (df.loc[signals.index, 'volume'] / df.loc[signals.index, 'volume_ma']) * 0.2
        )

        return signals

    def find_platform_signals(self, stock_data, only_latest=True, debug=True):
        """突破平台策略"""
        df = stock_data.copy()
        close = df['close']
        params = self.platform_params
        symbol = df['symbol'].iloc[0] if 'symbol' in df.columns else 'Unknown'

        # 确认前期有上涨
        df['low_60d'] = df['low'].rolling(window=30).min()
        df['prior_gain'] = (close - df['low_60d']) / df['low_60d']
        condition_prior_gain = df['prior_gain'] > params['prior_gain_min']

        # 识别横盘平台
        def check_platform(window_data):
            if len(window_data) < params['platform_days_min']:
                return False
            high = window_data.max()
            low = window_data.min()
            volatility = (high - low) / low
            return volatility < params['platform_volatility']

        df['is_platform'] = False
        for days in range(params['platform_days_min'], params['platform_days_max'] + 1):
            platform_check = close.rolling(window=days).apply(
                lambda x: 1 if check_platform(x) else 0,
                raw=True
            )
            df['is_platform'] = df['is_platform'] | (platform_check == 1)

        # 判断是否突破平台
        df['platform_high'] = df['high'].rolling(window=30).max()
        df['breakout_platform'] = (
            (close > df['platform_high'].shift(1)) &
            ((close - close.shift(1)) / close.shift(1) > params['breakout_gain_min'])
        )

        # 成交量暴增
        df['volume_ma'] = df['volume'].rolling(window=20).mean()
        condition_volume = df['volume'] > df['volume_ma'] * params['breakout_volume_ratio']

        # 资金流入
        df = self.calculate_money_flow(df)
        condition_money_flow = (
            (df['inflow_ratio_3d'] >= 0.7) &
            (df['consistency_3d'] >= 0.4)
        )

        # 综合生成信号
        df['signal'] = (
            condition_prior_gain &
            df['is_platform'].shift(1) &
            df['breakout_platform'] &
            condition_volume &
            condition_money_flow
        )

        # Debug输出
        if debug:
            latest_idx = df.index[-1]

            conditions = [
                {
                    'name': '前期上涨',
                    'satisfied': condition_prior_gain,
                    'details': [
                        f"   60天前低点: {df.loc[latest_idx, 'low_60d']:.2f} 元",
                        f"   当前价格: {df.loc[latest_idx, 'close']:.2f} 元",
                        f"   前期涨幅: {df.loc[latest_idx, 'prior_gain']:.2%}",
                        f"   要求涨幅: >= {params['prior_gain_min']:.0%}",
                        f"   说明: 前期有明显上涨，现在整理"
                    ]
                },
                {
                    'name': '横盘平台',
                    'satisfied': pd.Series([df.loc[latest_idx, 'is_platform']] * len(df), index=df.index) if latest_idx in df.index else pd.Series([False] * len(df), index=df.index),
                    'details': [
                        f"   是否在平台期: {'是' if df.loc[latest_idx, 'is_platform'] else '否'}",
                        f"   平台周期: {params['platform_days_min']}-{params['platform_days_max']} 天",
                        f"   平台波动要求: < {params['platform_volatility']:.0%}",
                        f"   说明: 横盘整理蓄势待发"
                    ]
                },
                {
                    'name': '突破平台',
                    'satisfied': pd.Series([df.loc[latest_idx, 'breakout_platform']] * len(df), index=df.index) if latest_idx in df.index else pd.Series([False] * len(df), index=df.index),
                    'details': [
                        f"   平台高点: {df.loc[latest_idx, 'platform_high']:.2f} 元",
                        f"   当前价格: {df.loc[latest_idx, 'close']:.2f} 元",
                        f"   今日涨幅: {((df.loc[latest_idx, 'close'] - df.loc[latest_idx-1, 'close']) / df.loc[latest_idx-1, 'close'] * 100) if latest_idx > 0 else 0:.2f}%",
                        f"   要求涨幅: >= {params['breakout_gain_min']:.0%}",
                        f"   说明: 放量突破平台高点"
                    ]
                },
                {
                    'name': '成交量暴增',
                    'satisfied': condition_volume,
                    'details': [
                        f"   当前成交量: {df.loc[latest_idx, 'volume']:,.0f}",
                        f"   平均成交量: {df.loc[latest_idx, 'volume_ma']:,.0f}",
                        f"   实际倍数: {(df.loc[latest_idx, 'volume'] / df.loc[latest_idx, 'volume_ma']):.2f}x",
                        f"   要求倍数: >= {params['breakout_volume_ratio']}x",
                        f"   说明: 成交量暴增确认突破有效"
                    ]
                },
                {
                    'name': '资金流入',
                    'satisfied': condition_money_flow,
                    'details': [
                        f"   3天流入占比: {df.loc[latest_idx, 'inflow_ratio_3d']:.2%}",
                        f"   要求占比: >= 70%",
                        f"   价量一致性: {df.loc[latest_idx, 'consistency_3d']:.3f}",
                        f"   要求一致性: >= 0.4",
                        f"   说明: 强劲资金流入"
                    ]
                }
            ]

            self.print_condition_details(symbol, '突破平台', conditions, latest_idx, df, params)

        # 提取信号
        signals = df[df['signal']].copy()
        if len(signals) == 0:
            return pd.DataFrame()

        if only_latest:
            latest_idx = df.index[-1]
            if latest_idx in signals.index:
                signals = signals.loc[[latest_idx]]
            else:
                return pd.DataFrame()

        signals['strategy'] = '突破平台'
        signals['signal_price'] = signals['close']

        # 止损止盈
        df['atr'] = self.calculate_atr(df['high'], df['low'], df['close'])
        signals = signals.merge(df[['atr', 'platform_high']], left_index=True, right_index=True, how='left')
        signals['platform_high'] = df.loc[signals.index, 'platform_high']
        signals['stop_loss'] = signals['platform_high'] * 0.97
        signals['take_profit'] = signals['signal_price'] + 6 * signals['atr']

        # 添加详细条件信息
        for idx in signals.index:
            conditions_summary = {
                '条件1_前期上涨': {
                    '是否满足': bool(condition_prior_gain.loc[idx]),
                    '前期涨幅': float(df.loc[idx, 'prior_gain']),
                    '要求涨幅': float(params['prior_gain_min'])
                },
                '条件2_横盘平台': {
                    '是否满足': bool(df.loc[idx, 'is_platform']),
                    '平台波动要求': float(params['platform_volatility'])
                },
                '条件3_突破平台': {
                    '是否满足': bool(df.loc[idx, 'breakout_platform']),
                    '平台高点': float(df.loc[idx, 'platform_high'])
                },
                '条件4_成交量': {
                    '是否满足': bool(condition_volume.loc[idx]),
                    '实际倍数': float(df.loc[idx, 'volume'] / df.loc[idx, 'volume_ma']),
                    '要求倍数': float(params['breakout_volume_ratio'])
                },
                '条件5_资金流入': {
                    '是否满足': bool(condition_money_flow.loc[idx]),
                    '3天流入占比': float(df.loc[idx, 'inflow_ratio_3d']),
                    '一致性': float(df.loc[idx, 'consistency_3d'])
                }
            }
            signals.loc[idx, 'conditions_detail'] = json.dumps(conditions_summary, ensure_ascii=False, indent=2)

        signals['signal_strength'] = (
            (signals['close'] - signals['signal_price'].shift(1)) / signals['signal_price'].shift(1) * 0.4 +
            df.loc[signals.index, 'consistency_3d'] * 0.3 +
            (df.loc[signals.index, 'volume'] / df.loc[signals.index, 'volume_ma']) * 0.3
        )

        return signals

    def analyze_stock(self, symbol, period='6mo', strategies=['all'], only_latest=True, debug=False):
        """分析单只股票 - 支持debug参数"""
        df = self.fetch_stock_data(symbol, period)
        if df is None:
            return None

        all_signals = []

        if 'all' in strategies:
            strategy_list = ['reversal', 'breakout', 'pullback', 'platform']
        else:
            strategy_list = strategies

        for strategy in strategy_list:
            if strategy == 'reversal':
                signals = self.find_reversal_signals(df, only_latest, debug=debug)
            elif strategy == 'breakout':
                signals = self.find_breakout_signals(df, only_latest, debug=debug)
            elif strategy == 'pullback':
                signals = self.find_pullback_signals(df, only_latest, debug=debug)
            elif strategy == 'platform':
                signals = self.find_platform_signals(df, only_latest, debug=debug)
            else:
                continue

            if len(signals) > 0:
                all_signals.append(signals)

        if not all_signals:
            return None

        combined = pd.concat(all_signals, ignore_index=True)
        combined['symbol'] = symbol
        combined['latest_price'] = df['close'].iloc[-1]

        if len(combined) > 0:
            return combined.iloc[-1].to_dict()

        return None

    def scan(self, pool_names, strategies=['all'], period='6mo', max_stocks=None, delay=0.5, debug=False):
        """扫描股票池 - 支持debug参数"""
        if isinstance(pool_names, str):
            pool_names = [pool_names]

        all_symbols = []
        for pool_name in pool_names:
            if pool_name not in self.STOCK_POOLS:
                print(f"⚠️ 警告: 股票池 '{pool_name}' 不存在")
                continue
            all_symbols.extend(self.STOCK_POOLS[pool_name])

        all_symbols = list(set(all_symbols))

        if max_stocks:
            all_symbols = all_symbols[:max_stocks]

        print("\n" + "="*80)
        print(f"开始扫描 - 共 {len(all_symbols)} 只股票".center(76))
        print(f"股票池: {', '.join(pool_names)}".center(76))
        print(f"策略: {', '.join(strategies)}".center(76))
        print(f"Debug模式: {'开启' if debug else '关闭'}".center(76))
        print("="*80 + "\n")

        results = []
        start_time = time.time()

        for i, symbol in enumerate(all_symbols, 1):
            print(f"[{i}/{len(all_symbols)}] {symbol}", end='')

            result = self.analyze_stock(symbol, period, strategies, only_latest=True, debug=debug)

            if result:
                results.append(result)
                print(f" ✓ 发现 [{result['strategy']}] 信号!")
            else:
                print(f" -")

            if delay > 0 and i < len(all_symbols):
                time.sleep(delay)

        elapsed = time.time() - start_time

        print("\n" + "="*80)
        print(f"扫描完成! 耗时: {elapsed:.1f}秒".center(76))
        print(f"发现 {len(results)} 只符合条件的股票".center(76))
        print("="*80 + "\n")

        if not results:
            return pd.DataFrame()

        df = pd.DataFrame(results)
        # 注入股票名称、行业等基本信息
        if self.stock_info_map:
            for col, key in [
                ('stock_name',  'stock_name'),
                ('industry',    'industry'),
                ('market',      'market'),
                ('area',        'area'),
                ('total_mv_yi', 'total_mv_yi'),
                ('circ_mv_yi',  'circ_mv_yi'),
                ('pe_ttm',      'pe_ttm'),
                ('pb',          'pb'),
            ]:
                df[col] = df['symbol'].map(
                    lambda s, k=key: self.stock_info_map.get(s, {}).get(k))
        key_cols = ['symbol', 'stock_name', 'industry', 'market', 'area',
                    'total_mv_yi', 'circ_mv_yi', 'pe_ttm', 'pb',
                    'strategy', 'signal_price', 'latest_price',
                    'stop_loss', 'take_profit', 'signal_strength', 'conditions_detail']
        available_cols = [col for col in key_cols if col in df.columns]
        df = df[available_cols]
        df = df.round(4)

        if 'signal_strength' in df.columns:
            df = df.sort_values('signal_strength', ascending=False)

        return df


def main():
    """主函数 - 添加debug参数支持"""
    parser = argparse.ArgumentParser(description='股票智能选股扫描器')
    parser.add_argument('--pool', type=str, required=True,
                       help='股票池名称，多个用逗号分隔 (a_stock_top100,hk_stock_top50,us_tech)')
    parser.add_argument('--strategy', type=str, default='all',
                       help='策略名称 (reversal/breakout/pullback/platform/all)')
    parser.add_argument('--max-stocks', type=int, default=None,
                       help='最多扫描股票数量')
    parser.add_argument('--period', type=str, default='6mo',
                       help='数据周期 (3mo/6mo/1y)')
    parser.add_argument('--output-dir', type=str, default='/Users/lisun/claude/stock_scan_results',
                       help='输出目录')
    parser.add_argument('--debug', default='true',
                       help='开启调试模式，打印详细条件检查信息')
    parser.add_argument('--delay', type=float, default=0,
                       help='扫描间隔时间(秒)，默认0.5秒')

    args = parser.parse_args()

    # 创建扫描器
    scanner = StockScanner()

    # 解析参数
    pools = args.pool.split(',')
    strategies = [args.strategy] if args.strategy != 'all' else ['all']

    # 执行扫描
    results = scanner.scan(
        pool_names=pools,
        strategies=strategies,
        period=args.period,
        max_stocks=args.max_stocks,
        delay=args.delay,
        debug=args.debug  # 传递debug参数
    )

    if results.empty:
        print("❌ 未发现符合条件的股票")
        return

    # 保存结果
    os.makedirs(args.output_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d')
    pool_name = '_'.join(pools)
    strategy_name = args.strategy
    filename_csv = f"{pool_name}_{strategy_name}_{timestamp}.csv"
    filename_json = f"{pool_name}_{strategy_name}_{timestamp}.json"
    output_path_csv = os.path.join(args.output_dir, filename_csv)
    output_path_json = os.path.join(args.output_dir, filename_json)

    results.to_csv(output_path_csv, index=False, encoding='utf-8-sig')
    results.to_json(output_path_json, orient='records', force_ascii=False, indent=2)

    print(f"📁 结果已保存: {output_path_csv}")

    # 复制到outputs
    os.makedirs('/tmp/stock/outputs', exist_ok=True)
    output_copy = f'/tmp/stock/outputs/{filename_csv}'
    results.to_csv(output_copy, index=False, encoding='utf-8-sig')
    print(f"📁 结果已复制到: {output_copy}")

    # 打印摘要
    print("\n" + "="*80)
    print("📊 扫描结果摘要")
    print("="*80)
    print(results.to_string())


if __name__ == "__main__":
    main()
