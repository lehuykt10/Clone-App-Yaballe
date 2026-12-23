"""eBay Seller Hub > Reports > Upload file, for accounts without API access."""
import csv
import io

from api.ebay.client import MARKETPLACES
from models import Listing


def export(listings: list[Listing]) -> str:
    """All listings must belong to one marketplace: the site is part of the header."""
    site = MARKETPLACES[listings[0].account.marketplace]
    action = f"*Action(SiteID={site['site']}|Country=CN|Currency={site['currency']}|Version=1193|CC=UTF-8)"
    specifics = list(dict.fromkeys(k for item in listings for k in item.aspects))
    columns = [action, "CustomLabel", "*Category", "*Title", "*ConditionID", "PicURL", "*Description", "*Format",
               "*Duration", "*StartPrice", "*Quantity", "*Location", "Relationship", "RelationshipDetails",
               "ShippingProfileName", "ReturnProfileName", "PaymentProfileName", *(f"*C:{s}" for s in specifics)]
    out = io.StringIO()
    writer = csv.DictWriter(out, columns, restval="")
    writer.writeheader()
    for item in listings:
        variants = [v for v in item.variants if v.enabled]
        base = {
            action: "Add", "CustomLabel": item.group_key, "*Category": item.category_id, "*Title": item.title,
            "*ConditionID": 1000, "PicURL": "|".join(item.images), "*Description": item.description,
            "*Format": "FixedPrice", "*Duration": "GTC", "*Location": (item.account.config or {}).get("city", "China"),
            **{f"*C:{k}": "|".join(v) for k, v in item.aspects.items()},
        }
        if len(variants) == 1:
            v = variants[0]
            writer.writerow({**base, "CustomLabel": v.sku, "*StartPrice": v.price, "*Quantity": v.quantity})
            continue
        specs: dict[str, list[str]] = {}
        for v in variants:
            for name, value in v.options.items():
                if value not in specs.setdefault(name, []):
                    specs[name].append(value)
        writer.writerow({**base, "RelationshipDetails": "|".join(f"{n}={';'.join(x)}" for n, x in specs.items())})
        for v in variants:
            writer.writerow({
                "CustomLabel": v.sku, "Relationship": "Variation", "*StartPrice": v.price, "*Quantity": v.quantity,
                "RelationshipDetails": "|".join(f"{n}={x}" for n, x in v.options.items()), "PicURL": v.image or "",
            })
    return out.getvalue()
