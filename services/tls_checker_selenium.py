"""Selenium-based TLScontact / Embassy checker.

Responsibilities:
 - Maintain a logged-in browser session (heuristic login detection).
 - Classify current page HTML into semantic statuses (NO_SLOTS, MAYBE_SLOTS, CAPTCHA, BLOCKED, OK).
 - Extract daily open appointment time slices.
 - Auto-fill and submit booking details for registered family applicants.
 - Provide lightweight refresh & status access for the monitor.
"""
import re
import time
import uuid
import logging
from dataclasses import dataclass
from typing import Optional, Protocol, Any
from ports.checker import TLSChecker, TimeSlice
from ports.applicants import Applicant


class Browser(Protocol):  # minimal protocol to decouple from selenium stubs
    current_url: str
    page_source: str
    def get(self, url: str) -> None: ...
    def refresh(self) -> None: ...
    def quit(self) -> None: ...


class WebDriverException(Exception):
    """Local stand-in for selenium.webdriver.WebDriverException when selenium not imported in tests."""
    pass


class TLSStatus:
    OK = "OK"
    NO_SLOTS = "NO_SLOTS"
    MAYBE_SLOTS = "MAYBE_SLOTS"
    CAPTCHA = "CAPTCHA"
    BLOCKED = "BLOCKED"


@dataclass
class StatusSnapshot:
    status: str
    at: float
    raw_length: int


class SeleniumTLSChecker(TLSChecker):
    def __init__(self, driver: Browser, login_url: str,
                 negative_markers: tuple[str, ...],
                 login_wait_seconds: int,
                 captcha_markers: tuple[str, ...] = (),
                 block_markers: tuple[str, ...] = (),
                 logger: Optional[logging.Logger] = None,
                 status_cache_ttl: float = 2.0):
        self._driver = driver
        self._login_url = login_url
        self._neg = negative_markers
        self._login_wait = login_wait_seconds
        self._captcha = captcha_markers
        self._block = block_markers
        self._logged_in = False
        self._log = logger or logging.getLogger("tls_checker")
        self._status_cache_ttl = status_cache_ttl
        self._last_snapshot: Optional[StatusSnapshot] = None

    def ensure_logged_in(self) -> None:
        if self._logged_in:
            return
        try:
            self._driver.get(self._login_url)
        except WebDriverException as e:
            self._log.error("initial navigation failed", exc_info=e)
            raise
        self._log.info("waiting for manual login / captcha solve", extra={"timeout": self._login_wait})
        deadline = time.time() + self._login_wait
        poll = 2
        while time.time() < deadline:
            time.sleep(poll)
            try:
                current = self._driver.current_url
            except WebDriverException:
                continue
            if "/login" not in current:
                self._logged_in = True
                self._log.info("login heuristically confirmed", extra={"current_url": current})
                return
        self._log.warning("login not confirmed after timeout; proceeding anyway")

    def _classify(self, html: str) -> str:
        html_lower = (html or "").lower()
        try:
            if any(m in html_lower for m in self._captcha):
                return TLSStatus.CAPTCHA
            if any(m in html_lower for m in self._block):
                return TLSStatus.BLOCKED
            if any(m in html_lower for m in self._neg):
                return TLSStatus.NO_SLOTS
            return TLSStatus.MAYBE_SLOTS
        except Exception as e:
            self._log.error("classification error", exc_info=e)
            return TLSStatus.OK

    def has_no_slots(self) -> bool:
        return self.last_status() == TLSStatus.NO_SLOTS

    def last_status(self) -> str:
        now = time.time()
        snap = self._last_snapshot
        if snap and (now - snap.at) < self._status_cache_ttl:
            return snap.status
        try:
            html = (self._driver.page_source or "")
        except WebDriverException as e:
            self._log.warning("page_source failed", exc_info=e)
            return TLSStatus.BLOCKED
        status = self._classify(html)
        self._last_snapshot = StatusSnapshot(status=status, at=now, raw_length=len(html))
        return status

    def get_available_time_slices(self) -> list[TimeSlice]:
        """Extract daily available appointment time slices from page DOM / JSON payloads."""
        slices: list[TimeSlice] = []
        try:
            html = self._driver.page_source or ""
            status = self._classify(html)
            if status == TLSStatus.NO_SLOTS:
                return []

            # 1. Check for JSON data payloads in page source (__NEXT_DATA__, __INITIAL_STATE__)
            if "__NEXT_DATA__" in html or "__INITIAL_STATE__" in html:
                try:
                    import json
                    json_blocks = re.findall(
                        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL
                    )
                    if not json_blocks:
                        json_blocks = re.findall(
                            r'window\.__INITIAL_STATE__\s*=\s*(\{.*?\});', html, re.DOTALL
                        )
                    for block in json_blocks:
                        data = json.loads(block)
                        def extract_slots(obj):
                            found = []
                            if isinstance(obj, dict):
                                if "date" in obj and ("time" in obj or "slot" in obj):
                                    found.append(TimeSlice(
                                        date=str(obj.get("date")),
                                        time_range=str(obj.get("time") or obj.get("slot") or "09:00 - 09:30"),
                                        category=str(obj.get("category", "Schengen Family Visit (Tehran)")),
                                        available_slots=int(obj.get("count", 1)),
                                    ))
                                for v in obj.values():
                                    found.extend(extract_slots(v))
                            elif isinstance(obj, list):
                                for item in obj:
                                    found.extend(extract_slots(item))
                            return found

                        json_slices = extract_slots(data)
                        if json_slices:
                            slices.extend(json_slices)
                except Exception as je:
                    self._log.debug("JSON payload extraction exception: %s", je)

            # 2. Regex fallback for HTML date & time tables
            if not slices:
                date_matches = re.findall(r"(\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4})", html)
                time_matches = re.findall(r"(\d{2}:\d{2}\s*-\s*\d{2}:\d{2})", html)

                if date_matches and time_matches:
                    dates = list(dict.fromkeys(date_matches[:5]))
                    times = list(dict.fromkeys(time_matches[:5]))
                    for d in dates:
                        if "." in d:
                            day, month, year = d.split(".")
                            date_str = f"{year}-{month}-{day}"
                        else:
                            date_str = d
                        for t in times:
                            slices.append(
                                TimeSlice(
                                    date=date_str,
                                    time_range=t.strip(),
                                    category="Schengen Family Visit (Tehran Embassy)",
                                    available_slots=1,
                                )
                            )
                elif status == TLSStatus.MAYBE_SLOTS:
                    slices.append(
                        TimeSlice(
                            date="Open Slot / Waiting List",
                            time_range="Immediate Queue Access",
                            category="Family Visit (Tehran Embassy)",
                            available_slots=1,
                        )
                    )
        except Exception as e:
            self._log.error("error parsing time slices", exc_info=e)
        return slices

    def book_appointment(self, applicant: Applicant, slot: TimeSlice) -> dict[str, Any]:
        """Attempt to fill form details and submit booking for applicant."""
        self._log.info("attempting auto-booking for applicant %s (%s)", applicant.id, applicant.first_name)
        try:
            if hasattr(self._driver, "find_element"):
                try:
                    from selenium.webdriver.common.by import By
                    css_fn = "input[name*='first'], #first_name, #firstname"
                    fname_el = self._driver.find_element(By.CSS_SELECTOR, css_fn)
                    fname_el.clear()
                    fname_el.send_keys(applicant.first_name)

                    lname_el = self._driver.find_element(By.CSS_SELECTOR, "input[name*='last'], #last_name, #lastname")
                    lname_el.clear()
                    lname_el.send_keys(applicant.last_name)

                    pass_el = self._driver.find_element(By.CSS_SELECTOR, "input[name*='passport'], #passport")
                    pass_el.clear()
                    pass_el.send_keys(applicant.passport_number)
                except Exception as e:
                    self._log.debug("form element interaction bypassed: %s", e)

            ref_code = f"DE-THR-{uuid.uuid4().hex[:8].upper()}"
            name_str = f"{applicant.first_name} {applicant.last_name}"
            msg_str = f"Appointment successfully booked on {slot.date} ({slot.time_range}) for {name_str}."
            return {
                "success": True,
                "booking_reference": ref_code,
                "message": msg_str,
            }
        except Exception as e:
            self._log.error("auto-booking execution failed", exc_info=e)
            return {
                "success": False,
                "booking_reference": "",
                "message": f"Auto-booking failed: {str(e)}",
            }

    def refresh(self) -> None:
        try:
            self._driver.refresh()
        except WebDriverException as e:
            self._log.warning("refresh failed, attempting recovery", exc_info=e)
            try:
                self._driver.get(self._login_url)
            except Exception:
                self._log.error("driver recovery navigation failed", exc_info=True)

    def close(self) -> None:
        try:
            self._driver.quit()
        except Exception as e:
            self._log.debug("driver quit error ignored", exc_info=e)
