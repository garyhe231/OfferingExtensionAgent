# ICC Offering Extension Agent

A Claude AI agent that automatically identifies expiring ICC offerings, reprices them through Cost Library, applies quality/safety heuristics, and outputs two operator-ready ratesheet buckets to unblock DCRS and requote automation.

Part of the [Project Umbra](https://github.com/garyhe231/UmbraDashboard) freight automation suite. A companion proactive failure monitor is available at [DCRSFailureMonitor](https://github.com/garyhe231/DCRSFailureMonitor).

---

## The Problem

ICC pricing windows have expiry dates. When a window expires, DCRS and requote automation breaks for every shipment on that lane — operators have to manually identify expiring offerings, pull procurement costs from Cost Library, decide whether the margin still holds, and re-upload a new ratesheet. This is done across dozens of offerings every week.

This agent automates the entire pipeline end-to-end, with a human checkpoint only for offerings that fail the safety heuristics.

---

## What It Does

Five tools run in sequence:

| Step | Tool | Output |
|---|---|---|
| 1 | `load_expiring_offerings` | All offerings expiring within 14 days (or already expired) that block DCRS/requote |
| 2 | `run_cost_library` | Current procurement costs for every offering from Cost Library |
| 3 | `apply_heuristics` | Each offering classified as **Vetted** or **Unvetted** |
| 4 | `generate_ratesheets` | Two JSON files: `vetted_just_upload.json`, `unvetted_review.json` |
| 5 | `export_results` | Two CSV files ready for upload or operator review |

---

## Heuristics

An offering is **Vetted** (safe to auto-extend) only if it passes all three checks:

| Check | Threshold | What it catches |
|---|---|---|
| Cost delta | ≤ 10% | Procurement cost spike — extending would compress margin further |
| New margin | ≥ 8% | Absolute floor — below this the shipment is unprofitable |
| Margin drop | ≤ 5 pp | Relative drop — catches cases where margin was high but is eroding fast |

Fail any check → **Unvetted** (needs human review before upload).
Cost Library error → **Unvetted** (can't safely price without current costs).

All vetted offerings are extended by **+30 days**.

---

## Output Files

```
output/
├── vetted_just_upload.csv    # Safe to upload immediately — no review needed
├── vetted_just_upload.json
├── unvetted_review.csv       # Needs human review before upload
└── unvetted_review.json
```

### `vetted_just_upload.csv` columns
`offering_id`, `client`, `mode`, `origin`, `dest`, `carrier`, `sell_rate`, `new_cost`, `new_margin_pct`, `cost_delta_pct`, `old_expiry`, `new_expiry`, `action`

### `unvetted_review.csv` columns
`offering_id`, `client`, `mode`, `origin`, `dest`, `carrier`, `sell_rate`, `new_cost`, `new_margin_pct`, `cost_delta_pct`, `old_expiry`, `reason`, `action`

---

## Usage

### Requirements

```bash
pip3 install anthropic
```

### Run (generate mock data + run agent)

```bash
python3 run.py
```

### Other modes

```bash
python3 run.py --mock    # generate mock data only
python3 run.py --agent   # run agent only (data/expiring_offerings.json must exist)
```

---

## Mock Data

`mock_data.py` generates two input files under `data/`:

| File | Contents |
|---|---|
| `expiring_offerings.json` | 20 offerings across 8 clients, 7 origins, 5 destinations, 4 modes — expiry dates ranging from 2 days ago to 10 days from now |
| `cost_library_rates.json` | Simulated Cost Library repricing results per offering |

Cost Library outcomes are distributed to create realistic heuristic results:

| Outcome | Weight | Effect on heuristics |
|---|---|---|
| Stable (±2%) | 40% | Passes all checks |
| Moderate increase (2–8%) | 25% | Usually passes |
| Large increase (12–35%) | 15% | Fails cost delta check |
| Decrease (3–15%) | 15% | Passes all checks |
| Error (no rate available) | 5% | Unvetted immediately |

---

## Project Structure

```
OfferingExtensionAgent/
├── agent.py        # Claude tool-use loop (Anthropic SDK / AWS Bedrock)
├── tools.py        # 5 tool implementations
├── mock_data.py    # Generates data/expiring_offerings.json and cost_library_rates.json
└── run.py          # Entry point with --mock / --agent flags
```

---

## Auth

Uses AWS Bedrock by default (no API key needed if AWS credentials are configured). Set `ANTHROPIC_API_KEY` to use the Anthropic API directly instead.

---

## Dashboard

This agent is integrated into the [Project Umbra Dashboard](https://github.com/garyhe231/UmbraDashboard). The dashboard reads the vetted/unvetted CSVs and displays offering counts, vetted %, and a full table with `Vetted` / `Review` bucket tags.
