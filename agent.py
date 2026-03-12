"""
ICC Offering Extension Agent

Uses Claude with tool use to automatically identify expiring ICC offerings,
reprice them through Cost Library, apply quality heuristics, and output
two buckets of ratesheets:
  1. Vetted — Just Upload (safe to extend immediately)
  2. Unvetted — Review Required (needs human review)

Goal: unblock DCRS and requote automation by keeping pricing windows current.
"""

import json
import os
import anthropic
import tools

if os.environ.get("ANTHROPIC_API_KEY"):
    client = anthropic.Anthropic()
    MODEL = "claude-opus-4-6"
else:
    client = anthropic.AnthropicBedrock(aws_region="us-east-1")
    MODEL = "arn:aws:bedrock:us-east-1:013986332596:application-inference-profile/gdsg22td462g"

# ── Tool definitions ──────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "load_expiring_offerings",
        "description": (
            "Load all ICC offerings expiring within 14 days (or already expired) "
            "that would block DCRS or requote automation if not extended."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "run_cost_library",
        "description": (
            "Fetch current procurement costs from Cost Library for a list of offering IDs. "
            "Returns new cost, new margin, and cost delta % per offering. "
            "Some offerings may fail (no active rate for lane/carrier)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "offering_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of offering IDs to price through Cost Library",
                },
            },
            "required": ["offering_ids"],
        },
    },
    {
        "name": "apply_heuristics",
        "description": (
            "Check each offering against quality heuristics to determine if it is safe to "
            "auto-extend (Vetted) or needs human review (Unvetted). "
            "Heuristics: cost delta ≤10%, margin ≥8%, margin drop ≤5pp."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "offerings": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "List of offering dicts from load_expiring_offerings",
                },
                "cost_library_results": {
                    "type": "object",
                    "description": "Dict of offering_id → Cost Library result from run_cost_library",
                },
            },
            "required": ["offerings", "cost_library_results"],
        },
    },
    {
        "name": "generate_ratesheets",
        "description": (
            "Produce two output ratesheets: "
            "1) Vetted (Just Upload) — safe to extend, "
            "2) Unvetted (Review Required) — needs human review. "
            "Extends all vetted offerings by 30 days."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "vetted":   {"type": "array", "items": {"type": "object"},
                             "description": "Vetted offerings from apply_heuristics"},
                "unvetted": {"type": "array", "items": {"type": "object"},
                             "description": "Unvetted offerings from apply_heuristics"},
            },
            "required": ["vetted", "unvetted"],
        },
    },
    {
        "name": "export_results",
        "description": "Export both ratesheets (vetted and unvetted) as CSV files for upload and review.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]

# ── Tool dispatcher ───────────────────────────────────────────────────────────

def dispatch(tool_name: str, tool_input: dict) -> str:
    fn = {
        "load_expiring_offerings": tools.load_expiring_offerings,
        "run_cost_library":        tools.run_cost_library,
        "apply_heuristics":        tools.apply_heuristics,
        "generate_ratesheets":     tools.generate_ratesheets,
        "export_results":          tools.export_results,
    }.get(tool_name)

    if fn is None:
        return json.dumps({"error": f"Unknown tool: {tool_name}"})
    try:
        result = fn(**tool_input)
        return json.dumps(result, indent=2)
    except Exception as e:
        return json.dumps({"error": str(e)})


# ── Agent loop ────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are the ICC Offering Extension Agent for Flexport.

Your job is to automatically identify expiring ICC offerings that are blocking DCRS and
requote automation, reprice them through Cost Library, and output two buckets of ratesheets:

  1. Vetted — Just Upload: offerings that passed all quality heuristics (safe to extend)
  2. Unvetted — Review Required: offerings that failed heuristics or couldn't be priced

Heuristics for safe extension (must pass ALL):
  • Cost Library returned a valid rate
  • Procurement cost change ≤ 10%
  • New margin ≥ 8%
  • Margin did not drop more than 5 percentage points

Workflow:
1. Load expiring offerings
2. Run all through Cost Library
3. Apply heuristics to classify each
4. Generate the two ratesheets
5. Export to CSV

At the end, give a clean operator summary: total in scope, vetted vs unvetted breakdown,
which clients/modes are most affected, and what actions are needed."""


def run_agent(user_message: str = "Process all expiring ICC offerings and generate ratesheets."):
    print(f"\n{'='*60}")
    print("ICC Offering Extension Agent")
    print(f"{'='*60}\n")

    messages = [{"role": "user", "content": user_message}]

    while True:
        response = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )

        for block in response.content:
            if hasattr(block, "text"):
                print(block.text)

        if response.stop_reason == "end_turn":
            break

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    # Don't print full input for large payloads
                    input_preview = {}
                    for k, v in block.input.items():
                        if isinstance(v, list) and len(v) > 3:
                            input_preview[k] = f"[{len(v)} items]"
                        elif isinstance(v, dict) and len(v) > 3:
                            input_preview[k] = f"{{{len(v)} keys}}"
                        else:
                            input_preview[k] = v
                    print(f"\n▶ {block.name}({json.dumps(input_preview) if input_preview else ''})")

                    result_str  = dispatch(block.name, block.input)
                    result_data = json.loads(result_str)

                    if result_data.get("ok") is False:
                        print(f"  ✗ {result_data.get('error', 'Failed')}")
                    else:
                        _print_result_summary(block.name, result_data)

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result_str,
                    })

            assistant_content = []
            for block in response.content:
                if block.type == "text":
                    assistant_content.append({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    assistant_content.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    })

            messages.append({"role": "assistant", "content": assistant_content})
            messages.append({"role": "user", "content": tool_results})


def _print_result_summary(tool_name: str, result: dict):
    if tool_name == "load_expiring_offerings":
        print(f"  ✓ {result['total_in_scope']} in scope | "
              f"{result['already_expired']} expired | "
              f"{result['expiring_within_14_days']} expiring soon")
        for client, count in result.get("by_client", {}).items():
            print(f"    · {client}: {count}")
    elif tool_name == "run_cost_library":
        print(f"  ✓ Priced {result['processed']} offerings | "
              f"{result['errors']} errors")
        for e in result.get("error_details", []):
            print(f"    ✗ {e}")
    elif tool_name == "apply_heuristics":
        print(f"  ✓ Vetted (safe to upload): {result['vetted_count']} | "
              f"Unvetted (needs review): {result['unvetted_count']}")
        for o in result.get("unvetted", []):
            print(f"    ⚠ {o['offering_id']} ({o['client']}): {o['reason']}")
    elif tool_name == "generate_ratesheets":
        print(f"  ✓ Vetted ratesheet:   {result['vetted_file']} ({result['vetted_count']} offerings)")
        print(f"  ✓ Unvetted ratesheet: {result['unvetted_file']} ({result['unvetted_count']} offerings)")
    elif tool_name == "export_results":
        print(f"  ✓ {result['vetted_csv']} ({result['vetted_rows']} rows)")
        print(f"  ✓ {result['unvetted_csv']} ({result['unvetted_rows']} rows)")
