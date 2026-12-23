"""Write DEMO files (invented numbers, dates relative to today) to try the app without API keys."""

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent


def ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


ADS = [("Ad ID", "Brand", "Headline", "Landing Page", "Start Date", "Status", "Variants"),
       ("demo1", "DEMO Paws", "Fur gone in one swipe", "https://demo-paws.example/products/pet-hair-remover", ago(48), "active", 6),
       ("demo2", "DEMO Fluff", "Your couch will thank you", "https://demo-fluff.example/products/pet-hair-remover-roller", ago(21), "active", 3),
       ("demo3", "DEMO Walk", "No more muddy paws", "https://demo-walk.example/products/dog-paw-washer-cup", ago(35), "active", 4),
       ("demo4", "DEMO Warm", "Warm all winter", "https://demo-warm.example/products/rechargeable-hand-warmer", ago(60), "active", 9)]
REELS = [("url", "account", "caption", "views", "likes", "comments", "date"),
         ("https://instagram.example/reel/demo1", "demo_paws", "Pet hair remover that works. Link in bio", "2.4M", "180K", 3100, ago(9)),
         ("https://instagram.example/reel/demo2", "demo_catmom", "my black couch vs my white cat #pethairremover", "640K", "51K", 800, ago(14)),
         ("https://instagram.example/reel/demo3", "demo_gifts", "Gift for the friend who has everything", "1.3M", "90K", 1500, ago(6)),
         ("https://instagram.example/reel/demo4", "demo_walkies", "Dog paw washer cup after the rain", "85K", "4K", 60, ago(11))]
for name, rows in (("demo-ads.csv", ADS), ("demo-reels.csv", REELS)):
    with (HERE / name).open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
