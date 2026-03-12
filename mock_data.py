"""
Generate mock ICC offering data for testing the Offering Extension Agent.

Simulates:
  - Offerings nearing expiry that would block DCRS/requote
  - Cost Library repricing results
  - Heuristic check inputs (cost delta, margin, lane quality)

Produces:
  - data/expiring_offerings.json   — offerings about to expire
  - data/cost_library_rates.json   — current procurement costs per lane
"""

import json
import random
from pathlib import Path
from datetime import date, timedelta

DATA_DIR = Path("data")

MODES    = ["Air", "Ocean FCL", "Ocean LCL", "Trucking"]
ORIGINS  = ["CNSHA", "CNNGB", "HKHKG", "JPNRT", "DEHAM", "INBOM", "VNSGN"]
DESTS    = ["USLAX", "USORD", "USNYC", "USHOU", "USMIAMI"]
CLIENTS  = ["Cisco", "Bosch", "Lululemon", "SpaceX", "Extreme Networks",
            "PKDC", "Rural King", "Rhode Skin"]
CARRIERS = ["Maersk", "COSCO", "Evergreen", "MSC", "Lufthansa Cargo",
            "United Airlines Cargo", "FedEx Freight"]

# Heuristic thresholds
MAX_COST_DELTA_PCT   = 0.10   # flag if cost changed >10%
MAX_MARGIN_DROP_PCT  = 0.05   # flag if margin dropped >5pp
MIN_MARGIN_PCT       = 0.08   # flag if margin below 8%


def _rand_date(offset_min, offset_max):
    d = date.today() + timedelta(days=random.randint(offset_min, offset_max))
    return d.strftime("%Y-%m-%d")


def _rand_offering_id():
    return f"OFF-{random.randint(100000, 999999)}"


def generate_offerings():
    offerings = []
    for _ in range(20):
        mode   = random.choice(MODES)
        origin = random.choice(ORIGINS)
        dest   = random.choice(DESTS)
        client = random.choice(CLIENTS)

        # Current sell rate (what client pays)
        sell_rate = round(random.uniform(400, 4500), 2)
        # Original cost when offering was created
        original_cost = round(sell_rate * random.uniform(0.72, 0.88), 2)
        original_margin = round((sell_rate - original_cost) / sell_rate, 4)

        offerings.append({
            "offering_id":       _rand_offering_id(),
            "client":            client,
            "mode":              mode,
            "origin":            origin,
            "dest":              dest,
            "carrier":           random.choice(CARRIERS),
            "sell_rate":         sell_rate,
            "currency":          "USD",
            "original_cost":     original_cost,
            "original_margin":   original_margin,
            "expiry_date":       _rand_date(-2, 10),   # some already expired, some expiring soon
            "contract_id":       f"CONTRACT-{random.randint(1000, 9999)}",
            "dcrs_blocked":      False,   # will be set by agent
            "requote_blocked":   False,
        })

    return offerings


def generate_cost_library_rates(offerings: list) -> dict:
    """
    Simulate Cost Library returning current procurement costs.
    Some lanes have significant cost increases (will fail heuristics),
    some are stable, some have errors (can't be processed).
    """
    rates = {}
    for o in offerings:
        lane_key = f"{o['origin']}-{o['dest']}-{o['mode']}"

        outcome = random.choices(
            ["stable", "moderate_increase", "large_increase", "decrease", "error"],
            weights=[40, 25, 15, 15, 5]
        )[0]

        if outcome == "error":
            rates[o["offering_id"]] = {
                "offering_id": o["offering_id"],
                "ok": False,
                "error": "Cost Library: no active rate for this lane/carrier combination",
            }
        else:
            multiplier = {
                "stable":           random.uniform(0.98, 1.02),
                "moderate_increase":random.uniform(1.02, 1.08),
                "large_increase":   random.uniform(1.12, 1.35),
                "decrease":         random.uniform(0.85, 0.97),
            }[outcome]

            new_cost = round(o["original_cost"] * multiplier, 2)
            new_margin = round((o["sell_rate"] - new_cost) / o["sell_rate"], 4)
            cost_delta_pct = round((new_cost - o["original_cost"]) / o["original_cost"], 4)

            rates[o["offering_id"]] = {
                "offering_id":    o["offering_id"],
                "ok":             True,
                "lane_key":       lane_key,
                "new_cost":       new_cost,
                "new_margin":     new_margin,
                "cost_delta_pct": cost_delta_pct,
                "outcome":        outcome,
            }

    return rates


def setup_mock_data():
    DATA_DIR.mkdir(exist_ok=True)
    offerings = generate_offerings()
    cost_rates = generate_cost_library_rates(offerings)

    (DATA_DIR / "expiring_offerings.json").write_text(
        json.dumps({"generated_at": date.today().strftime("%Y-%m-%d"),
                    "count": len(offerings), "offerings": offerings}, indent=2)
    )
    (DATA_DIR / "cost_library_rates.json").write_text(
        json.dumps(cost_rates, indent=2)
    )

    today = date.today()
    expiring_soon = sum(
        1 for o in offerings
        if date.fromisoformat(o["expiry_date"]) <= today + timedelta(days=7)
    )
    print(f"Generated {len(offerings)} offerings")
    print(f"  Expiring within 7 days: {expiring_soon}")
    print(f"  Clients: {len(set(o['client'] for o in offerings))}")
    return offerings, cost_rates


if __name__ == "__main__":
    setup_mock_data()
