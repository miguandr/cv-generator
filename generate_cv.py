#!/usr/bin/env python3
"""
generate_cv.py — main orchestrator for the CV generation pipeline.

Full pipeline:
  1. fetcher.py   — URL → job description text
  2. agent.py     — job description text → cv_data.json  (Claude API)
  3. build_pdf.py — cv_data.json → styled PDF

Usage:
  python generate_cv.py https://jobs.example.com/senior-engineer
  python generate_cv.py --text "We are hiring a Backend Engineer..."
"""

import sys
import json
import argparse
from pathlib import Path

from dotenv import load_dotenv

from fetcher import fetch_job_description
from agent import run_agent
from build_pdf import build_pdf


def main():
    # ── ARGUMENT PARSING ──────────────────────────────────────
    parser = argparse.ArgumentParser(
        description="Generate a tailored CV PDF from a job URL or raw text.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python generate_cv.py https://jobs.example.com/senior-engineer\n"
            "  python generate_cv.py --text 'We are hiring a Backend Engineer...'"
        ),
    )
    # Optional positional URL — XOR with --text enforced manually below
    parser.add_argument("url", nargs="?", help="URL of the job posting to fetch")
    parser.add_argument("--text", type=str, help="Job description as plain text")

    args = parser.parse_args()

    if args.url and args.text:
        parser.error("Provide either a URL or --text, not both.")
    if not args.url and not args.text:
        parser.error("You must provide a job URL or use --text with the job description.")

    # ── SETUP ─────────────────────────────────────────────────
    # script_dir is where this file lives — profile.md, applications/, photo.png
    # are all resolved relative to it.
    script_dir = Path(__file__).parent
    load_dotenv(script_dir / ".env")

    # ── STEP 1: Get the job description text ──────────────────
    if args.url:
        print(f"\nFetching job description from:\n  {args.url}\n")
        try:
            job_description = fetch_job_description(args.url)
        except Exception as e:
            print(f"Error: could not fetch job description.\n  {e}", file=sys.stderr)
            sys.exit(1)
    else:
        job_description = args.text
        print("\nUsing provided job description text.\n")

    # ── STEP 2: Call the Claude agent → cv_data.json ──────────
    # run_agent handles: reading profile.md, calling Claude, gap question loop,
    # writing cv_data.json to applications/ and to the root.
    print("=" * 60)
    print("CV Agent — generating tailored content...")
    print("=" * 60)
    try:
        json_path = run_agent(job_description, script_dir)
    except FileNotFoundError as e:
        print(f"Error: missing required file.\n  {e}", file=sys.stderr)
        sys.exit(1)
    except ValueError as e:
        print(f"Error: agent response was invalid.\n  {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        error_msg = str(e)
        if "api_key" in error_msg.lower() or "authentication" in error_msg.lower():
            print(
                "Error: Anthropic API key not found or invalid.\n"
                "  Make sure ANTHROPIC_API_KEY is set in your .env file.",
                file=sys.stderr,
            )
        else:
            print(f"Error: agent failed.\n  {e}", file=sys.stderr)
        sys.exit(1)

    # ── STEP 3: Load cv_data.json ─────────────────────────────
    # run_agent returns the path to the JSON it just wrote — load it to pass
    # the dict to build_pdf (which needs the data, not just the path).
    with open(json_path, "r", encoding="utf-8") as f:
        cv_data = json.load(f)

    # ── STEP 4: Render the PDF ─────────────────────────────────
    print("\n" + "=" * 60)
    print("PDF Builder — rendering...")
    print("=" * 60)
    try:
        pdf_path = build_pdf(cv_data, str(script_dir))
    except Exception as e:
        print(f"Error: PDF generation failed.\n  {e}", file=sys.stderr)
        sys.exit(1)

    # ── DONE ──────────────────────────────────────────────────
    print(f"\n✓ CV ready: {pdf_path}")


if __name__ == "__main__":
    main()
