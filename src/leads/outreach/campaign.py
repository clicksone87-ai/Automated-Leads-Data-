"""Business-specific service selection and validation shared by both channels."""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import case, func

from leads.models import Lead
from leads.settings import config_dir

BANNED = (
    "i hope this email finds you well",
    "in today's digital landscape",
    "unlock your business potential",
    "elevate your online presence",
    "revolutionize your digital experience",
    "take your business to the next level",
    "seamlessly transform your brand",
    "leverage cutting-edge solutions",
    "we are thrilled to offer",
    "i came across your esteemed business",
    "i wanted to reach out to you today",
    "your business deserves the best",
    "transform your digital journey",
    "in an ever-evolving digital world",
    "we understand the importance of",
    "stand out in today's competitive market",
    "we would love the opportunity to collaborate",
    "tailored solutions to meet your unique needs",
)
# Each rule maps category evidence to one catalog service.
RULES = (
    ("fashion|apparel|clothing|tailor", "Fashion & Apparel"),
    ("ecommerce|e-commerce|online store|shopify", "Ecommerce Design"),
    ("saas|software|app developer", "UI/UX Design"),
    ("publisher|publishing|bookshop|magazine", "Print & Publication"),
    ("animation|motion graphic", "Motion Graphics"),
    ("video|film|cinema", "Video & Multimedia"),
    ("illustrat|artist|gallery", "Illustration & Art"),
    ("newsletter|email marketing", "Email & Newsletter"),
    ("advertis|marketing agency", "Advertising & Marketing"),
    ("consult|investor|venture", "Presentation Design"),
    ("beauty|salon|fitness|social media", "Social Media Design"),
    ("startup|brand", "Branding & Brand Identity"),
)


def profile() -> dict[str, Any]:
    from leads.settings import get_settings

    custom = get_settings().data_dir / "campaign.json"
    path = custom if custom.exists() else config_dir() / "campaign.json"
    return json.loads(path.read_text(encoding="utf-8"))


def recommend(category: str | None, status: str | None, website: str | None) -> str:
    if not website or status in ("none", "broken", "outdated", "parked", "redirect_social"):
        return "Website & Web Design"
    for pattern, service in RULES:
        if re.search(pattern, category or "", re.I):
            return service
    return "Graphic Design"


def service_expression() -> Any:
    return case(
        (
            Lead.website.is_(None)
            | Lead.website_status.in_(("none", "broken", "outdated", "parked", "redirect_social")),
            "Website & Web Design",
        ),
        *((func.lower(Lead.category).op("~")(pattern), service) for pattern, service in RULES),
        else_="Graphic Design",
    )


def footer(p: dict[str, Any]) -> str:
    return (
        f"Website: {p['website']}\nBehance: {p['behance']}\n"
        f"Fiverr: {p['fiverr']}\n\nRegards,\nClicksone Team"
    )


PRICE_LINES = {
    "en": "The fixed total is ${price} USD for the agreed service from start to finish.",
    "fr": "Le prix total est fixé à ${price} USD pour la prestation convenue, du début à la fin.",
    "de": "Der Gesamtpreis für die vereinbarte Leistung beträgt von Anfang bis Ende ${price} USD.",
    "es": "El precio total del servicio acordado es de ${price} USD, de principio a fin.",
    "it": "Il prezzo totale del servizio concordato è di ${price} USD, dall’inizio alla fine.",
    "pt": "O preço total do serviço acordado é de ${price} USD, do início ao fim.",
    "nl": "De vaste totaalprijs voor de afgesproken dienst is ${price} USD, van begin tot eind.",
    "pl": "Łączna cena za całą uzgodnioną usługę wynosi ${price} USD.",
    "tr": "Kararlaştırılan hizmetin baştan sona sabit toplam ücreti ${price} USD’dir.",
    "ru": "Фиксированная стоимость всей согласованной услуги составляет ${price} USD.",
    "ar": "التكلفة الإجمالية الثابتة للخدمة المتفق عليها من البداية إلى النهاية هي ${price} USD.",
}


def price_line(p: dict[str, Any], language: str = "en") -> str:
    return PRICE_LINES.get(language, PRICE_LINES["en"]).format(price=p["price"])


def validate(subject: str, body: str) -> None:
    p = profile()
    end = footer(p)
    if not body.rstrip().endswith("\n\n" + end):
        raise ValueError("Restore the three approved links and the exact Clicksone Team signature.")
    core = body.rstrip()[: -len(end)].strip()
    matches = [line for code in PRICE_LINES if (line := price_line(p, code)) in core]
    if len(matches) != 1 or core.count(matches[0]) != 1:
        raise ValueError("Keep the fixed total price for the agreed service.")
    content = subject + "\n" + core.replace(matches[0], "")
    if any(phrase in content.lower().replace("’", "'") for phrase in BANNED):
        raise ValueError("Replace the generic marketing language.")
    if re.search(r"[—–]|--|[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f\u200d]|[{}\[\]]", content):
        raise ValueError("Remove decorative punctuation, emojis or placeholders.")
    if re.search(
        r"(?i)(?:https?://|www\.|\w@\w|\b[\w-]+\.[a-z]{2,}\b|[$£€]|"
        r"\b(?:USD|dollars?|deposit|monthly fee|starting (?:at|from)|subscription fee)\b|"
        r"\+?\d[\d ()-]{6,}\d)",
        content,
    ):
        raise ValueError("Remove additional prices, links or contact details.")
    if re.search(r"(?i)\b(?:my name is|this is|i am|i'm) [A-Z][a-z]+ (?:from|at)\b", content):
        raise ValueError("Remove personal sender information.")
    if re.search(
        r"(?im)^(?:regards|best regards|sincerely|cheers|signed|sent from|my name is)\b", content
    ):
        raise ValueError("Use only the campaign signature.")
