from __future__ import annotations
import numpy as np
import pandas as pd

CONDITION_NAMES = [
 "1_weekly_ema13_gt_ema26", "2_weekly_ema26_gt_sma50",
 "3_weekly_sma40_gt_sma40_5w_ago", "4_daily_close_gte_weekly_min_50_low_x1_3",
 "5_daily_close_gte_weekly_max_50_high_x0_75", "6_daily_ema13_20d_ago_gt_weekly_ema26_20w_ago",
 "7_weekly_sma40_5w_ago_gt_10w_ago", "8_daily_close_gt_daily_sma50",
 "9_weekly_wma8_minus_sma8_scaled_lt_0_5", "10_daily_close_gt_10"
]

def wma(series: pd.Series, window: int) -> pd.Series:
    weights = np.arange(1, window + 1, dtype=float)
    return series.rolling(window, min_periods=window).apply(lambda x: np.dot(x, weights) / weights.sum(), raw=True)

def weekly_from_daily(daily: pd.DataFrame) -> pd.DataFrame:
    """Friday-labelled weeks; only fully completed Friday-ending weeks are returned by caller."""
    d = daily.sort_index()
    return d.resample("W-FRI", label="right", closed="right").agg({
        "Open":"first", "High":"max", "Low":"min", "Close":"last", "Volume":"sum"
    }).dropna(subset=["Close"])

def completed_weekly_from_daily(daily: pd.DataFrame, holiday_dates: set[str] | None = None) -> pd.DataFrame:
    w_all=weekly_from_daily(daily)
    if daily is None or daily.empty: return w_all.iloc[0:0]
    last_day=pd.to_datetime(daily.index[-1]).date(); holiday_dates=holiday_dates or set()
    w=w_all.loc[w_all.index <= pd.Timestamp(last_day)]
    if len(w_all) and w_all.index[-1].date() > last_day:
        week_end=w_all.index[-1].date(); remaining=[]; cursor=last_day+pd.Timedelta(days=1)
        while cursor<=week_end:
            if cursor.weekday()<5: remaining.append(cursor.isoformat())
            cursor += pd.Timedelta(days=1)
        if remaining and all(day in holiday_dates for day in remaining): w=pd.concat([w,w_all.tail(1)])
    return w

def evaluate_conditions(*, we13, we26, ws50, ws40_now, ws40_5w, ws40_10w, close_now, c4_level, c5_level, de13_20d, we26_20w, ds50, wwma8, wsma8) -> dict:
    """Pure ten-condition evaluator, exposed for independent formula unit tests."""
    return {
      CONDITION_NAMES[0]: bool(we13 > we26),
      CONDITION_NAMES[1]: bool(we26 > ws50),
      CONDITION_NAMES[2]: bool(ws40_now > ws40_5w),
      CONDITION_NAMES[3]: bool(close_now >= c4_level),
      CONDITION_NAMES[4]: bool(close_now >= c5_level),
      CONDITION_NAMES[5]: bool(de13_20d > we26_20w),
      CONDITION_NAMES[6]: bool(ws40_5w > ws40_10w),
      CONDITION_NAMES[7]: bool(close_now > ds50),
      CONDITION_NAMES[8]: bool(((wwma8 - wsma8) * 6 / 29) < 0.5),
      CONDITION_NAMES[9]: bool(close_now > 10),
    }

def evaluate_vcp(daily: pd.DataFrame, holiday_dates: set[str] | None = None) -> dict:
    required = {"Open", "High", "Low", "Close", "Volume"}
    if daily is None or daily.empty or not required.issubset(daily.columns):
        return {"eligible":False,"passed":0,"total":10,"error":"Missing OHLCV data","conditions":{n:False for n in CONDITION_NAMES}}
    d = daily[list(required)].copy().sort_index()
    d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
    d = d[~d.index.duplicated(keep="last")].dropna(subset=["Close"])
    w = completed_weekly_from_daily(d,holiday_dates)
    if len(d) < 150 or len(w) < 60:
        return {"eligible":False,"passed":0,"total":10,"error":f"Insufficient completed history: daily={len(d)}, weekly={len(w)}","conditions":{n:False for n in CONDITION_NAMES}}
    dc, wc, wl, wh = d.Close, w.Close, w.Low, w.High
    de13 = dc.ewm(span=13, adjust=False, min_periods=13).mean()
    ds50 = dc.rolling(50, min_periods=50).mean()
    we13 = wc.ewm(span=13, adjust=False, min_periods=13).mean()
    we26 = wc.ewm(span=26, adjust=False, min_periods=26).mean()
    ws40, ws50 = wc.rolling(40).mean(), wc.rolling(50).mean()
    wwma8, wsma8 = wma(wc, 8), wc.rolling(8).mean()
    # Literal transcription: Min(50, Low*1.3), Max(50, High*0.75).
    c4 = (wl * 1.3).rolling(50).min()
    c5 = (wh * .75).rolling(50).max()
    values = [we13.iloc[-1],we26.iloc[-1],ws50.iloc[-1],ws40.iloc[-1],c4.iloc[-1],c5.iloc[-1],
              de13.iloc[-21],we26.iloc[-21],ds50.iloc[-1],wwma8.iloc[-1],wsma8.iloc[-1],ws40.iloc[-6],ws40.iloc[-11]]
    if any(pd.isna(x) for x in values):
        return {"eligible":False,"passed":0,"total":10,"error":"Indicator warm-up produced NaN","conditions":{n:False for n in CONDITION_NAMES}}
    close = float(dc.iloc[-1])
    checks = evaluate_conditions(we13=we13.iloc[-1],we26=we26.iloc[-1],ws50=ws50.iloc[-1],
      ws40_now=ws40.iloc[-1],ws40_5w=ws40.iloc[-6],ws40_10w=ws40.iloc[-11],close_now=close,
      c4_level=c4.iloc[-1],c5_level=c5.iloc[-1],de13_20d=de13.iloc[-21],we26_20w=we26.iloc[-21],
      ds50=ds50.iloc[-1],wwma8=wwma8.iloc[-1],wsma8=wsma8.iloc[-1])
    passed = sum(checks.values())
    return {"eligible":passed==10,"passed":passed,"total":10,"close":close,"as_of":d.index[-1].date().isoformat(),
      "conditions":checks,"metrics":{"weekly_ema13":float(we13.iloc[-1]),"weekly_ema26":float(we26.iloc[-1]),
      "weekly_sma50":float(ws50.iloc[-1]),"weekly_sma40":float(ws40.iloc[-1]),"daily_ema13_20d_ago":float(de13.iloc[-21]),
      "weekly_ema26_20w_ago":float(we26.iloc[-21]),"daily_sma50":float(ds50.iloc[-1]),
      "weekly_wma8":float(wwma8.iloc[-1]),"weekly_sma8":float(wsma8.iloc[-1]),
      "vcp_bracket_value":float((wwma8.iloc[-1]-wsma8.iloc[-1])*6/29),"condition4_level":float(c4.iloc[-1]),
      "condition5_level":float(c5.iloc[-1]),"completed_week_ending":w.index[-1].date().isoformat()}}
