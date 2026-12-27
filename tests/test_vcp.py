import numpy as np
import pandas as pd
import pytest
from scanner.vcp import evaluate_vcp, weekly_from_daily, wma, evaluate_conditions, CONDITION_NAMES
from scanner.market_data import MarketDataResult, completed_daily_bars

def _args():
    return dict(we13=12,we26=10,ws50=9,ws40_now=12,ws40_5w=10,ws40_10w=8,
      close_now=100,c4_level=90,c5_level=95,de13_20d=110,we26_20w=100,ds50=90,wwma8=100,wsma8=99)

def test_all_ten_conditions_pass_independently():
    result=evaluate_conditions(**_args())
    assert len(result)==10 and all(result.values())

def test_each_condition_can_fail_independently():
    # Change only the two operands relevant to each numbered predicate.
    mutations=[{"we13":8},{"we26":8},{"ws40_now":8},{"close_now":80},{"close_now":80},
      {"de13_20d":90},{"ws40_5w":7},{"close_now":90},{"wwma8":110},{"close_now":10}]
    for key,change in zip(CONDITION_NAMES,mutations):
        args=_args(); args.update(change)
        assert evaluate_conditions(**args)[key] is False, key

def test_wma_uses_linear_ascending_weights():
    s=pd.Series([1.,2.,3.])
    assert wma(s,3).iloc[-1]==pytest.approx((1+4+9)/6)

def test_weekly_ohlcv_aggregation():
    idx=pd.to_datetime(["2026-01-05","2026-01-06","2026-01-09"])
    d=pd.DataFrame({"Open":[10,11,12],"High":[12,14,15],"Low":[9,10,11],"Close":[11,13,14],"Volume":[1,2,3]},index=idx)
    w=weekly_from_daily(d).iloc[-1]
    assert w.Open==10 and w.High==15 and w.Low==9 and w.Close==14 and w.Volume==6

def test_market_data_result_defaults_to_tejhq_provider():\n    result = MarketDataResult("NSE:TEST", pd.DataFrame())\n    assert result.provider == "tejhq-hybrid-eod"\n\ndef test_incomplete_current_day_is_excluded():
    idx=pd.to_datetime(["2026-01-02","2026-01-05"])
    d=pd.DataFrame({"Close":[1,2]},index=idx)
    assert list(completed_daily_bars(d,as_of=pd.Timestamp("2026-01-05").date()).Close)==[1]

def test_insufficient_history_fails_closed():
    idx=pd.bdate_range("2023-01-01",periods=80)
    d=pd.DataFrame({"Open":np.arange(80)+100,"High":np.arange(80)+102,"Low":np.arange(80)+98,"Close":np.arange(80)+101,"Volume":10000},index=idx)
    result=evaluate_vcp(d)
    assert result["eligible"] is False and "Insufficient" in result["error"]

def test_missing_data_fails_closed():
    assert evaluate_vcp(pd.DataFrame())["eligible"] is False

def test_week_ending_on_exchange_holiday_is_completed():
    idx=pd.bdate_range("2024-01-01",periods=420)
    # Treat the final Friday as an exchange holiday; the prior Thursday closes the week.
    last=idx[-1]
    if last.weekday()!=4:
        idx=pd.bdate_range("2024-01-01",periods=421)
        last=idx[-1]
    if last.weekday()!=4:
        pytest.skip("fixture did not end on Friday")
    idx=idx[:-1]
    values=np.linspace(100,200,len(idx))
    d=pd.DataFrame({"Open":values,"High":values+2,"Low":values-2,"Close":values+1,"Volume":1000},index=idx)
    prior=evaluate_vcp(d)
    holiday=evaluate_vcp(d,holiday_dates={last.date().isoformat()})
    assert holiday.get("metrics",{}).get("completed_week_ending")==last.date().isoformat()
    assert prior.get("metrics",{}).get("completed_week_ending")!=last.date().isoformat()

def test_strict_and_inclusive_operators_at_boundaries():
    args=_args(); args["close_now"]=args["c4_level"]
    assert evaluate_conditions(**args)[CONDITION_NAMES[3]] is True  # >=
    args["close_now"]=args["c5_level"]
    assert evaluate_conditions(**args)[CONDITION_NAMES[4]] is True  # >=
    args=_args(); args["close_now"]=args["ds50"]
    assert evaluate_conditions(**args)[CONDITION_NAMES[7]] is False # >
    args=_args(); args["close_now"]=10
    assert evaluate_conditions(**args)[CONDITION_NAMES[9]] is False # > 10
    args=_args(); args["wwma8"]=args["wsma8"]+(29/12)
    assert evaluate_conditions(**args)[CONDITION_NAMES[8]] is False # < 0.5
