import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional

from ports.applicants import Applicant, ApplicantStore


class FileApplicantStore(ApplicantStore):
    """Thread-safe JSON file implementation of ApplicantStore."""

    def __init__(self, filepath: str, logger: Optional[logging.Logger] = None):
        self._path = Path(filepath)
        self._lock = threading.Lock()
        self._log = logger or logging.getLogger("applicant_store")
        self._ensure_file()

    def _ensure_file(self) -> None:
        if not self._path.exists():
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with open(self._path, "w", encoding="utf-8") as f:
                    json.dump([], f)
            except Exception as e:
                self._log.error("failed to initialize applicants file", exc_info=e)

    def _load(self) -> list[dict]:
        if not self._path.exists():
            return []
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if not content:
                    return []
                return json.loads(content)
        except Exception as e:
            self._log.error("failed to read applicants file", exc_info=e)
            return []

    def _save(self, data: list[dict]) -> bool:
        tmp_path = self._path.with_suffix(".tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, self._path)
            return True
        except Exception as e:
            self._log.error("failed to save applicants file", exc_info=e)
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except Exception:
                    pass
            return False

    def add(self, applicant: Applicant) -> bool:
        with self._lock:
            items = self._load()
            # Avoid duplicate passport number per chat
            for item in items:
                same_chat = item.get("chat_id") == applicant.chat_id
                same_pass = item.get("passport_number") == applicant.passport_number
                if same_chat and same_pass:
                    return False
            items.append(applicant.to_dict())
            return self._save(items)

    def remove(self, applicant_id: str, chat_id: int) -> bool:
        with self._lock:
            items = self._load()
            new_items = [i for i in items if not (i.get("id") == applicant_id and i.get("chat_id") == chat_id)]
            if len(new_items) == len(items):
                return False
            return self._save(new_items)

    def get_by_chat(self, chat_id: int) -> tuple[Applicant, ...]:
        with self._lock:
            items = self._load()
            result = [Applicant.from_dict(i) for i in items if i.get("chat_id") == chat_id]
            return tuple(result)

    def get_pending(self) -> tuple[Applicant, ...]:
        with self._lock:
            items = self._load()
            result = [Applicant.from_dict(i) for i in items if i.get("status") == "PENDING"]
            return tuple(result)

    def update_status(self, applicant_id: str, status: str) -> bool:
        with self._lock:
            items = self._load()
            updated = False
            for item in items:
                if item.get("id") == applicant_id:
                    item["status"] = status
                    updated = True
            if updated:
                return self._save(items)
            return False
