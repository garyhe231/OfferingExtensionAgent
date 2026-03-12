# ICC Offering Extension Agent

A Claude-powered agent that automatically identifies expiring ICC offerings, reprices them through Cost Library, applies quality heuristics, and outputs two buckets of ratesheets to unblock DCRS and requote automation.

## Problem

Expiring ICC pricing windows block DCRS and requote automation. Operators currently handle this manually — identifying expiring offerings, checking procurement costs, and deciding whether to extend. This agent automates the entire workflow.

## What it does

1. **Load expiring offerings** — identifies all offerings expiring within 14 days (or already expired) that would fail DCRS/requote
2. **Run Cost Library** — fetches current procurement costs for every offering
3. **Apply heuristics** — classifies each offering as Vetted or Unvetted based on:
   - Cost change ≤ 10%
   - New margin ≥ 8%
   - Margin drop ≤ 5 percentage points
4. **Generate ratesheets** — produces two output files:
   - `vetted_just_upload.csv` — safe to extend immediately (+30 days)
   - `unvetted_review.csv` — needs human review before upload
5. **Export CSVs** — ready for operator action

## Requirements

```
pip install anthropic
```

AWS credentials with Bedrock access, or set `ANTHROPIC_API_KEY`.

## Usage

```bash
# Generate mock data + run agent
python3 run.py

# Generate mock data only
python3 run.py --mock

# Run agent only (data must exist)
python3 run.py --agent
```

## Output

- `output/vetted_just_upload.csv` — offerings safe to extend immediately
- `output/unvetted_review.csv` — offerings requiring human review
- `output/vetted_just_upload.json` / `output/unvetted_review.json` — structured data

## Project structure

```
agent.py      — Claude tool-use agent loop
tools.py      — load_expiring_offerings, run_cost_library, apply_heuristics,
                 generate_ratesheets, export_results
mock_data.py  — generates 20 fake expiring offerings across 7 clients
run.py        — entry point
```
