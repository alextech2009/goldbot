from unittest.mock import Mock, patch

import pytest
import requests

from news.calendar_client import CalendarFetchError, fetch_calendar_rows

# A trimmed sample of the real feed's actual shape (checked against the live
# CSV directly, not assumed — see news/models.py's CalendarEvent docstring).
SAMPLE_CSV = (
    "id,date,uk_time,datetime_uk,local_time,local_tz,country,currency,event,"
    "title,detail,impact,status,pairs,gold_relevant,source_url,forexuro_guide\n"
    "au-cpi-2026-10-28,2026-10-28,00:30,2026-10-28T00:30:00+00:00,11:30,"
    "Australia/Sydney,Australia,AUD,au-cpi,Australia CPI inflation (monthly),"
    "September 2026 data,high,confirmed,AUD/USD,no,"
    "https://www.abs.gov.au/cpi,https://forexuro.com/economic-calendar\n"
    "fomc-2026-10-28,2026-10-28,18:00,2026-10-28T18:00:00+00:00,14:00,"
    "America/New_York,United States,USD,fomc,FOMC rate decision,,high,"
    "confirmed,\"EUR/USD GBP/USD USD/JPY XAU/USD\",yes,"
    "https://www.federalreserve.gov,https://forexuro.com/fomc\n"
)


@patch("news.calendar_client.requests.get")
def test_returns_parsed_rows_on_success(mock_get):
    mock_get.return_value = Mock(status_code=200, text=SAMPLE_CSV)
    rows = fetch_calendar_rows()
    assert len(rows) == 2
    assert rows[0]["id"] == "au-cpi-2026-10-28"
    assert rows[1]["pairs"] == "EUR/USD GBP/USD USD/JPY XAU/USD"
    assert rows[1]["gold_relevant"] == "yes"


@patch("news.calendar_client.requests.get")
def test_raises_on_non_200(mock_get):
    mock_get.return_value = Mock(status_code=500)
    with pytest.raises(CalendarFetchError):
        fetch_calendar_rows()


@patch("news.calendar_client.requests.get")
def test_raises_on_network_error(mock_get):
    mock_get.side_effect = requests.Timeout("timed out")
    with pytest.raises(CalendarFetchError):
        fetch_calendar_rows()


@patch("news.calendar_client.requests.get")
def test_raises_when_expected_columns_are_missing(mock_get):
    mock_get.return_value = Mock(status_code=200, text="foo,bar\n1,2\n")
    with pytest.raises(CalendarFetchError):
        fetch_calendar_rows()
