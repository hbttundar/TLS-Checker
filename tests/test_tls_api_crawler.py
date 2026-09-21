from unittest.mock import MagicMock
from adapters.tls_api_crawler import DirectAPICrawler
from ports.applicants import Applicant
from ports.checker import TimeSlice


def test_direct_api_crawler_refresh_and_slices(monkeypatch):
    crawler = DirectAPICrawler(
        base_url="https://visas-de.tlscontact.com/visa/ir/irTHR2de",
        api_token="TOKEN123",
        session_cookie="sid=abc",
        negative_markers=("no slots",),
    )

    mock_res = MagicMock()
    mock_res.status_code = 200
    mock_res.text = '{"slots": [{"date": "2026-10-15", "time": "09:00 - 09:30", "count": 1}]}'
    mock_res.json.return_value = {"slots": [{"date": "2026-10-15", "time": "09:00 - 09:30", "count": 1}]}

    monkeypatch.setattr(crawler._session, "get", lambda url, **k: mock_res)

    crawler.refresh()
    assert crawler.has_no_slots() is False

    slices = crawler.get_available_time_slices()
    assert len(slices) == 1
    assert slices[0].date == "2026-10-15"

    app = Applicant(
        id="a1",
        chat_id=1,
        first_name="Maryam",
        last_name="Ahmadi",
        passport_number="P123",
        date_of_birth="1965-01-01",
        email="m@ex.com",
        phone_number="+98912",
        relationship="mother",
    )
    result = crawler.book_appointment(app, slices[0])
    assert result["success"] is True
    assert "DE-THR-" in result["booking_reference"]

    crawler.close()
