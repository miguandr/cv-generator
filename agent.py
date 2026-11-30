#!/usr/bin/env python3
"""
agent.py — Claude API integration for the CV generation engine.

Phase 2 of the CV pipeline:
  - Reads profile.md (master profile) + agent_instructions.md
  - Sends job description to Claude
  - Gets back structured cv_data + gap_questions + profile_updates
  - Handles the gap question loop interactively
  - Writes cv_data.json to disk
  - Updates profile.md with any new info Claude extracted

Public API:
  run_agent(job_description, script_dir) -> path to saved cv_data.json
"""

import json
import sys
import argparse
from pathlib import Path
from datetime import datetime

# Load environment variables from .env before importing anthropic
# This must happen before we use the API key
from dotenv import load_dotenv
import anthropic


# ---------------------------------------------------------------------------
# Prompt helpers
# ---------------------------------------------------------------------------

def _build_system_prompt(profile: str, instructions: str) -> str:
    """
    Build the system prompt that Claude receives on every call.

    We inject profile.md and agent_instructions.md here so Claude has
    full context without us having to repeat it in every user message.
    The critical part is the JSON-only instruction — Claude MUST NOT
    return anything outside the JSON envelope, or json.loads() will fail.
    """
    return f"""
You are a CV specialist. Your job is to take a job description and produce a
perfectly tailored CV for the candidate described in the master profile below,
following the agent instructions below.

=== AGENT INSTRUCTIONS ===
{instructions}

=== MASTER PROFILE ===
{profile}

=== OUTPUT FORMAT (MANDATORY) ===
You MUST respond with ONLY valid JSON. No explanation, no markdown fences, no
preamble. The root object must have exactly these three keys:

{{
  "cv_data": {{
    "meta": {{
      "output_filename": "applications/[company]_[role]_[YYYY-MM].pdf",
      "job_title_applied": "...",
      "job_url": "..."
    }},
    "header": {{
      "name": "<full name from profile>",
      "role": "...",
      "email": "<email from profile>",
      "phone": "<phone from profile>",
      "location": "<location from profile>",
      "linkedin": "<LinkedIn URL from profile, without https://>",
      "github": "<GitHub URL from profile, without https://>"
    }},
    "profile": ["line 1", "line 2", "..."],
    "experience": [
      {{
        "role": "...",
        "company": "...",
        "period": "...",
        "lines": ["..."],
        "stack": "..."
      }}
    ],
    "projects": [
      {{
        "name": "...",
        "period": "...",
        "lines": ["..."],
        "stack": "..."
      }}
    ],
    "education": {{
      "school": "<school from profile>",
      "period": "<Mon YYYY – Mon YYYY>",
      "degree": "...",
      "details": "..."
    }},
    "skills": {{
      "technical": ["skill1", "skill2"],
      "languages": "<Language — Level  ·  Language — Level, from profile>"
    }}
  }},
  "gap_questions": [],
  "profile_updates": {{}}
}}

Rules:
- header, education and skills.languages: copy the candidate's real details from the
  MASTER PROFILE (Personal Information, Education, Languages sections). Never invent them.
- gap_questions: array of strings. Each is a focused question about a skill gap.
  Only include if the gap is MAJOR and will affect the CV. Empty array if no gaps.
- profile_updates: object where keys are section names and values are strings
  to APPEND to that section in profile.md. Empty object if nothing to update.
- All line lengths in experience.lines and projects.lines must be <= 100 chars.
- All line lengths in profile and education.details must be <= 105 chars.
- output_filename must follow the pattern: applications/[company]_[role]_[YYYY-MM].pdf
  (lowercase, underscores, no spaces)
""".strip()


def _build_first_message(job_description: str) -> str:
    """
    The first user message — just the job description.
    Claude already has profile + instructions in the system prompt.
    """
    return f"""Here is the job description to tailor the CV for:

{job_description}

Generate the tailored CV data now. Remember: respond with ONLY valid JSON."""


def _build_followup_message(
    job_description: str,
    previous_cv_data: dict,
    gap_questions: list[str],
    user_answers: list[str],
) -> str:
    """
    Follow-up message after the user has answered gap questions.

    We include:
    - The original job description (Claude needs it to re-tailor)
    - The questions that were asked
    - The user's answers
    - The previous cv_data (so Claude can see what was already generated)

    Claude regenerates with this new info incorporated.
    """
    qa_pairs = "\n".join(
        f"Q: {q}\nA: {a}" for q, a in zip(gap_questions, user_answers)
    )

    return f"""The user has answered the gap questions. Regenerate the CV incorporating this new information.

=== JOB DESCRIPTION ===
{job_description}

=== GAP Q&A ===
{qa_pairs}

=== PREVIOUS CV DATA (for reference) ===
{json.dumps(previous_cv_data, indent=2)}

Update the CV data to reflect the user's answers. If they confirmed a skill, include it.
If they said they don't have it, don't include it (or frame it honestly).
Respond with ONLY valid JSON using the same schema."""


# ---------------------------------------------------------------------------
# Claude API calls
# ---------------------------------------------------------------------------

def _call_claude(
    client: anthropic.Anthropic,
    system_prompt: str,
    messages: list[dict],
    model: str = "claude-opus-4-5",
) -> dict:
    """
    Call the Claude API and parse the JSON response.

    We use a high max_tokens because the full cv_data JSON can be large.
    We also strip any accidental markdown fences before parsing — Claude
    sometimes wraps JSON in ```json``` even when told not to.

    Returns the parsed dict, or raises ValueError if parsing fails.
    """
    response = client.messages.create(
        model=model,
        max_tokens=4096,
        system=system_prompt,
        messages=messages,
    )

    raw_text = response.content[0].text.strip()

    # Strip markdown code fences if Claude forgot the instructions
    # (this is defensive — we told Claude not to, but it sometimes does anyway)
    if raw_text.startswith("```"):
        lines = raw_text.split("\n")
        # Remove first line (```json or ```) and last line (```)
        raw_text = "\n".join(lines[1:-1]).strip()

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError as e:
        # Give a helpful error so the user knows what went wrong
        raise ValueError(
            f"Claude returned invalid JSON.\n"
            f"Parse error: {e}\n"
            f"Raw response (first 500 chars):\n{raw_text[:500]}"
        )

    # Validate the expected keys are present
    for key in ("cv_data", "gap_questions", "profile_updates"):
        if key not in result:
            raise ValueError(
                f"Claude response is missing required key: '{key}'\n"
                f"Got keys: {list(result.keys())}"
            )

    return result


# ---------------------------------------------------------------------------
# Gap question loop
# ---------------------------------------------------------------------------

def _handle_gap_questions(
    client: anthropic.Anthropic,
    system_prompt: str,
    job_description: str,
    initial_result: dict,
) -> dict:
    """
    Interactive gap question loop.

    If Claude identified major gaps, we ask the user in the terminal
    and feed the answers back to Claude for a regeneration pass.

    The loop runs until:
    - Claude returns no more gap_questions, OR
    - The user types 'skip' to bail out

    Returns the final result dict (with cv_data, gap_questions, profile_updates).
    """
    current_result = initial_result

    while current_result["gap_questions"]:
        questions = current_result["gap_questions"]
        print(f"\n{'─' * 60}")
        print(f"Claude has {len(questions)} question(s) about your profile:")
        print(f"{'─' * 60}")

        user_answers = []
        for i, question in enumerate(questions, start=1):
            print(f"\n[{i}/{len(questions)}] {question}")
            print("(type 'skip' to skip all remaining questions)")
            answer = input("> ").strip()

            if answer.lower() == "skip":
                print("Skipping remaining gap questions.")
                # Return the current cv_data as-is without regenerating
                current_result["gap_questions"] = []
                return current_result

            user_answers.append(answer if answer else "No additional information.")

        # Build the conversation history for the follow-up call
        # We reconstruct the exchange: first user message + Claude's response + new user message
        messages = [
            {"role": "user", "content": _build_first_message(job_description)},
            {"role": "assistant", "content": json.dumps(current_result)},
            {
                "role": "user",
                "content": _build_followup_message(
                    job_description,
                    current_result["cv_data"],
                    questions,
                    user_answers,
                ),
            },
        ]

        print("\nRegenerating CV with your answers...")
        current_result = _call_claude(client, system_prompt, messages)

    return current_result


# ---------------------------------------------------------------------------
# File I/O helpers
# ---------------------------------------------------------------------------

def _write_cv_data_json(cv_data: dict, script_dir: Path) -> Path:
    """
    Write cv_data to disk as a .json file alongside the future .pdf.

    The output path comes from cv_data['meta']['output_filename'], which
    is the PDF path (e.g. applications/company_role_2026-05.pdf).
    We save the JSON to the same location with a .json extension.

    Returns the path to the saved JSON file.
    """
    pdf_path = cv_data["meta"]["output_filename"]
    # Replace .pdf extension with .json
    json_path = script_dir / Path(pdf_path).with_suffix(".json")

    # Make sure the applications/ directory exists
    json_path.parent.mkdir(parents=True, exist_ok=True)

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(cv_data, f, indent=2, ensure_ascii=False)

    return json_path


def _update_profile_md(profile_updates: dict, profile_path: Path) -> None:
    """
    Append new information to profile.md.

    profile_updates is a dict like:
      { "Skills": "Confirmed no GraphQL experience as of May 2026" }

    For each entry, we append a timestamped block to the end of profile.md.
    This keeps the original content intact while adding new learnings over time.
    """
    if not profile_updates:
        return

    timestamp = datetime.now().strftime("%Y-%m-%d")
    additions = []

    for section_name, content in profile_updates.items():
        block = f"\n\n### {section_name} — Updated {timestamp}\n\n{content}"
        additions.append(block)

    # Append to the end of profile.md
    with open(profile_path, "a", encoding="utf-8") as f:
        f.write("\n".join(additions))

    print(f"  profile.md updated with {len(profile_updates)} new section(s).")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_agent(job_description: str, script_dir: str | Path) -> str:
    """
    Main entry point for the CV generation agent.

    Reads profile.md and agent_instructions.md from script_dir, calls Claude
    to generate tailored cv_data, handles the gap question loop interactively,
    writes cv_data.json to disk, and updates profile.md with new info.

    Args:
        job_description: The full text of the job posting (already fetched).
        script_dir: The directory containing profile.md and agent_instructions.md.
                    Usually the directory where agent.py lives.

    Returns:
        The absolute path to the saved cv_data.json file (as a string).
    """
    script_dir = Path(script_dir)

    # Load .env from script_dir so the API key is available
    # This is safe to call multiple times — dotenv only loads if not already set
    load_dotenv(script_dir / ".env")

    # --- Read source files ---
    profile_path = script_dir / "profile.md"
    instructions_path = script_dir / "agent_instructions.md"

    if not profile_path.exists():
        raise FileNotFoundError(f"profile.md not found at: {profile_path}")
    if not instructions_path.exists():
        raise FileNotFoundError(f"agent_instructions.md not found at: {instructions_path}")

    print("Reading profile.md and agent_instructions.md...")
    profile = profile_path.read_text(encoding="utf-8")
    instructions = instructions_path.read_text(encoding="utf-8")

    # --- Build the system prompt with the full profile context ---
    system_prompt = _build_system_prompt(profile, instructions)

    # --- Initialize the Anthropic client ---
    # The API key is picked up automatically from the ANTHROPIC_API_KEY env var
    client = anthropic.Anthropic()

    # --- First Claude call ---
    print("Calling Claude to generate CV data...")
    first_messages = [
        {"role": "user", "content": _build_first_message(job_description)}
    ]
    result = _call_claude(client, system_prompt, first_messages)

    # --- Gap question loop (interactive) ---
    # If Claude found major gaps, we ask the user and regenerate
    if result["gap_questions"]:
        result = _handle_gap_questions(
            client, system_prompt, job_description, result
        )

    cv_data = result["cv_data"]
    profile_updates = result.get("profile_updates", {})

    # --- Write cv_data.json ---
    json_path = _write_cv_data_json(cv_data, script_dir)
    print(f"  cv_data.json saved to: {json_path}")

    # Also overwrite the root cv_data.json so build_pdf.py picks it up by default
    # This is the file build_pdf.py reads when you run it without arguments
    root_json_path = script_dir / "cv_data.json"
    with open(root_json_path, "w", encoding="utf-8") as f:
        json.dump(cv_data, f, indent=2, ensure_ascii=False)
    print(f"  cv_data.json also written to: {root_json_path}")

    # --- Update profile.md ---
    if profile_updates:
        _update_profile_md(profile_updates, profile_path)

    return str(json_path)


# ---------------------------------------------------------------------------
# Standalone test entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    """
    Standalone test mode — useful while Phase 3 (generate_cv.py) isn't ready yet.

    Usage:
      python agent.py --job-text "We're looking for a Frontend Engineer at Acme Corp..."
      python agent.py --job-file /path/to/job_description.txt
    """
    parser = argparse.ArgumentParser(
        description="CV Agent — generate tailored cv_data.json from a job description"
    )

    # You can pass the job description directly as a string ...
    parser.add_argument(
        "--job-text",
        type=str,
        help="Job description as a plain text string",
    )
    # ... or point to a file containing it
    parser.add_argument(
        "--job-file",
        type=str,
        help="Path to a text file containing the job description",
    )

    args = parser.parse_args()

    if not args.job_text and not args.job_file:
        parser.print_help()
        sys.exit(1)

    if args.job_file:
        job_desc = Path(args.job_file).read_text(encoding="utf-8")
    else:
        job_desc = args.job_text

    # script_dir is the directory where agent.py lives
    script_dir = Path(__file__).parent

    print(f"\nCV Agent — Phase 2")
    print(f"{'=' * 60}")

    try:
        output_path = run_agent(job_desc, script_dir)
        print(f"\n{'=' * 60}")
        print(f"Done! cv_data.json saved to:")
        print(f"  {output_path}")
        print(f"\nNext step: python build_pdf.py")
    except Exception as e:
        print(f"\nError: {e}", file=sys.stderr)
        sys.exit(1)
