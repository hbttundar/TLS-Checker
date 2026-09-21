from dataclasses import dataclass, asdict
from typing import Protocol, Optional


@dataclass
class Applicant:
    id: str
    chat_id: int
    first_name: str
    last_name: str
    passport_number: str
    date_of_birth: str  # YYYY-MM-DD
    email: str
    phone_number: str
    relationship: str  # e.g., "mother", "father", "mother-in-law"
    invitation_reference: Optional[str] = None
    status: str = "PENDING"  # PENDING | BOOKED | FAILED

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Applicant":
        return cls(
            id=data["id"],
            chat_id=data["chat_id"],
            first_name=data["first_name"],
            last_name=data["last_name"],
            passport_number=data["passport_number"],
            date_of_birth=data["date_of_birth"],
            email=data["email"],
            phone_number=data["phone_number"],
            relationship=data.get("relationship", "relative"),
            invitation_reference=data.get("invitation_reference"),
            status=data.get("status", "PENDING"),
        )


class ApplicantStore(Protocol):
    def add(self, applicant: Applicant) -> bool: ...
    def remove(self, applicant_id: str, chat_id: int) -> bool: ...
    def get_by_chat(self, chat_id: int) -> tuple[Applicant, ...]: ...
    def get_pending(self) -> tuple[Applicant, ...]: ...
    def update_status(self, applicant_id: str, status: str) -> bool: ...
