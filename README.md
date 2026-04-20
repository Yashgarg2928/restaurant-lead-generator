# 🤖 AI Lead Generation Agent

An autonomous agent that finds restaurants likely to buy your SaaS product — by mining their Google reviews for the exact problems you solve.

Change the `problem_statement` in `config.yaml` and the entire agent adapts automatically.

---

## How It Works

```
Your Problem Statement
        ↓
Gemini generates keywords & search strategy
        ↓
SerpAPI searches Google Maps for restaurants
        ↓
SerpAPI fetches reviews for each restaurant
        ↓
Gemini reads reviews → scores each restaurant 0-100
        ↓
Lead scorer ranks them (Hot / Warm / Cool)
        ↓
Results → Google Sheets + CSV
```

See `project.md` for a complete step-by-step breakdown with inputs, outputs, and data flow.

---

## Setup

### 1. Clone and install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure API keys

```bash
cp .env.example .env
```

Edit `.env` and add your keys:

```env
SERPAPI_KEYS=your_serpapi_key_here
GEMINI_API_KEYS=your_gemini_key_here
```

Get keys here:
- SerpAPI: https://serpapi.com/ (free tier: 250 searches/month)
- Gemini: https://aistudio.google.com/ (free tier: 1500 requests/day)

You can add multiple keys comma-separated — the agent rotates between them automatically.

### 3. Configure your target

Edit `config.yaml`:

```yaml
problem_statement: |
  Describe what your product solves here.
  The more specific, the better the leads.

target_city: "New Delhi"   # Change to your target city
```

### 4. (Optional) Google Sheets output

If you want results in Google Sheets:

1. Go to Google Cloud Console → APIs & Services → Credentials
2. Create a Service Account and download the JSON key
3. Place it at `credentials/service_account.json`
4. Share your target Google Sheet with the service account email

If you skip this, results are saved to CSV automatically.

---

## Usage

```bash
# Run once with config defaults
python main.py

# Skip Google Sheets, output CSV only
python main.py --csv-only

# Target a different city
python main.py --city "Mumbai"

# Override the problem statement
python main.py --problem "My product fixes slow restaurant websites"

# Run daily at the time set in config.yaml
python main.py --schedule
```

---

## Output

Results are written to:
- **Google Sheets** — `Restaurant Leads` spreadsheet (if credentials configured)
- **CSV** — `leads_<city>_<date>.csv` in the project root (always saved)

Each lead includes: restaurant name, city, rating, review count, lead score, priority tier, phone, website, address, matching issues found, key quotes from reviews, AI summary, recommended sales pitch, and Google Maps link.

---

## Project Structure

```
├── main.py                  # Entry point
├── config.yaml              # Configuration
├── .env                     # API keys
├── agent/
│   ├── orchestrator.py      # Runs the full pipeline
│   ├── problem_analyzer.py  # LLM: problem → keywords & strategy
│   ├── review_analyzer.py   # LLM: reviews → relevance score
│   └── lead_scorer.py       # Final scoring & ranking
├── scrapers/
│   ├── base.py              # Restaurant & Review data models
│   └── serpapi_scraper.py   # Google Maps search & review fetching
├── output/
│   └── sheets_writer.py     # Google Sheets & CSV writer
└── utils/
    ├── key_manager.py       # Multi-key rotation & rate limit handling
    ├── rate_limiter.py      # API call throttling
    └── logger.py            # Console + file logging
```

For a full technical breakdown of every step, see [`project.md`](./project.md).

---

## Extending the Agent

**Target a different industry** — change `problem_statement` in `config.yaml`. The LLM will generate new keywords and scoring criteria automatically.

**Add more data sources** — implement `BaseScraper` from `scrapers/base.py` and plug it into the orchestrator.

**Add more API keys** — just comma-separate them in `.env`. The key manager handles rotation and failover automatically.
