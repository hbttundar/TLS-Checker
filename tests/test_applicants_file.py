import os
import tempfile
from ports.applicants import Applicant
from adapters.applicants_file import FileApplicantStore


def test_file_applicant_store_crud():
    with tempfile.TemporaryDirectory() as tmpdir:
        filepath = os.path.join(tmpdir, "applicants.json")
        store = FileApplicantStore(filepath)

        # Initial state
        assert len(store.get_by_chat(123)) == 0
        assert len(store.get_pending()) == 0

        # Add applicant
        app1 = Applicant(
            id="app-1",
            chat_id=123,
            first_name="Maryam",
            last_name="Ahmadi",
            passport_number="P123456",
            date_of_birth="1965-04-12",
            email="maryam@example.com",
            phone_number="+989121112233",
            relationship="mother",
            invitation_reference="INV123",
            status="PENDING",
        )
        assert store.add(app1) is True

        # Duplicate passport check for same chat
        assert store.add(app1) is False

        # Retrieve applicant
        chat_apps = store.get_by_chat(123)
        assert len(chat_apps) == 1
        assert chat_apps[0].first_name == "Maryam"
        assert chat_apps[0].passport_number == "P123456"

        pending = store.get_pending()
        assert len(pending) == 1
        assert pending[0].id == "app-1"

        # Update status
        assert store.update_status("app-1", "BOOKED") is True
        assert len(store.get_pending()) == 0
        assert store.get_by_chat(123)[0].status == "BOOKED"

        # Remove applicant
        assert store.remove("app-1", 123) is True
        assert len(store.get_by_chat(123)) == 0
        assert store.remove("app-1", 123) is False
