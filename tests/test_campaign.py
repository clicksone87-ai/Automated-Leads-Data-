"""Campaign restrictions hold for generated and manually edited proposals."""

import pytest

from leads.outreach import campaign


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("fashion boutique", "Fashion & Apparel"),
        ("shopify store", "Ecommerce Design"),
        ("software studio", "UI/UX Design"),
        ("publisher", "Print & Publication"),
        ("animation studio", "Motion Graphics"),
        ("video studio", "Video & Multimedia"),
        ("illustrator", "Illustration & Art"),
        ("newsletter", "Email & Newsletter"),
        ("advertising", "Advertising & Marketing"),
        ("consulting", "Presentation Design"),
        ("salon", "Social Media Design"),
        ("startup", "Branding & Brand Identity"),
        ("restaurant", "Graphic Design"),
    ],
)
def test_service(category: str, expected: str) -> None:
    assert campaign.recommend(category, "working", "https://fixture.example") == expected
    assert campaign.recommend(category, None, None) == "Website & Web Design"
    assert expected in campaign.profile()["services"]


@pytest.mark.parametrize(
    "bad",
    [
        "$200",
        "starting from $100",
        "$100 per month",
        "Hi — team",
        "Hello -- team",
        "Great 👍",
        "[company]",
        "https://bad.example",
        "We are thrilled to offer",
        "Best regards, Sam",
        "office@company.org",
        "+44 2079460018",
    ],
)
def test_campaign_rejects_edited_copy(bad: str) -> None:
    p = campaign.profile()
    with pytest.raises(ValueError):
        campaign.validate(
            "A design idea", bad + "\n\n" + campaign.price_line(p) + "\n\n" + campaign.footer(p)
        )


def test_complete_catalog_and_footer() -> None:
    p = campaign.profile()
    assert len(p["services"]) == 14 and all(p["services"].values())
    assert campaign.footer(p) == (
        "Website: https://clicksone.com/\nBehance: https://www.behance.net/Makkin-sol\n"
        "Fiverr: https://www.fiverr.com/webzyashu?source=gig_page\n\nRegards,\nClicksone Team"
    )
    campaign.validate(
        "Bakery menu", "Hi bakery team,\n\n" + campaign.price_line(p) + "\n\n" + campaign.footer(p)
    )
