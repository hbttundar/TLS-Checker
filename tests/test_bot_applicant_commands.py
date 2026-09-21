import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock
from telegram import Update, Message, Chat, User
from ports.applicants import Applicant
from ports.checker import TimeSlice
import bot
from bot import (
    cmd_register,
    cmd_applicants,
    cmd_remove_applicant,
    cmd_timeslices,
    cmd_book,
)


class DummyApplicantStore:
    def __init__(self):
        self._apps = {}

    def add(self, applicant: Applicant) -> bool:
        for a in self._apps.values():
            if a.chat_id == applicant.chat_id and a.passport_number == applicant.passport_number:
                return False
        self._apps[applicant.id] = applicant
        return True

    def remove(self, applicant_id: str, chat_id: int) -> bool:
        if applicant_id in self._apps and self._apps[applicant_id].chat_id == chat_id:
            del self._apps[applicant_id]
            return True
        return False

    def get_by_chat(self, chat_id: int) -> tuple[Applicant, ...]:
        return tuple(app for app in self._apps.values() if app.chat_id == chat_id)

    def get_pending(self) -> tuple[Applicant, ...]:
        return tuple(app for app in self._apps.values() if app.status == "PENDING")

    def update_status(self, applicant_id: str, status: str) -> bool:
        if applicant_id in self._apps:
            self._apps[applicant_id].status = status
            return True
        return False


class DummyContext:
    def __init__(self, args=None):
        self.args = args or []


def make_update(chat_id=123):
    update = MagicMock(spec=Update)
    message = MagicMock(spec=Message)
    chat = MagicMock(spec=Chat)
    user = MagicMock(spec=User)

    chat.id = chat_id
    user.username = "testuser"
    message.effective_chat = chat
    message.effective_user = user
    message.reply_text = AsyncMock()

    update.message = message
    update.effective_chat = chat
    update.effective_user = user
    return update, message


def test_cmd_register_and_applicants(monkeypatch):
    async def _test():
        store = DummyApplicantStore()
        monkeypatch.setattr(bot, "applicants", store)

        update, message = make_update(chat_id=100)

        # Test usage error when args < 7
        ctx = DummyContext(args=["Maryam", "Ahmadi"])
        await cmd_register(update, ctx)
        assert "Usage Error" in message.reply_text.call_args[0][0]

        # Test valid registration
        args = ["Maryam", "Ahmadi", "P123456", "1965-04-12", "m@ex.com", "+989121112233", "mother", "INV123"]
        ctx_valid = DummyContext(args=args)

        await cmd_register(update, ctx_valid)
        assert "Applicant Registered" in message.reply_text.call_args[0][0]

        # Check applicants listing
        await cmd_applicants(update, ctx_valid)
        assert "Maryam Ahmadi" in message.reply_text.call_args[0][0]

        apps = store.get_by_chat(100)
        assert len(apps) == 1
        app_id = apps[0].id

        # Test remove applicant
        ctx_rem = DummyContext(args=[app_id])
        await cmd_remove_applicant(update, ctx_rem)
        assert "Removed applicant" in message.reply_text.call_args[0][0]
        assert len(store.get_by_chat(100)) == 0

    asyncio.run(_test())


def test_cmd_timeslices_and_book(monkeypatch):
    async def _test():
        store = DummyApplicantStore()
        app = Applicant(
            id="app-77",
            chat_id=200,
            first_name="Hassan",
            last_name="Rezai",
            passport_number="P987654",
            date_of_birth="1960-01-01",
            email="h@ex.com",
            phone_number="+989129998877",
            relationship="father",
        )
        store.add(app)

        class DummyChecker:
            def get_available_time_slices(self):
                return [TimeSlice(date="2026-10-25", time_range="09:00 - 09:30", category="Family Visit")]

            def book_appointment(self, applicant, slot):
                return {"success": True, "booking_reference": "REF999", "message": "Booked!"}

        checker = DummyChecker()
        update, message = make_update(chat_id=200)

        monkeypatch.setattr(bot, "checker", checker)
        monkeypatch.setattr(bot, "applicants", store)

        await cmd_timeslices(update, DummyContext())
        assert "2026-10-25" in message.reply_text.call_args[0][0]

        await cmd_book(update, DummyContext(args=["app-77"]))
        assert "Booked Successfully" in message.reply_text.call_args[0][0]
        assert store.get_by_chat(200)[0].status == "BOOKED"

    asyncio.run(_test())
