import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import pandas as pd
import indicators as ind
import backtest as bt
from research_breakout import breakout_signal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
d = pd.read_csv(os.path.join(ROOT, "data", "btc_h1.csv"), parse_dates=["ts"]).sort_values("ts").reset_index(drop=True)
d = ind.add_all(d)
sig = breakout_signal(d, look=10, sl_atr=2.0, rr=4.0)

print("cost   trades   PF    expR     final(1.4%)    maxDD")
for c in (12, 14, 16, 18, 20, 25):
    tr, s = bt.run_backtest(d, sig, bt.BTConfig(risk_pct=0.014, cost_bps=c, max_leverage=10))
    eq, peak, mdd = 1000.0, 1000.0, 0.0
    for r in tr.r.values:
        eq *= 1 + r * 0.014
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    print("{:3d}bp  {:6d}  {:.2f}  {:+.3f}   {:>10}   {:6.1f}%".format(
        c, len(tr), s["profit_factor"], s["expectancy_r"], "${:,.0f}".format(eq), mdd * 100))
