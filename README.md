# 🚀 Startup Jobs Digest

**A daily email digest that surfaces job openings and funding signals from early-stage startups (Series A–C), helping job seekers identify which companies are hiring and which ones are about to hire.**

---

## What It Does

I built this because job hunting at startups is a mess, given that the positions are scattered across HN threads, niche job boards, and company career pages. By the time you find the position you are interested in, you've already missed the window. Worse, the strongest signal that a company is about to hire (a fresh funding round) is buried in TechCrunch articles that most people never read.

Startup Jobs Digest is a local Python tool that runs on macOS and sends a daily HTML email with two types of actionable intelligence:

### 1. Job Listings from Series A–C Startups

Direct links to open tech roles at venture-backed companies, filtered for US-based junior/graduate positions. Each listing shows the company name, exact role title, salary (when available), funding stage, and a **direct Apply button** that links straight to the application.

<p align="center">
  <img src="docs/jobs-screenshot.png" alt="Job Listings" width="600">
</p>

### 2. Funding News & Startup Intel

Recent funding rounds in the $1M–$200M range that signal hiring intent. When a startup raises a Series A, B, or C, they're almost certainly about to grow their team. This section surfaces **who to contact proactively** even before roles are publicly posted.

<p align="center">
  <img src="docs/funding-screenshot.png" alt="Funding News" width="600">
</p>

The tool aggregates from 6+ sources, filters for your criteria, deduplicates across runs, and delivers only genuinely new opportunities with direct Apply links every morning.

---

## Sources

| Source | Type | What It Provides |
|--------|------|-----------------|
| **HN Jobs** | Scraping | "Who is Hiring?" monthly thread — filtered for Series A/B/C posts |
| **YC API** | REST API | YC-backed startups currently hiring |
| **Remotive** | REST API | Remote tech jobs at startups |
| **TheHub.io** | REST API | Jobs filtered by funding stage (Series A/B/C) |
| **TechCrunch** | RSS | Startup funding news and product launches |
| **TechStartups.com** | Playwright | Recent funding rounds ($1M–$200M) |

---

## Prerequisites

- macOS (tested on macOS 13+)
- Python 3.11+
- [Ollama](https://ollama.ai) (optional — for AI-powered job summaries)

---

## Installation

```bash
git clone https://github.com/davide-bacchini/startup-jobs-digest.git
cd startup-jobs-digest

python3 -m venv .venv
source .venv/bin/activate

pip install -e ".[dev]"
playwright install chromium
```

---

## Configuration

```bash
cp .env.example .env
```

Edit `.env` with your settings:

```env
# Email (required)
EMAIL_TO=you@example.com
EMAIL_MODE=outlook_mac   # or "smtp"

# Optional: reduce delay for faster runs
REQUEST_DELAY_SECONDS=0.5
MAX_PAGES_PER_SOURCE=3

# Dry run (saves HTML locally, doesn't send email)
DRY_RUN=false
```

Filters are built into the pipeline: US-only, tech roles, junior/graduate level, Series A–C startups.

---

## Usage

```bash
# Full run: collect → filter → render → send email
python -m startup_digest run-now

# Just collect and store jobs (no email)
python -m startup_digest scrape-only

# Send last rendered digest again
python -m startup_digest send-test-email

# Start daily scheduler (runs at 9:00 AM ET)
python -m startup_digest schedule
```

---

## How It Works

```
┌─────────────────────────────────────────────────────────┐
│                    COLLECT (6 sources)                   │
│  HN Jobs · YC API · Remotive · TheHub · TC · TechStart  │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────────┐
│                      FILTER                              │
│  USA only · Tech roles · Junior/Grad · Series A–C       │
│  Specific role title · Valid apply URL                   │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────────┐
│                    DEDUPLICATE                           │
│  3-pass: exact key · URL match · fuzzy match (90%)      │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────────┐
│                 RENDER & DELIVER                         │
│  Jinja2 HTML email → Outlook or SMTP                    │
└─────────────────────────────────────────────────────────┘
```

---

## Running Tests

```bash
pytest tests/ -m "not smoke"
```

---

## Project Structure

```
startup_digest/
├── __main__.py          # CLI entry point
├── config.py            # .env + config.yaml loader
├── pipeline.py          # Orchestration + global filters
├── render_email.py      # Jinja2 HTML renderer
├── emailer.py           # SMTP / Outlook delivery
├── db.py                # SQLite persistence
├── ollama_client.py     # Local LLM summarization (optional)
└── sources/
    ├── hnjobs.py        # HN "Who is Hiring?" scraper
    ├── yc.py            # YC API + job page scraper
    ├── remotive.py      # Remotive.com API
    ├── thehub.py        # TheHub.io API
    ├── techcrunch.py    # TechCrunch RSS
    └── techstartups_funding.py  # TechStartups.com (Playwright)
```

---

## License

MIT
