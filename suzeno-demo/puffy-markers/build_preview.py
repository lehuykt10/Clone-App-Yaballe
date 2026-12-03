"""Static preview of product.puffy-markers.json, using the Glow Wings preview helpers (same theme markup)."""
import html
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from build_template import TEMPLATE  # noqa: E402  (this folder's template, imported before the glow-wings path is added)
sys.path.insert(0, str(ROOT.parent / "glow-wings"))
import build_preview as gw  # noqa: E402

e = html.escape
OUT = ROOT / "preview"
TITLE = "3D Puffy Fluffy Markers – 12 Colors | Draw, Heat & Watch It Puff"
MEDIA = [
    ("01-hero-box-puffed-art", "3D Puffy Fluffy Markers box of 12 colors with three markers and puffed heart, star, cloud and flower artwork"),
    ("02-draw-heat-puff-steps", "Before and after: a flat red heart drawn with the marker, heated with hot air, puffs into a raised 3D heart"),
    ("03-tips-best-puff", "How-to tips: draw thick lines, heat evenly until it rises, let it cool, adult supervision when heating"),
    ("04-christmas-cards", "Kraft Christmas cards and gift tags decorated with a puffy tree, snowflakes and Merry Christmas lettering"),
    ("05-screen-free-holiday", "Grandparent and child making a puffy snowman picture together at a holiday table"),
    ("06-any-surface", "Puffy designs on a greeting card, T-shirt, cap, pillow and backpack next to the marker box"),
    ("07-12-colors", "All 12 marker colors: red, pink, orange, yellow, lime, green, teal, cyan, blue, purple, black and white"),
    ("08-size-whats-included", "Box measures 5.7 x 5.3 in and each marker 5.3 in long; includes 12 puffy markers in 12 colors"),
]


def section_main(s):
    st = s["settings"]
    media = [(100 + i, f"images/suzeno-puffy-markers-{slug}.jpg", alt) for i, (slug, alt) in enumerate(MEDIA)]
    slides = "".join(f'<div class="slide" data-media-id="{mid}"><img src="{src}" alt="{e(alt)}" loading="eager"></div>'
                     for mid, src, alt in media)
    thumbs = "".join(f'<button class="thumb" type="button" data-i="{i}" aria-label="Photo {i + 1}"><img src="{src}" alt=""></button>'
                     for i, (_, src, _) in enumerate(media))
    perks = "".join(f"<li>{e(b['settings']['text'])}</li>" for k in s["block_order"]
                    for b in [s["blocks"][k]] if b["type"] == "perk")
    acc = "".join(f'<details><summary>{e(b["settings"]["title"])}</summary><div class="ans rte">{b["settings"]["content"]}</div></details>'
                  for k in s["block_order"] for b in [s["blocks"][k]] if b["type"] == "accordion")
    trust = "".join(f"<div>{svg}{e(st[f'trust_{i + 1}'])}</div>" for i, svg in enumerate(gw.TRUST_SVGS))
    product_json = {"id": 1, "title": TITLE, "options": ["Title"], "variants": [
        {"id": 1, "title": "Default Title", "options": ["Default Title"], "price": 3595, "compare_at_price": 0,
         "available": True, "featured_media": None}]}
    config = {"tiers": [{"qty": st[f"tier_{i}_qty"], "off": round(st[f"tier_{i}_discount"] * 100),
                         "label": st[f"tier_{i}_label"], "badge": st[f"tier_{i}_badge"]} for i in (1, 2, 3)],
              "defaultTier": st["default_tier"] - 1, "gift": st["gift_text"], "swatches": st["swatches"], "addons": []}
    return f'''<div class="shopify-section">
<div class="wrap product" data-sz-product>
  <div class="gallery">
    <div class="stage"><div class="slides" data-slides>{slides}</div>
      <button class="arrow prev" type="button" data-prev aria-label="Previous photo">‹</button>
      <button class="arrow next" type="button" data-next aria-label="Next photo">›</button></div>
    <div class="thumbs" role="tablist" aria-label="Product photos" data-thumbs>{thumbs}</div>
  </div>
  <div class="info">
    <div class="stock">{e(st["stock_line"])}</div>
    <h1 class="title">{e(TITLE)}</h1>
    <ul class="perks">{perks}</ul>
    <div class="divider">{e(st["bundle_heading"].upper())}</div>
    <div class="bundles" data-bundles role="radiogroup" aria-label="Choose a bundle"></div>
    <button class="cta" type="button" data-add>Add to cart<small data-add-sub></small></button>
    <p class="err-msg" data-err hidden></p>
    <div class="trust">{trust}</div>
    <div class="acc">{acc}</div>
  </div>
</div>
<div class="sticky" data-sticky><div class="row"><span class="cur">USD</span><button class="cta" type="button" data-sticky-add>{e(st["sticky_label"])}</button></div></div>
<script type="application/json" data-product-json>{json.dumps(product_json)}</script>
<script type="application/json" data-config-json>{json.dumps(config)}</script>
</div>'''


def main():
    OUT.mkdir(exist_ok=True)
    (OUT / "images").mkdir(exist_ok=True)
    for f in (ROOT / "images").glob("*.jpg"):
        shutil.copy(f, OUT / "images" / f.name)
    theme = ROOT.parent / "theme/assets"
    shutil.copy(theme / "suzeno.css", OUT / "suzeno.css")
    shutil.copy(theme / "sz-product.js", OUT / "sz-product.js")
    render = dict(gw.RENDER, **{"sz-product": section_main})
    # header text exactly as it is on the live theme today (store-wide, not part of this product)
    marquee_items = "FREE WORLDWIDE SHIPPING | TAXES & DUTIES INCLUDED | 30-DAY GUARANTEE | ORDER BY DEC 5 FOR US CHRISTMAS DELIVERY".split("|")
    marquee = "".join(f"<span>{e(t.strip())}</span>" for _ in range(2) for t in marquee_items)
    head = gw.HEAD.replace("<title>Glow Wings Preview</title>", "<title>Puffy Markers Preview</title>")
    header = gw.HEADER.replace('trang sản phẩm Glow Wings trên theme Suzeno. Nút "Add to cart" chỉ là demo.',
                               'trang 3D Puffy Markers (suzeno.com/products/puffy-markers). Nút "Add to cart" chỉ là demo. '
                               'Header và footer là phần chung của cả store.')
    body = "".join(render[TEMPLATE["sections"][k]["type"]](TEMPLATE["sections"][k]) for k in TEMPLATE["order"])
    page = (head + "\n" + header.format(marquee=marquee) + '\n<main id="MainContent">' + body + "</main>\n"
            + gw.FOOTER + "\n" + gw.SHIM + '\n<script src="sz-product.js"></script>\n')
    (OUT / "index.html").write_text(page, encoding="utf-8")
    print("wrote", OUT / "index.html")


if __name__ == "__main__":
    main()
