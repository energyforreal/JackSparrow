"""Report comparison."""

from research.swinging.tcp_compare import compare_reports


def test_compare_reports_summary_delta() -> None:
    baseline = {
        "window": {"start": "2024-01-01", "end": "2024-06-01"},
        "summary": {"trades": 40, "expectancy_r": 0.1, "max_drawdown_r": 2.0},
        "funnel": {"breakouts": 10},
    }
    candidate = {
        "window": {"start": "2024-01-01", "end": "2024-06-01"},
        "summary": {"trades": 50, "expectancy_r": 0.2, "max_drawdown_r": 1.5},
        "funnel": {"breakouts": 12},
    }
    diff = compare_reports(baseline, candidate)
    assert diff["summary"]["expectancy_r"]["delta"] == 0.1
    assert diff["funnel"]["breakouts"]["delta"] == 2