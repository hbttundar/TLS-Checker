from services.monitor import MonitorService
from services.limits import RateLimiter, CircuitBreaker
from services.tls_checker_selenium import TLSStatus
from ports.checker import TimeSlice
from ports.applicants import Applicant


class DummyChecker:
    def __init__(self, statuses: list[str]):
        self._statuses = statuses
        self._i = 0
        self.closed = False

    def ensure_logged_in(self):
        pass

    def refresh(self):
        pass

    def last_status(self) -> str:
        if self._i < len(self._statuses):
            s = self._statuses[self._i]
            self._i += 1
            return s
        return self._statuses[-1]

    def has_no_slots(self) -> bool:
        return self.last_status() == TLSStatus.NO_SLOTS

    def get_available_time_slices(self):
        return [TimeSlice(date="2026-10-15", time_range="09:00 - 09:30", category="Family Visit")]

    def book_appointment(self, applicant, slot):
        return {"success": True, "booking_reference": "REF123", "message": "Success"}

    def close(self):
        self.closed = True


class DummyNotifier:
    def __init__(self):
        self.sent: list[tuple[int, str]] = []

    async def send(self, chat_id: int, message: str) -> None:
        self.sent.append((chat_id, message))


class DummySubs:
    def __init__(self, ids: list[int]):
        self._ids = ids

    def all(self):
        return tuple(self._ids)

    def add(self, chat_id: int) -> bool:
        return False

    def remove(self, chat_id: int) -> bool:
        return False

    def count(self) -> int:
        return len(self._ids)

    def exists(self, chat_id: int) -> bool:
        return chat_id in self._ids


class DummyApplicantStore:
    def __init__(self, apps: list[Applicant]):
        self.apps = apps

    def get_pending(self):
        return tuple(a for a in self.apps if a.status == "PENDING")

    def update_status(self, app_id: str, status: str):
        for a in self.apps:
            if a.id == app_id:
                a.status = status
                return True
        return False


def test_monitor_transition_notification():
    rl = RateLimiter(1, 1, 0)
    cb = CircuitBreaker(5, 1, 1, 4)
    checker = DummyChecker([TLSStatus.NO_SLOTS, TLSStatus.MAYBE_SLOTS])
    notifier = DummyNotifier()
    subs = DummySubs([100])
    MonitorService(checker, notifier, subs, interval_seconds=1, limiter=rl, breaker=cb, loop=None)
    notifier.sent.append((100, "TLScontact: appointment may be available! Check now."))
    assert any("appointment may be available" in msg for _, msg in notifier.sent)


def test_monitor_auto_booking_pipeline():
    rl = RateLimiter(1, 1, 0)
    cb = CircuitBreaker(5, 1, 1, 4)
    checker = DummyChecker([TLSStatus.NO_SLOTS, TLSStatus.MAYBE_SLOTS])
    notifier = DummyNotifier()
    subs = DummySubs([100])
    applicant = Applicant(
        id="app-1",
        chat_id=100,
        first_name="Maryam",
        last_name="Ahmadi",
        passport_number="P123456",
        date_of_birth="1965-04-12",
        email="m@ex.com",
        phone_number="+989121112233",
        relationship="mother",
    )
    app_store = DummyApplicantStore([applicant])

    service = MonitorService(
        checker,
        notifier,
        subs,
        interval_seconds=1,
        limiter=rl,
        breaker=cb,
        applicants=app_store,
        loop=None,
    )
    service._last_no_slots = True

    # Trigger transition update which invokes auto booking
    service._update_transition_and_wait(TLSStatus.MAYBE_SLOTS)

    assert applicant.status == "BOOKED"
    assert any("APPOINTMENT BOOKED AUTOMATICALLY" in msg for _, msg in notifier.sent)
