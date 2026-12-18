"""ReplayDataset evaluation window and warm-up load."""

import pandas as pd

from research.swinging.tcp_dataset import _eval_bar_bounds


def _five_frame(n: int, start: str = "2024-01-01") -> pd.DataFrame:
    times = pd.date_range(start, periods=n, freq="5min", tz="UTC")
    return pd.DataFrame(
        {
            "time": times,
            "open": 1.0,
            "high": 1.1,
            "low": 0.9,
            "close": 1.0,
            "volume": 100.0,
        }
    )


def test_eval_bar_bounds_middle_window() -> None:
    five = _five_frame(100)
    start = pd.Timestamp(five["time"].iloc[20]).tz_convert("UTC")
    end = pd.Timestamp(five["time"].iloc[40]).tz_convert("UTC")
    lo, hi = _eval_bar_bounds(five, eval_start=start, eval_end=end)
    assert lo == 20
    assert hi == 40