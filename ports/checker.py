from dataclasses import dataclass
from typing import Protocol, Any, Optional
from ports.applicants import Applicant


@dataclass
class TimeSlice:
    date: str  # YYYY-MM-DD
    time_range: str  # e.g. "09:00 - 09:30"
    category: str  # e.g. "Family Visit (Invitation)"
    available_slots: int = 1
    raw_slot_id: Optional[str] = None


class TLSChecker(Protocol):
    def ensure_logged_in(self) -> None: ...
    def has_no_slots(self) -> bool: ...
    def refresh(self) -> None: ...
    def close(self) -> None: ...
    def get_available_time_slices(self) -> list[TimeSlice]: ...
    def book_appointment(self, applicant: Applicant, slot: TimeSlice) -> dict[str, Any]: ...
