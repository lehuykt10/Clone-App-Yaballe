"""Score a product for ORGANIC traffic (not for paid ads).

Rules follow the owner's own checklists: 1M+ views in 30 days as proof, <3 / 3-10 / >10
selling accounts for saturation, viral or conversion >= 4, landed cost < 45% of price,
delivery <= 12 days, supplier has real video. The point weights are a starting guess:
tune them once real sales data exists.
"""

import math
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

PROOF_VIEWS = 1_000_000
SELLER_VIEWS = 100_000
MAX_COST_RATIO = 0.45
MAX_SHIP_DAYS = 12
PAYMENT_FEE = 0.03

RISKS = {
    "Pin / đồ điện, cần chứng nhận an toàn": r"batter(y|ies)|rechargeable|electric|heated|heating|\busb\b|cordless",
    "Y tế / cam kết sức khoẻ": r"pain|relief|medical|therapy|posture|\bcure|arthritis|anxiety|slimming|weight loss",
    "Chất lỏng, thực phẩm, hoá chất": r"serum|cream|supplement|vitamin|gumm(y|ies)|\boil\b|shampoo|cleaner spray|treats?\b|\bgum\b|sea moss|\btea\b|mascara|foundation|mouthwash",
    "Đồ trẻ em rủi ro cao": r"baby (pillow|lounger|nest|walker)|sleep positioner|teether|teething|infant|crib|magnetic balls?",
    "Có thể vi phạm thương hiệu": r"disney|marvel|pokemon|nike|adidas|stanley|lego|barbie|hello kitty|bluey|minecraft|labubu",
}


def find_risks(text: str) -> List[str]:
    return [label for label, rx in RISKS.items() if re.search(rx, text, re.I)]


def evaluate(product: Dict[str, Any], ads: List[Dict[str, Any]], reels: List[Dict[str, Any]],
             now: datetime) -> Dict[str, Any]:
    since = (now - timedelta(days=30)).isoformat()
    recent = [r for r in reels if r["posted_at"] and r["posted_at"] >= since]
    best = max((r["plays"] for r in recent), default=0)
    fails: List[str] = []
    missing: List[str] = []
    notes: List[str] = []

    # 1. Organic proof (40 points)
    organic = 0.0
    if recent:
        organic += 25 * min(max((math.log10(max(best, 1)) - 4) / 2, 0), 1)
        organic += 5 * min(sum(r["plays"] >= SELLER_VIEWS for r in recent), 3)
    if not recent:
        missing.append("Chưa có reel nào trong 30 ngày")
    elif best < PROOF_VIEWS:
        missing.append("Chưa có reel đạt 1 triệu view trong 30 ngày")
    old_best = max((r["plays"] for r in reels if r["posted_at"] and r["posted_at"] < since), default=0)
    if old_best >= PROOF_VIEWS:
        notes.append(f"Từng có reel {old_best:,} view nhưng đã quá 30 ngày: xem có theo mùa hoặc làm lại góc khác được không")
    undated = sum(not r["posted_at"] for r in reels)
    if undated:
        notes.append(f"{undated} reel không có ngày đăng nên không được tính")

    # 2. Paid proof: someone keeps paying, so it probably sells (20 points)
    days = max((a["days_running"] for a in ads if a["days_running"] is not None), default=None)
    advertisers = len({a["page_name"].lower() for a in ads if a["page_name"]})
    variants = max((a["variants"] or 1 for a in ads), default=0)
    paid = 10 * min((days or 0) / 30, 1) + 5 * min(advertisers / 3, 1) + 5 * min(variants / 5, 1)
    if ads and best < SELLER_VIEWS:
        notes.append("Có quảng cáo nhưng chưa có bằng chứng organic: có thể chỉ hợp chạy ads")

    # 3. Saturation (20 points). No check means unknown, never "untapped".
    sellers: Optional[int] = product["seller_accounts"]
    if sellers is None and product["saturation_checked_at"]:
        sellers = len({r["account"] for r in recent if r["is_seller"] and r["plays"] >= SELLER_VIEWS and r["account"]})
    if sellers is None:
        saturation, room = "unknown", 0
        missing.append("Chưa kiểm tra độ bão hoà")
    elif sellers < 3:
        saturation, room = "untapped", 20
    elif sellers <= 10:
        saturation, room = "rising", 10
    else:
        saturation, room = "saturated", 0
        fails.append(f"Bão hoà: {sellers} tài khoản đang bán có video trên 100k view")

    ever = len({r["account"] for r in reels if r["is_seller"] and r["plays"] >= SELLER_VIEWS and r["account"]})
    if ever > (sellers or 0):
        notes.append(f"{ever} tài khoản từng bán và đạt trên 100k view (mọi thời điểm)")

    # 4. Human judgement (20 points)
    viral, convert = product["viral"], product["convert"]
    human = 0.0
    if viral is None or convert is None:
        missing.append("Chưa chấm Viral / Chuyển đổi")
    else:
        human = 2.0 * (viral + convert)
        if max(viral, convert) < 4:
            fails.append("Vùng chết: Viral và Chuyển đổi đều dưới 4")

    # 5. Business gate
    price, cost = product["price"], product["landed_cost"]
    margin = None
    if not price or cost is None:
        missing.append("Chưa có giá bán hoặc giá vốn tới tay khách")
    else:
        margin = round((price * (1 - PAYMENT_FEE) - cost) / price * 100)
        if cost / price >= MAX_COST_RATIO:
            fails.append(f"Giá vốn bằng {cost / price:.0%} giá bán (cần dưới 45%)")
        if not 20 <= price <= 60:
            notes.append("Giá bán ngoài khoảng $20–60")
    if product["ship_days"] is None:
        missing.append("Chưa có thời gian giao hàng")
    elif product["ship_days"] > MAX_SHIP_DAYS:
        fails.append(f"Giao {product['ship_days']} ngày (tối đa 12)")
    if product["supplier_video"] is None:
        missing.append("Chưa hỏi nhà cung cấp về video thật")
    elif not product["supplier_video"]:
        fails.append("Nhà cung cấp không có video thật")
    risks = find_risks(f"{product['name']} {product['keywords']}")
    if risks and not product["risk_cleared"]:
        missing.append("Chưa xác nhận đã kiểm tra rủi ro")

    verdict = "reject" if fails else "watch" if missing else "test"
    return {
        "score": round(organic + paid + room + human), "verdict": verdict,
        "parts": {"organic": round(organic), "paid": round(paid), "saturation": room, "human": round(human)},
        "best_views": best, "ad_days": days, "advertisers": advertisers, "ad_variants": variants,
        "sellers": sellers, "saturation": saturation, "margin": margin,
        "fails": fails, "missing": missing, "notes": notes, "risks": risks,
    }
