"""
Tools for the ICC Offering Extension Agent.

Tool catalogue:
  load_expiring_offerings   - load offerings that are expiring and blocking DCRS/requote
  run_cost_library          - fetch current procurement costs for a set of offerings
  apply_heuristics          - check each offering against quality/safety heuristics
  generate_ratesheets       - produce two output buckets: Vetted and Unvetted
  export_results            - write final CSV ratesheets for upload/review
"""

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

DATA_DIR   = Path("data")
OUTPUT_DIR = Path("output")

# ── Heuristic thresholds ──────────────────────────────────────────────────────
MAX_COST_DELTA_PCT  = 0.10   # cost increased >10% → flag
MIN_MARGIN_PCT      = 0.08   # margin below 8% → flag
MAX_MARGIN_DROP_PCT = 0.05   # margin dropped >5pp → flag
EXPIRY_WINDOW_DAYS  = 14     # offerings expiring within 14 days are in scope


def _load_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _save_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2))


# ── tools ─────────────────────────────────────────────────────────────────────

def load_expiring_offerings() -> dict:
    """
    Load all offerings expiring within the next 14 days (or already expired)
    that would block DCRS or requote automation if not extended.
    """
    data = _load_json(DATA_DIR / "expiring_offerings.json")
    if not data:
        return {"ok": False, "error": "expiring_offerings.json not found"}

    today = date.today()
    cutoff = today + timedelta(days=EXPIRY_WINDOW_DAYS)

    in_scope = [
        o for o in data["offerings"]
        if date.fromisoformat(o["expiry_date"]) <= cutoff
    ]

    already_expired = [o for o in in_scope if date.fromisoformat(o["expiry_date"]) < today]
    expiring_soon   = [o for o in in_scope if date.fromisoformat(o["expiry_date"]) >= today]

    by_client = {}
    for o in in_scope:
        by_client.setdefault(o["client"], 0)
        by_client[o["client"]] += 1

    by_mode = {}
    for o in in_scope:
        by_mode.setdefault(o["mode"], 0)
        by_mode[o["mode"]] += 1

    return {
        "ok": True,
        "total_in_scope": len(in_scope),
        "already_expired": len(already_expired),
        "expiring_within_14_days": len(expiring_soon),
        "by_client": by_client,
        "by_mode": by_mode,
        "offerings": in_scope,
    }


def run_cost_library(offering_ids: list) -> dict:
    """
    Fetch current procurement costs from Cost Library for a list of offering IDs.
    Returns new cost, new margin, and cost delta % for each offering.
    """
    rates = _load_json(DATA_DIR / "cost_library_rates.json")
    if not rates:
        return {"ok": False, "error": "cost_library_rates.json not found"}

    results = {}
    errors  = []
    for oid in offering_ids:
        r = rates.get(oid)
        if not r:
            errors.append(f"No Cost Library result for {oid}")
        elif not r.get("ok"):
            errors.append(f"{oid}: {r.get('error')}")
            results[oid] = r
        else:
            results[oid] = r

    ok_count  = sum(1 for r in results.values() if r.get("ok"))
    err_count = len(errors)

    return {
        "ok": True,
        "processed": ok_count,
        "errors": err_count,
        "error_details": errors,
        "results": results,
    }


def apply_heuristics(offerings: list, cost_library_results: dict) -> dict:
    """
    Check each offering against quality heuristics to determine if it is
    safe to auto-extend (Vetted) or needs human review (Unvetted).

    Heuristics:
      PASS all of:
        1. Cost Library returned a valid rate
        2. Cost delta ≤ 10% (procurement cost hasn't spiked)
        3. New margin ≥ 8%
        4. Margin did not drop more than 5pp from original
      FAIL any → Unvetted (needs review)
      Can't process → Unvetted (no Cost Library result)
    """
    vetted   = []
    unvetted = []

    for o in offerings:
        oid = o["offering_id"]
        cl  = cost_library_results.get(oid, {})
        failures = []

        if not cl.get("ok"):
            unvetted.append({
                **o,
                "heuristic_result": "unvetted",
                "reason": cl.get("error", "Cost Library error — could not process"),
                "new_cost": None,
                "new_margin": None,
                "cost_delta_pct": None,
            })
            continue

        new_cost       = cl["new_cost"]
        new_margin     = cl["new_margin"]
        cost_delta_pct = cl["cost_delta_pct"]
        orig_margin    = o["original_margin"]
        margin_drop    = orig_margin - new_margin

        if cost_delta_pct > MAX_COST_DELTA_PCT:
            failures.append(
                f"Cost increased {cost_delta_pct*100:.1f}% (threshold: {MAX_COST_DELTA_PCT*100:.0f}%)"
            )
        if new_margin < MIN_MARGIN_PCT:
            failures.append(
                f"Margin {new_margin*100:.1f}% below minimum {MIN_MARGIN_PCT*100:.0f}%"
            )
        if margin_drop > MAX_MARGIN_DROP_PCT:
            failures.append(
                f"Margin dropped {margin_drop*100:.1f}pp (threshold: {MAX_MARGIN_DROP_PCT*100:.0f}pp)"
            )

        record = {
            **o,
            "new_cost":       new_cost,
            "new_margin":     new_margin,
            "cost_delta_pct": cost_delta_pct,
            "margin_drop_pp": round((orig_margin - new_margin) * 100, 2),
        }

        if failures:
            unvetted.append({
                **record,
                "heuristic_result": "unvetted",
                "reason": "; ".join(failures),
            })
        else:
            vetted.append({
                **record,
                "heuristic_result": "vetted",
                "reason": "Passed all heuristics",
            })

    return {
        "ok": True,
        "total": len(vetted) + len(unvetted),
        "vetted_count":   len(vetted),
        "unvetted_count": len(unvetted),
        "vetted":   vetted,
        "unvetted": unvetted,
    }


def generate_ratesheets(vetted: list, unvetted: list) -> dict:
    """
    Produce two output ratesheets:
      1. Vetted — Just Upload: safe to extend immediately
      2. Unvetted — Review Required: needs human review before upload
    """
    OUTPUT_DIR.mkdir(exist_ok=True)

    vetted_path   = OUTPUT_DIR / "vetted_just_upload.json"
    unvetted_path = OUTPUT_DIR / "unvetted_review.json"

    today = date.today()
    extension_days = 30  # extend all offerings by 30 days

    vetted_sheets = []
    for o in vetted:
        new_expiry = (date.fromisoformat(o["expiry_date"]) + timedelta(days=extension_days)).strftime("%Y-%m-%d")
        vetted_sheets.append({
            "offering_id":   o["offering_id"],
            "client":        o["client"],
            "mode":          o["mode"],
            "origin":        o["origin"],
            "dest":          o["dest"],
            "carrier":       o["carrier"],
            "sell_rate":     o["sell_rate"],
            "new_cost":      o["new_cost"],
            "new_margin_pct":round(o["new_margin"] * 100, 2),
            "cost_delta_pct":round(o["cost_delta_pct"] * 100, 2),
            "old_expiry":    o["expiry_date"],
            "new_expiry":    new_expiry,
            "action":        "UPLOAD — extend offering",
        })

    unvetted_sheets = []
    for o in unvetted:
        unvetted_sheets.append({
            "offering_id":   o["offering_id"],
            "client":        o["client"],
            "mode":          o["mode"],
            "origin":        o["origin"],
            "dest":          o["dest"],
            "carrier":       o["carrier"],
            "sell_rate":     o["sell_rate"],
            "new_cost":      o.get("new_cost"),
            "new_margin_pct":round(o["new_margin"] * 100, 2) if o.get("new_margin") else None,
            "cost_delta_pct":round(o["cost_delta_pct"] * 100, 2) if o.get("cost_delta_pct") else None,
            "old_expiry":    o["expiry_date"],
            "reason":        o["reason"],
            "action":        "REVIEW before upload",
        })

    _save_json(vetted_path,   vetted_sheets)
    _save_json(unvetted_path, unvetted_sheets)

    return {
        "ok": True,
        "vetted_file":   str(vetted_path),
        "unvetted_file": str(unvetted_path),
        "vetted_count":   len(vetted_sheets),
        "unvetted_count": len(unvetted_sheets),
        "vetted_preview":   vetted_sheets[:3],
        "unvetted_preview": unvetted_sheets[:3],
    }


def export_results() -> dict:
    """Export both ratesheets as CSV files for upload / operator review."""
    OUTPUT_DIR.mkdir(exist_ok=True)

    def write_csv(json_path: Path, csv_path: Path) -> int:
        data = _load_json(json_path)
        if not data:
            return 0
        with open(csv_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=data[0].keys())
            writer.writeheader()
            writer.writerows(data)
        return len(data)

    v_count = write_csv(
        OUTPUT_DIR / "vetted_just_upload.json",
        OUTPUT_DIR / "vetted_just_upload.csv",
    )
    u_count = write_csv(
        OUTPUT_DIR / "unvetted_review.json",
        OUTPUT_DIR / "unvetted_review.csv",
    )

    return {
        "ok": True,
        "vetted_csv":   str(OUTPUT_DIR / "vetted_just_upload.csv"),
        "unvetted_csv": str(OUTPUT_DIR / "unvetted_review.csv"),
        "vetted_rows":   v_count,
        "unvetted_rows": u_count,
    }
