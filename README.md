# German Embassy Tehran Visa Appointment & Auto-Booking Telegram Bot

Monitor TLSContact & German Embassy Tehran appointment portals, extract daily available appointment time slices, and automatically book appointment slots for registered family applicants (e.g. mother, father, mother-in-law).

Built with a clean Hexagonal Architecture (Ports & Adapters), resilient rate-limiting with circuit breaking, and headless Chromium automation.

## Features

- **Daily Time Slice Extraction**: Extracts daily open appointment time slices (dates, time ranges, slot capacity).
- **Family Member Registration**: Store applicant information (Name, Passport Number, DOB, Email, Phone, Invitation reference) via Telegram commands.
- **Automated Appointment Booking**: Automatically fills details and submits booking requests for registered pending applicants when appointment slots open.
- **Real-Time Telegram Broadcasting & Alerts**: Notifies subscribers of available time slices and sends instant booking confirmation references to registrants.
- **Adaptive Rate Limiting & Circuit Breaker**: Prevents IP blocks with exponential backoff, jitter, and automated cooldown on CAPTCHA.
- **Thread-Safe File Persistence**: Persistent JSON stores for subscribers (`subscribers.json`) and registered applicants (`applicants.json`).

## Architecture Overview

Hexagonal Layout (Ports & Adapters):

**Ports (`ports/`)**:
- `TLSChecker`: Page refresh, daily time slice parsing, and appointment auto-booking interface.
- `Notifier`: Async message notification surface.
- `SubscriberStore`: Chat subscriber persistence interface.
- `ApplicantStore`: Family applicant registration & status management interface.

**Adapters (`adapters/`)**:
- `SeleniumTLSChecker`: Chromium driver adapter with DOM & JSON payload extraction and form automation.
- `FileSubscriberStore` & `FileApplicantStore`: Thread-safe JSON file stores.
- `TelegramNotifier`: Telegram Application notifier.

**Services (`services/`)**:
- `MonitorService`: Background monitor thread driving periodic checks, time slice broadcasts, circuit breaking, and auto-booking execution.
- `RateLimiter` & `CircuitBreaker`: Resilience & anti-block utilities.

`bot.py` wires all ports, adapters, and background services together.

## Telegram Commands

- `/start`: Greeting and command list
- `/subscribe` or `/sub`: Subscribe to appointment slot alerts
- `/unsubscribe` or `/unsub`: Stop receiving notifications
- `/timeslices`: View current daily available appointment time slices
- `/register <FirstName> <LastName> <Passport> <DOB YYYY-MM-DD> <Email> <Phone> <Relationship> [InvitationCode]`: Register a family member for automatic booking
- `/applicants` or `/my_applicants`: List your registered family applicants and their statuses
- `/remove_applicant <ApplicantID>`: Remove a registered family member
- `/book <ApplicantID>`: Manually trigger an immediate booking attempt for an applicant
- `/status`: Operational status and circuit breaker metric breakdown

## Quick Start (Local)

```bash
# 1. Clone and enter directory
cd tls-checker

# 2. Create & edit .env
cp .env.example .env

# Configure Telegram bot token
echo TELEGRAM_TOKEN=123456:ABCDEF >> .env

# 3. Install dependencies (Python 3.11+)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 4. Run bot
python bot.py
```

### Offline / Demo Mode

Set `OFFLINE=true` to skip Telegram network calls and use a dummy driver:

```bash
OFFLINE=true python bot.py
```

### Fake Driver Mode

Set `FAKE_DRIVER=true` to bypass Chromium/Selenium while testing Telegram command handlers:

```bash
FAKE_DRIVER=true python bot.py
```

## Environment Variables

- `TELEGRAM_TOKEN` (Required): Telegram Bot API token.
- `TLS_LOGIN_URL`: Target URL (default: `https://visas-de.tlscontact.com/visa/ir/irTHR2de/home`).
- `CHECK_INTERVAL`: Base seconds between checks (default: `300`).
- `MIN_CHECK_INTERVAL` / `MAX_CHECK_INTERVAL`: Rate limiter bounds (default: `180` / `420`).
- `JITTER_RATIO`: Fractional jitter (default: `0.20`).
- `SUBSCRIBERS_FILE`: Path to subscriber JSON store (default: `subscribers.json`).
- `APPLICANTS_FILE`: Path to applicant JSON store (default: `applicants.json`).
- `HEADLESS`: `true` or `false` (Chromium headless mode).
- `START_MONITOR_AFTER_LOGIN`: `true` or `false` (login confirmation phase).

## Testing

Run the full pytest suite with coverage enforcement:

```bash
.venv/bin/pytest -q --cov=. --cov-report=term-missing:skip-covered
```

Check code style:

```bash
.venv/bin/ruff check .
```

## License

MIT / Proprietary - specify as needed.
