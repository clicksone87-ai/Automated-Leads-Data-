"""WhatsApp messages a person sends by hand from the dashboard.

Nothing here talks to WhatsApp. The dashboard opens a wa.me link with the text filled in,
and the person presses Send in their own WhatsApp Business app. Whether a number is on
WhatsApp is never checked here: WhatsApp itself says so when the chat opens (and offers
to invite the number), so no checker or unofficial API is used.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from leads.models import Channel, Lead, LeadStatus, Outreach, Suppression
from leads.settings import Settings

AFTER_REPLY = "whatsapp_after_reply"
# For a business that shows a WhatsApp number itself and so invites contact there.
FIRST = "whatsapp_first"
# For any other phone number of the business, clicked in the dashboard.
PHONE = "whatsapp_phone"
NO_LINK = "[add the mock-up link]"


class WhatsAppError(Exception):
    pass


@dataclass(slots=True)
class WhatsAppState:
    number: str | None = None
    text: str = ""
    language: str = "en"
    replied: bool = False
    public: bool = False  # the business shows this number for WhatsApp itself
    opened_at: datetime | None = None
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _replied(session: Session, lead_id: str) -> bool:
    return bool(
        session.scalar(
            select(
                exists().where(
                    (Outreach.lead_id == lead_id)
                    & (Outreach.channel == Channel.EMAIL)
                    & Outreach.replied_at.is_not(None)
                    & ~Outreach.opted_out
                )
            )
        )
    )


def _number(lead: Lead) -> str | None:
    """The number shown for WhatsApp, else the business's own phone number."""
    return lead.whatsapp_number or lead.phone_e164 or None


def state(session: Session, lead: Lead, settings: Settings) -> WhatsAppState:
    """Whether this lead may get a WhatsApp message now, and the suggested text."""
    replied = _replied(session, lead.lead_id)
    result = WhatsAppState(replied=replied, number=_number(lead), public=bool(lead.whatsapp_number))
    result.opened_at = session.scalar(
        select(Outreach.drafted_at).where(
            (Outreach.lead_id == lead.lead_id) & (Outreach.channel == Channel.WHATSAPP)
        )
    )
    if lead.status != LeadStatus.ACTIVE:
        result.blockers.append("This business is closed.")
    if lead.sanctions_hit:
        result.blockers.append("This business matches a sanctions list.")
    keys = [
        k.lower() for k in (lead.email, lead.phone_e164, lead.whatsapp_number, result.number) if k
    ]
    if lead.email and "@" in lead.email:
        keys.append(lead.email.rpartition("@")[2].lower())
    if keys and session.scalar(select(exists().where(Suppression.email_or_phone.in_(keys)))):
        result.blockers.append("This contact has opted out.")
    from leads.contact import usable_phone

    if result.number and not usable_phone(result.number):
        result.blockers.append("A valid WhatsApp number is required.")
    if result.number is None:
        result.blockers.append("There is no phone or WhatsApp number for this business.")
    elif result.opened_at is None and session.scalar(
        select(
            exists().where(
                (Outreach.channel == Channel.WHATSAPP) & (Outreach.recipient == result.number)
            )
        )
    ):
        result.blockers.append("This number was already messaged for another lead.")
    if not lead.whatsapp_permission:
        result.blockers.append(
            "Confirm the WhatsApp number and record channel-specific permission first."
        )
    if lead.email and not replied and not lead.whatsapp_permission:
        result.warnings.append("Email is the default channel for business proposals.")
    if result.blockers:
        return result
    row = session.scalar(
        select(Outreach).where(Outreach.lead_id == lead.lead_id, Outreach.channel == "whatsapp")
    )
    if row:
        result.text = row.prepared_body or ""
        if row.sent_at or row.stage == "unreachable":
            result.blockers.append(
                "This conversation has already been contacted or marked unreachable."
            )
    return result


def record_opened(session: Session, lead: Lead, settings: Settings) -> datetime:
    """Remember that the person opened WhatsApp for this lead; repeats keep the first time."""
    current = state(session, lead, settings)
    if current.blockers:
        raise WhatsAppError(current.blockers[0])
    if current.opened_at is not None:
        return current.opened_at
    raise WhatsAppError("Generate and review a message before opening WhatsApp.")
