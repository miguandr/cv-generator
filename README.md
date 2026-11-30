# CV Generator

A CLI tool that turns a job posting into a tailored, ATS-friendly A4 PDF CV.

Pipeline:

1. `fetcher.py` — job URL → clean job description text (requests + BeautifulSoup, falls back to headless Chromium via Playwright for JS-heavy job boards such as Greenhouse, Lever, Ashby, Workday, Personio).
2. `agent.py` — job description + your master profile (`profile.md`) + `agent_instructions.md` → tailored `cv_data.json` via the Claude API. If Claude finds major skill gaps it asks you in the terminal and regenerates; new facts are appended to `profile.md`.
3. `build_pdf.py` — `cv_data.json` → styled single-column PDF (reportlab).

`generate_cv.py` runs all three steps.

## Requirements

- Python 3.10+
- An Anthropic API key
- Chromium for Playwright (only needed for JS-rendered job pages)

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium   # optional, for JS-heavy job boards
```

## Configuration

```bash
cp .env.example .env
```

Then set `ANTHROPIC_API_KEY` in `.env`.

Create your personal input files from the examples (these real files are git-ignored):

```bash
cp profile.example.md profile.md        # your master profile — edit with your real data
cp cv_data.example.json cv_data.json    # optional, to test build_pdf.py directly
```

`profile.md` is the source of truth: personal information, target roles, experience, education, projects, skills, languages and honest gaps. Keep the section headings from the example; the agent copies your header details from **Personal Information**. Wrap anything that should not appear in CVs yet in `<!-- INACTIVE ... -->` comments.

Optional photo: place a square `photo.png` next to the scripts and it will be drawn as a circle in the CV header. Without it the header simply uses the full width.

You can adjust `agent_instructions.md` (tailoring rules) and `cv_template.md` (format reference) to your needs.

## Usage

Full pipeline:

```bash
python generate_cv.py "https://jobs.example.com/frontend-engineer"
python generate_cv.py --text "We are hiring a Backend Engineer..."
```

Individual steps:

```bash
python fetcher.py "https://jobs.example.com/frontend-engineer"   # print fetched text
python agent.py --job-file job.txt                              # or --job-text "..."
python build_pdf.py                                             # renders cv_data.json
python build_pdf.py --data applications/some_file.json
```

## Output

- PDFs and their source JSON are written to `applications/` using the name `[company]_[role]_[YYYY-MM].pdf` (from `meta.output_filename`).
- The latest generated data is also written to `cv_data.json` in the project root, so `python build_pdf.py` re-renders it after manual edits.
