"""
ICC Offering Extension Agent — entry point.

Usage:
    python3 run.py           # generate mock data + run agent
    python3 run.py --mock    # only generate mock data
    python3 run.py --agent   # run agent only (mock data must exist)
"""

import sys


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else None

    if mode != "--agent":
        print("── Generating mock data ──────────────────────────────")
        from mock_data import setup_mock_data
        setup_mock_data()
        print()

    if mode != "--mock":
        from agent import run_agent
        run_agent("Process all expiring ICC offerings and generate ratesheets.")


if __name__ == "__main__":
    main()
