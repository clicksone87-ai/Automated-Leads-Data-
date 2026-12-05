"""Shared storage and active-list rules for normalized business contact details."""

import re

EMAIL = r"^[a-z0-9._%+\-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$"
PLACEHOLDER = (
    r"(^((no-?reply|do-?not-?reply|test|example|placeholder)@)"
    r"|@(example\.(com|net|org)|example|localhost|test\.com)$)"
)
PHONE = r"^\+[1-9][0-9]{6,14}$"
FAKE_PHONE = r"([0-9])\1{6,}$|1234567890$"


def usable_email(value: str | None) -> str | None:
    clean = (value or "").strip().lower()
    return clean if re.fullmatch(EMAIL, clean) and not re.search(PLACEHOLDER, clean) else None


def usable_phone(value: str | None) -> bool:
    return bool(value and re.fullmatch(PHONE, value) and not re.search(FAKE_PHONE, value))


EMAIL_SQL = f"(email ~* '{EMAIL}' AND email !~* '{PLACEHOLDER}')"
PHONE_SQL = f"(phone_e164 ~ '{PHONE}' AND phone_e164 !~ '{FAKE_PHONE}')"
CONTACT_SQL = f"({EMAIL_SQL} OR {PHONE_SQL})"
ACTIVE_SQL = f"status = 'active' AND NOT sanctions_hit AND {CONTACT_SQL}"
