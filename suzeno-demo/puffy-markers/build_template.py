"""Writes theme/templates/product.puffy-markers.json: Suzeno page for 3D Puffy Fluffy Markers (DM-875).

Only the facts the owner confirmed: 12 colors, draw -> heat with hot air -> puffs,
heat source NOT included (hair dryer on high heat or craft heat gun), $35.95,
US shipping 7-12 business days, adult supervision when using heat.
No safety / non-toxic / age claims, no Christmas delivery promise.
"""
import json
from pathlib import Path

SHIPPING = "US orders arrive in 7–12 business days."
HEAT = "Heat source not included. Use a hair dryer on high heat or a craft heat gun."

TEMPLATE = {
    "sections": {
        "main": {
            "type": "sz-product",
            "blocks": {
                "perk-1": {"type": "perk", "settings": {"text": "Screen-free fun to share with your kids or grandkids"}},
                "perk-2": {"type": "perk", "settings": {"text": "The magic moment: flat lines puff up into soft 3D art"}},
                "perk-3": {"type": "perk", "settings": {"text": "12 bright colors in one box"}},
                "perk-4": {"type": "perk", "settings": {"text": "Made for Christmas cards, gift tags and sleepover crafts"}},
                "acc-1": {"type": "accordion", "settings": {
                    "title": "How it works",
                    "content": "<ol><li><strong>Draw</strong> or color with the marker. Thicker lines make a bigger puff.</li>"
                               "<li><strong>Heat</strong> the drawing with hot air from a hair dryer on high heat or a craft heat gun.</li>"
                               "<li><strong>Watch it puff</strong> into soft, raised, fluffy 3D art. Let it cool before touching.</li></ol>"
                               "<p>Adult supervision is required when using heat.</p>"}},
                "acc-2": {"type": "accordion", "settings": {
                    "title": "What's in the box",
                    "content": "<ul><li>12 x 3D Puffy Fluffy Markers in 12 colors (model DM-875)</li></ul><p>" + HEAT + "</p>"}},
                "acc-3": {"type": "accordion", "settings": {
                    "title": "Colors",
                    "content": "<p>Red, pink, orange, yellow, lime, green, teal, cyan, blue, purple, black and white.</p>"}},
                "acc-4": {"type": "accordion", "settings": {
                    "title": "Shipping",
                    "content": "<p>" + SHIPPING + "</p>"}},
            },
            "block_order": ["perk-1", "perk-2", "perk-3", "perk-4", "acc-1", "acc-2", "acc-3", "acc-4"],
            "settings": {
                "stock_line": "12 COLORS · DRAW, HEAT & PUFF",
                "rating_text": "",
                "notice": "",
                "bundle_heading": "Your set",
                "show_timer": False,
                "default_tier": 1,
                "gift_text": "",
                "swatches": "",
                "show_size_link": False,
                "show_description": False,
                "sticky_label": "Add to cart",
                "trust_1": "US delivery in 7–12 business days",
                "trust_2": "Secure checkout",
                "trust_3": "12 colors in one box",
                "tier_1_qty": 1, "tier_1_discount": 0, "tier_1_label": "1 box · 12 markers", "tier_1_badge": "",
                "tier_2_qty": 0, "tier_2_discount": 0, "tier_2_label": "", "tier_2_badge": "",
                "tier_3_qty": 0, "tier_3_discount": 0, "tier_3_label": "", "tier_3_badge": "",
            },
        },
        "band": {"type": "sz-band", "settings": {
            "before": "Draw it. Heat it.", "circled": "Watch it puff!", "after": "",
            "text": "Flat lines rise into soft, raised, fluffy 3D art right before their eyes."}},
        "how": {
            "type": "sz-steps",
            "blocks": {
                "s-1": {"type": "item", "settings": {"title": "Draw", "text": "Draw or color with the marker. Thick lines puff up bigger."}},
                "s-2": {"type": "item", "settings": {"title": "Heat", "text": "Blow hot air over it with a hair dryer on high heat or a craft heat gun."}},
                "s-3": {"type": "item", "settings": {"title": "Puff!", "text": "Watch it rise into soft 3D art. Let it cool before touching."}},
            },
            "block_order": ["s-1", "s-2", "s-3"],
            "settings": {"eyebrow": "Adult supervision required when using heat", "heading": "So easy, kids can do it",
                         "numbered": True, "background": "sun-soft"},
        },
        "story": {"type": "sz-story", "settings": {
            "image": "shopify://shop_images/suzeno-puffy-markers-05-screen-free-holiday.jpg",
            "image_right": False,
            "eyebrow": "A screen-free holiday activity",
            "heading": "Put the screens away and make",
            "circled": "something together",
            "text": "<p>Grab a few markers, a stack of thick paper or cardstock, and the grandkids. Draw a snowman, a Christmas tree "
                    "or their name, then heat it and watch their faces when it puffs up.</p>"
                    "<p>Turn the results into Christmas cards, gift tags and keepsakes for the fridge.</p>",
            "button_label": "", "button_link": ""}},
        "faq": {
            "type": "sz-faq-contact",
            "blocks": {
                "q-1": {"type": "question", "settings": {"question": "Which paper works best?", "answer": "<p>Thick paper or cardstock.</p>"}},
                "q-2": {"type": "question", "settings": {"question": "Do I need a heat gun?",
                        "answer": "<p>No. A hair dryer on high heat works, or you can use a craft heat gun. A heat source is not included in the box.</p>"}},
                "q-3": {"type": "question", "settings": {"question": "What age is it for?",
                        "answer": "<p>Adult supervision is required when using heat.</p>"}},
                "q-4": {"type": "question", "settings": {"question": "How long is shipping?", "answer": "<p>" + SHIPPING + "</p>"}},
            },
            "block_order": ["q-1", "q-2", "q-3", "q-4"],
            "settings": {"heading": "Good to know", "open_first": True, "show_contact": True,
                         "tracking_url": "https://t.17track.net/en#nums="},
        },
    },
    "order": ["main", "band", "how", "story", "faq"],
}

if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "theme/templates/product.puffy-markers.json"
    out.write_text(json.dumps(TEMPLATE, ensure_ascii=False, indent=2) + "\n")
    print(out, len(json.dumps(TEMPLATE, ensure_ascii=False, separators=(",", ":"))))
