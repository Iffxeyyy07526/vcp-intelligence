from scanner.run import _expected_previous_session, _market_closed

def test_christmas_weekend_previous_session_uses_december_24():
    holiday_file = "data/market_holidays.csv"
    assert _expected_previous_session("2026-12-27", "NSE", holiday_file) == "2026-12-24"
    assert _expected_previous_session("2026-12-27", "BSE", holiday_file) == "2026-12-24"

def test_christmas_is_market_closed():
    assert _market_closed("2026-12-25", "data/market_holidays.csv") is True
