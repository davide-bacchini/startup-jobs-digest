# 🚀 Startup Jobs Digest

**A daily email digest that surfaces job openings and funding signals from early-stage startups (Series A–C), helping job seekers identify which companies are hiring and which ones are about to hire.**

---

## What It Does

Startup Jobs Digest is a local Python tool that runs on macOS and sends you a daily HTML email with two types of actionable intelligence:

### 1. Job Listings from Series A–C Startups
Direct links to open roles at venture-backed companies, filtered for tech positions in the US at the junior/graduate level. Each listing includes the company name, exact role title, salary (when available), funding stage, and a **direct Apply button** that takes you straight to the application page.

![Job Listings](docs/jobs-screenshot.png)

### 2. Funding News & Startup Intel
Recent funding rounds ($1M–$200M range) that signal hiring intent. When a startup raises a Series A, B, or C round, they're almost certainly about to grow their team. This section tells you **who to contact proactively** — even before roles are posted.

![Funding News](docs/funding-screenshot.png)

---

## Why This Exists

Job hunting at startups is fragmented. Positions are scattered across HN threads, niche job boards, and company career pages. Funding announcements — the strongest signal that a company will hire soon — are buried in TechCrunch articles.

This tool solves that by:
- **Aggregating** jobs from 6+ sources into one daily email
- **Filtering** for your criteria (tech roles, USA, junior/grad level, Series A–C only)
- **Surfacing funding signals** as a proxy for upcoming hiring
- **Deduplicating** across runs so you only see genuinely new opportunities
- **Providing direct Apply links** — not company homepages

---

## Sources

| Source | Type | What It Provides |
|--------|------|-----------------|
| **HN Jobs** | Scraping | "Who is Hiring?" monthly thread — filtered for Series A/B/C posts |
| **YC API** | REST API | YC-backed startups currently hiring (public API) |
| **Remotive** | REST API | Remote tech jobs at startups |
| **TheHub.io** | REST API | European/US jobs filtered by funding stage |
| **TechCrunch** | RSS | Funding news and product launches (filtered for startups) |
| **TechStartups.com** | Playwright | Recent funding rounds ($1M–$200M) |

---

## Prerequisites

- macOS (tested on macOS 13+)
- Python 3.11+
- [Ollama](https://ollama.ai) (optional — for AI-powered job summaries)
- Playwright Chromium (auto-installed)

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

# Filters are built-in: USA, tech roles, junior/grad level
# Funding stage: only Series A/B/C (hardcoded)

# Optional: reduce delay for faster runs
REQUEST_DELAY_SECONDS=0.5
MAX_PAGES_PER_SOURCE=3

# Dry run (saves HTML but doesn't send email)
DRY_RUN=false
```

---

## Usage

```bash
# Full run: collect → filter → render → send email
python -m startup_digest run-now

# Just collect jobs (no email)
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
│  USA only · Tech roles · Junior/Grad · Series A-C       │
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
│  Jinja2 HTML template → Outlook/SMTP email              │
└─────────────────────────────────────────────────────────┘
```

---

## Daily Scheduler (launchd)

To run automatically every morning:

```bash
python -m startup_digest schedule
```

Or configure a macOS launchd plist for background execution (see `README` scheduling section in the full docs).

---

## Running Tests

```bash
pytest tests/ -m "not smoke" --cov=startup_digest
```

Coverage target: ≥ 85%.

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
