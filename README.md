# CV Generator

A CLI tool that turns a job posting into a tailored, ATS-friendly A4 PDF CV.

Pipeline:

1. `fetcher.py` — job URL → clean job description text (requests + BeautifulSoup, falls back to headless Chromium via Playwright for JS-heavy job boards such as Greenhouse, Lever, Ashby, Workday, Personio).
2. `agent.py` — job description + your master profile (`profile.md`) + `agent_instructions.md` → tailored `cv_data.json` via the Claude API. If Claude finds major skill gaps it asks you in the terminal and regenerates; new facts are appended to `profile.md`.
3. `build_pdf.py` — `cv_data.json` → styled single-column PDF (reportlab).

`generate_cv.py` runs all three steps.

## Requirements

- Python 3.10+
- An Anthropic API key ([console.anthropic.com](https://console.anthropic.com/))
- Chromium for Playwright (only needed for JS-rendered job pages)

## Getting started

### 1. Clone the repository

```bash
git clone https://github.com/miguandr/cv-generator.git
cd cv-generator
```

### 2. Create a virtual environment and install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium      # optional, for JS-heavy job boards
```

### 3. Add your API key

```bash
cp .env.example .env
```

Open `.env` and replace `your-api-key-here` with your Anthropic API key. `.env` is git-ignored — never commit it.

### 4. Write your master profile

```bash
cp profile.example.md profile.md
```

Edit `profile.md` with your real data. It is the single source of truth the agent tailors from:

- **Personal Information** — name, email, phone, location, LinkedIn, GitHub. The CV header is copied from here.
- Target roles, experience, education, projects, skills, languages and honest gaps.

Keep the section headings from the example. Be detailed: the agent picks the most relevant facts for each job, and it never invents experience you didn't write down. Wrap anything that should not appear in CVs yet in `<!-- INACTIVE ... -->` comments.

### 5. Add your photo (optional)

Place a photo named exactly `photo.png` in the project root (next to the scripts):

- Square image (e.g. 600×600 px), face centered — it is cropped into a circle in the top-right corner of the CV header.
- PNG format.
- Without a photo the header simply uses the full width.

`photo.png` is git-ignored, so it stays on your machine.

### 6. (Optional) Customize the output

- `agent_instructions.md` — tailoring rules the agent follows (tone, ATS keywords, length limits).
- `cv_template.md` — format reference for the CV sections.

### 7. Test the PDF rendering

Render the fictional example to check your setup without spending API credits:

```bash
python build_pdf.py --data cv_data.example.json
```

## Usage

Generate a tailored CV from a job posting URL:

```bash
python generate_cv.py "https://jobs.example.com/frontend-engineer"
```

Or paste the job description directly (useful when a site blocks scraping):

```bash
python generate_cv.py --text "We are hiring a Backend Engineer..."
```

If the agent detects major gaps between the job and your profile, it asks you questions in the terminal. Your answers are appended to `profile.md` and the CV is regenerated.

Individual steps:

```bash
python fetcher.py "https://jobs.example.com/frontend-engineer"   # print fetched text
python agent.py --job-file job.txt                              # or --job-text "..."
python build_pdf.py                                             # renders cv_data.json
python build_pdf.py --data applications/some_file.json
```

## Output

- PDFs and their source JSON are written to `applications/` as `[company]_[role]_[YYYY-MM].pdf`.
- The latest generated data is also written to `cv_data.json` in the project root. Edit it by hand and run `python build_pdf.py` to re-render.

## Privacy

`.env`, `profile.md`, `photo.png`, `cv_data.json` and `applications/` are git-ignored. Only the `*.example.*` files contain (fictional) sample data.
