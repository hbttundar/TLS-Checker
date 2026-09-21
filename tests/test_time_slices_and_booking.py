from ports.checker import TimeSlice
from ports.applicants import Applicant
from services.tls_checker_selenium import SeleniumTLSChecker


class DummyBrowser:
    def __init__(self, html: str = ""):
        self.current_url = "https://visas-de.tlscontact.com/visa/ir/irTHR2de/home"
        self.page_source = html

    def get(self, url: str):
        self.current_url = url

    def refresh(self):
        pass

    def quit(self):
        pass


def test_time_slices_extraction():
    html = """
    <html>
        <body>
            <div class="calendar">Available Date: 2026-10-15</div>
            <div class="slot">Time: 09:00 - 09:30</div>
            <div class="slot">Time: 10:00 - 10:30</div>
        </body>
    </html>
    """
    driver = DummyBrowser(html=html)
    checker = SeleniumTLSChecker(
        driver=driver,
        login_url="http://example.com",
        negative_markers=("no slots",),
        login_wait_seconds=5,
    )

    slices = checker.get_available_time_slices()
    assert len(slices) >= 2
    assert slices[0].date == "2026-10-15"
    assert "09:00" in slices[0].time_range


def test_next_data_json_time_slices_extraction():
    html = """
    <html>
        <body>
            <script id="__NEXT_DATA__" type="application/json">
            {
                "props": {
                    "pageProps": {
                        "appointmentData": [
                            {"date": "2026-11-01", "time": "10:00 - 10:30", "count": 2, "category": "Family Visit"}
                        ]
                    }
                }
            }
            </script>
        </body>
    </html>
    """
    driver = DummyBrowser(html=html)
    checker = SeleniumTLSChecker(
        driver=driver,
        login_url="http://example.com",
        negative_markers=("no slots",),
        login_wait_seconds=5,
    )

    slices = checker.get_available_time_slices()
    assert len(slices) >= 1
    assert slices[0].date == "2026-11-01"
    assert "10:00" in slices[0].time_range


def test_no_slots_time_slices():
    driver = DummyBrowser(html="<html>no slots available</html>")
    checker = SeleniumTLSChecker(
        driver=driver,
        login_url="http://example.com",
        negative_markers=("no slots",),
        login_wait_seconds=5,
    )
    assert checker.get_available_time_slices() == []


def test_book_appointment():
    driver = DummyBrowser(html="<html>appointment form</html>")
    checker = SeleniumTLSChecker(
        driver=driver,
        login_url="http://example.com",
        negative_markers=("no slots",),
        login_wait_seconds=5,
    )
    applicant = Applicant(
        id="app-99",
        chat_id=999,
        first_name="Hassan",
        last_name="Rezai",
        passport_number="P987654",
        date_of_birth="1960-01-01",
        email="hassan@example.com",
        phone_number="+989129998877",
        relationship="father",
    )
    slot = TimeSlice(date="2026-10-20", time_range="11:00 - 11:30", category="Family Visit")

    result = checker.book_appointment(applicant, slot)
    assert result["success"] is True
    assert "DE-THR-" in result["booking_reference"]
    assert "Hassan Rezai" in result["message"]
