"""Bot entrypoint.

Responsibilities:
 - Load configuration & dotenv
 - Wire adapters (Telegram notifier, subscriber store, applicant store, Selenium checker)
 - Start monitoring background thread with daily time slice reporting and auto-booking
 - Expose Telegram commands: /start, /subscribe, /unsubscribe, /status,
   /register, /applicants, /remove_applicant, /timeslices, /book
"""
from __future__ import annotations

import asyncio
import logging
import signal
import os
import uuid
from contextlib import suppress

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from config import Config
from ports.subscribers import SubscriberStore
from ports.applicants import ApplicantStore, Applicant
from ports.checker import TLSChecker
from adapters.subscribers_file import FileSubscriberStore
from adapters.applicants_file import FileApplicantStore
from adapters.selenium_driver import ChromeDriverFactory
from adapters.telegram_notifier import TelegramNotifier
from services.tls_checker_selenium import SeleniumTLSChecker
from services.limits import RateLimiter, CircuitBreaker
from services.monitor import MonitorService


# Active service singletons (accessible for command handlers & testing)
cfg: Config | None = None
subscribers: SubscriberStore | None = None
applicants: ApplicantStore | None = None
checker: TLSChecker | None = None
breaker: CircuitBreaker | None = None
monitor: MonitorService | None = None


def setup_logging(config_obj: Config):
    level = getattr(logging, config_obj.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format=(
            "%(asctime)s %(levelname)s %(name)s %(message)s"
            if config_obj.log_format == "text"
            else '{"ts":"%(asctime)s","lvl":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}'
        ),
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


def build_subscriber_store(config_obj: Config) -> SubscriberStore:
    backend = config_obj.subscriber_backend.lower()
    if backend == "file":
        return FileSubscriberStore(config_obj.subscribers_file)
    class MemoryStore(SubscriberStore):
        def __init__(self):
            self._s: set[int] = set()

        def add(self, chat_id: int) -> bool:
            if chat_id in self._s:
                return False
            self._s.add(chat_id)
            return True

        def remove(self, chat_id: int) -> bool:
            if chat_id not in self._s:
                return False
            self._s.remove(chat_id)
            return True

        def all(self):
            return tuple(self._s)

        def count(self):
            return len(self._s)

        def exists(self, chat_id: int) -> bool:
            return chat_id in self._s
    return MemoryStore()


def build_applicant_store(config_obj: Config) -> ApplicantStore:
    backend = config_obj.subscriber_backend.lower()
    if backend == "file":
        return FileApplicantStore(config_obj.applicants_file)
    class MemoryApplicantStore(ApplicantStore):
        def __init__(self):
            self._items: dict[str, Applicant] = {}

        def add(self, applicant_obj: Applicant) -> bool:
            for item in self._items.values():
                same_chat = item.chat_id == applicant_obj.chat_id
                same_pass = item.passport_number == applicant_obj.passport_number
                if same_chat and same_pass:
                    return False
            self._items[applicant_obj.id] = applicant_obj
            return True

        def remove(self, applicant_id: str, chat_id: int) -> bool:
            if applicant_id in self._items and self._items[applicant_id].chat_id == chat_id:
                del self._items[applicant_id]
                return True
            return False

        def get_by_chat(self, chat_id: int) -> tuple[Applicant, ...]:
            return tuple(app for app in self._items.values() if app.chat_id == chat_id)

        def get_pending(self) -> tuple[Applicant, ...]:
            return tuple(app for app in self._items.values() if app.status == "PENDING")

        def update_status(self, applicant_id: str, status: str) -> bool:
            if applicant_id in self._items:
                self._items[applicant_id].status = status
                return True
            return False
    return MemoryApplicantStore()


# ---- Telegram command handlers ----
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    msg = (
        "🤖 *German Embassy Tehran Visa Appointment Bot*\n\n"
        "Commands:\n"
        "• `/subscribe` or `/sub`: Subscribe to appointment slot alerts\n"
        "• `/unsubscribe` or `/unsub`: Stop notifications\n"
        "• `/timeslices`: View daily available open appointment time slices\n"
        "• `/register <FirstName> <LastName> <Passport> <DOB YYYY-MM-DD> "
        "<Email> <Phone> <Relationship> [InvitationCode]`: Register family member for auto-booking\n"
        "• `/applicants`: List registered applicants for auto-booking\n"
        "• `/remove_applicant <ApplicantID>`: Remove registered family member\n"
        "• `/book <ApplicantID>`: Manually trigger booking for applicant\n"
        "• `/status`: View operational status & circuit breaker"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_sub(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or subscribers is None:
        return
    cid = update.effective_chat.id
    user = update.effective_user
    if cfg and cfg.whitelist_usernames and user and user.username:
        if user.username.lower() not in cfg.whitelist_usernames:
            await update.message.reply_text("Not authorized.")
            return
    added = subscribers.add(cid)
    if added:
        await update.message.reply_text("Subscribed. You'll receive notifications when slots appear.")
    else:
        await update.message.reply_text("Already subscribed.")


async def cmd_unsub(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or subscribers is None:
        return
    cid = update.effective_chat.id
    removed = subscribers.remove(cid)
    if removed:
        await update.message.reply_text("Unsubscribed.")
    else:
        await update.message.reply_text("You were not subscribed.")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    if cfg and not cfg.enable_status_command:
        return
    last_status = getattr(checker, "last_status", lambda: "?")() if checker else "?"
    breaker_state = breaker.state() if breaker else None
    failures = f"{breaker_state.failures}/{breaker_state.threshold}" if breaker_state else "?"
    open_state = str(breaker_state.open) if breaker_state else "?"
    last_act = (breaker_state.last_action or '-') if breaker_state else '-'
    my_apps = applicants.get_by_chat(update.effective_chat.id) if (applicants and update.effective_chat) else ()
    subs_count = subscribers.count() if subscribers else 0
    running = monitor.is_running() if monitor else False
    lines = [
        f"Monitor running: {running}",
        f"Subscribers: {subs_count}",
        f"Registered applicants (your chat): {len(my_apps)}",
        f"Last status: {last_status}",
        f"Failures: {failures}",
        f"Breaker open: {open_state}",
        f"Last breaker action: {last_act}",
    ]
    await update.message.reply_text("\n".join(lines))


async def cmd_register(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or applicants is None:
        return
    args = context.args or []
    if len(args) < 7:
        usage = (
            "⚠️ *Usage Error*\n\n"
            "To register a family member for automatic booking when slots open:\n"
            "`/register <FirstName> <LastName> <PassportNo> <DOB YYYY-MM-DD> "
            "<Email> <Phone> <Relationship> [InvitationCode]`\n\n"
            "Example:\n"
            "`/register Maryam Ahmadi C12345678 1965-04-12 maryam@example.com +989121112233 mother INV998877`"
        )
        await update.message.reply_text(usage, parse_mode="Markdown")
        return

    fname, lname, passport, dob, email, phone, rel = args[:7]
    invitation = args[7] if len(args) > 7 else None
    app_id = str(uuid.uuid4())[:8]

    applicant_obj = Applicant(
        id=app_id,
        chat_id=update.effective_chat.id,
        first_name=fname,
        last_name=lname,
        passport_number=passport,
        date_of_birth=dob,
        email=email,
        phone_number=phone,
        relationship=rel,
        invitation_reference=invitation,
        status="PENDING",
    )

    success = applicants.add(applicant_obj)
    if success:
        msg = (
            f"✅ *Applicant Registered for Auto-Booking*\n\n"
            f"ID: `{app_id}`\n"
            f"Name: {fname} {lname}\n"
            f"Passport: {passport}\n"
            f"Relationship: {rel}\n"
            f"Status: PENDING\n\n"
            f"When open appointment time slices appear for Tehran Embassy, "
            f"the bot will automatically attempt booking."
        )
    else:
        msg = (
            "⚠️ Registration failed. An applicant with this passport number "
            "is already registered for your account."
        )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_applicants(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or applicants is None:
        return
    my_apps = applicants.get_by_chat(update.effective_chat.id)
    if not my_apps:
        await update.message.reply_text("No applicants registered yet. Use /register to add a family member.")
        return

    msg = "📋 *Your Registered Applicants:*\n\n"
    for a in my_apps:
        inv = f" (Inv: {a.invitation_reference})" if a.invitation_reference else ""
        msg += (
            f"• *ID:* `{a.id}` | {a.first_name} {a.last_name} ({a.relationship})\n"
            f"  Passport: {a.passport_number} | Status: `{a.status}`{inv}\n\n"
        )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_remove_applicant(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or applicants is None:
        return
    args = context.args or []
    if not args:
        await update.message.reply_text("Usage: `/remove_applicant <ApplicantID>`", parse_mode="Markdown")
        return
    app_id = args[0].strip()
    removed = applicants.remove(app_id, update.effective_chat.id)
    if removed:
        await update.message.reply_text(f"Removed applicant `{app_id}` successfully.", parse_mode="Markdown")
    else:
        await update.message.reply_text(f"Applicant `{app_id}` not found.", parse_mode="Markdown")


async def cmd_timeslices(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or checker is None:
        return
    fn_slices = getattr(checker, "get_available_time_slices", None)
    if callable(fn_slices):
        slices = fn_slices()
        if slices:
            msg = "📅 *Current Daily Appointment Time Slices (Tehran Embassy):*\n\n"
            for s in slices:
                msg += (
                    f"• *Date:* {s.date}\n  *Time Range:* {s.time_range}\n"
                    f"  *Category:* {s.category}\n  *Slots:* {s.available_slots}\n\n"
                )
        else:
            msg = "ℹ️ No open appointment time slices currently available."
    else:
        msg = "⚠️ Time slice query not supported by current checker adapter."
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_book(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or applicants is None or checker is None:
        return
    args = context.args or []
    if not args:
        await update.message.reply_text("Usage: `/book <ApplicantID>`", parse_mode="Markdown")
        return
    app_id = args[0].strip()
    my_apps = applicants.get_by_chat(update.effective_chat.id)
    target = next((a for a in my_apps if a.id == app_id), None)
    if not target:
        msg_not_found = f"Applicant ID `{app_id}` not found in your account."
        await update.message.reply_text(msg_not_found, parse_mode="Markdown")
        return

    fn_slices = getattr(checker, "get_available_time_slices", None)
    slices = fn_slices() if callable(fn_slices) else []
    if not slices:
        await update.message.reply_text("⚠️ No open appointment slots currently available to book.")
        return

    fn_book = getattr(checker, "book_appointment", None)
    if callable(fn_book):
        res = fn_book(target, slices[0])
        if res.get("success"):
            applicants.update_status(target.id, "BOOKED")
            ref = res.get("booking_reference", "N/A")
            msg = f"🎉 *Appointment Booked Successfully!*\n\nRef: `{ref}`\nDetails: {res.get('message')}"
        else:
            msg = f"❌ Booking failed: {res.get('message')}"
    else:
        msg = "⚠️ Booking execution not supported by current checker."
    await update.message.reply_text(msg, parse_mode="Markdown")


async def main() -> int:
    global cfg, subscribers, applicants, checker, breaker, monitor
    load_dotenv()
    cfg = Config.load()
    setup_logging(cfg)
    log = logging.getLogger("bot")
    log.info("starting bot")

    offline = os.getenv("OFFLINE", "").lower() in ("1", "true", "yes", "on")

    if offline:
        class DummyApp:
            bot: object | None = None

            def add_handler(self, *args: object, **kwargs: object) -> None:
                return None

            async def start(self) -> None:
                return None

            async def stop(self) -> None:
                return None

            async def __aenter__(self) -> "DummyApp":
                return self

            async def __aexit__(self, *exc_info: object) -> bool:
                return False

        class DummyNotifier:
            async def send(self, chat_id: int, message: str) -> None:
                log.info("[offline notifier] %s -> %s", chat_id, message)

        app = DummyApp()  # type: ignore[assignment]
        notifier = DummyNotifier()  # type: ignore[assignment]
    else:
        app = Application.builder().token(cfg.telegram_token).build()
        notifier = TelegramNotifier(app)

    subscribers = build_subscriber_store(cfg)
    applicants = build_applicant_store(cfg)

    fake_driver = os.getenv("FAKE_DRIVER", "").lower() in ("1", "true", "yes", "on")
    if fake_driver:
        class FakeDriver:
            current_url = "https://example.com/app"
            page_source = "<html>No appointment available</html>"
            def get(self, url: str):
                self.current_url = url
            def refresh(self):
                pass
            def quit(self):
                pass
        driver = FakeDriver()
    else:
        driver_factory = ChromeDriverFactory(
            cfg.user_data_dir,
            cfg.headless,
            cfg.window_size,
            cfg.stealth_mode,
            cfg.remote_debug_port,
            cfg.custom_user_agent,
        )
        driver = driver_factory.create()

    checker = SeleniumTLSChecker(
        driver=driver,
        login_url=cfg.tls_login_url,
        negative_markers=cfg.negative_patterns,
        login_wait_seconds=cfg.login_wait_seconds,
        captcha_markers=cfg.captcha_markers,
        block_markers=cfg.block_markers,
    )

    limiter = RateLimiter(cfg.min_check_interval, cfg.max_check_interval, cfg.jitter_ratio)
    breaker = CircuitBreaker(
        cfg.failure_threshold,
        cfg.cooldown_on_captcha,
        cfg.error_backoff_base,
        cfg.error_backoff_max,
    )
    loop = asyncio.get_running_loop()
    monitor = MonitorService(
        checker=checker,
        notifier=notifier,
        subscribers=subscribers,
        interval_seconds=cfg.check_interval,
        limiter=limiter,
        breaker=breaker,
        applicants=applicants,
        loop=loop,
        logger=logging.getLogger("monitor"),
    )

    if not offline and not fake_driver and cfg.start_monitor_after_login:
        try:
            checker.ensure_logged_in()
        except Exception as e:
            log.error("login phase failed", exc_info=e)
    monitor.start()

    if not offline:
        app.add_handler(CommandHandler("start", cmd_start))
        app.add_handler(CommandHandler("subscribe", cmd_sub))
        app.add_handler(CommandHandler("sub", cmd_sub))
        app.add_handler(CommandHandler("unsubscribe", cmd_unsub))
        app.add_handler(CommandHandler("unsub", cmd_unsub))
        app.add_handler(CommandHandler("register", cmd_register))
        app.add_handler(CommandHandler("applicants", cmd_applicants))
        app.add_handler(CommandHandler("my_applicants", cmd_applicants))
        app.add_handler(CommandHandler("remove_applicant", cmd_remove_applicant))
        app.add_handler(CommandHandler("timeslices", cmd_timeslices))
        app.add_handler(CommandHandler("book", cmd_book))
        if cfg.enable_status_command:
            app.add_handler(CommandHandler("status", cmd_status))

    # Graceful shutdown
    stop_event = asyncio.Event()

    def _handle_sig(*_siginfo: object) -> None:
        log.info("signal received, shutting down")
        stop_event.set()

    with suppress(NotImplementedError):
        loop.add_signal_handler(signal.SIGTERM, _handle_sig)
        loop.add_signal_handler(signal.SIGINT, _handle_sig)

    if offline:
        log.warning("running in OFFLINE mode (no Telegram connection, fake driver=%s)", fake_driver)
        await asyncio.sleep(5)
        stop_event.set()
    else:
        async with app:
            await app.start()
            updater = getattr(app, "updater", None)
            if updater:
                await updater.start_polling(drop_pending_updates=False)
            log.info("bot started and polling for updates")
            await stop_event.wait()
            log.info("stopping bot")
            if updater:
                await updater.stop()
            await app.stop()
    monitor.stop()
    monitor.join(timeout=5)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        pass
