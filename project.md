# AI Lead Generation Agent — Complete Breakdown

## What This Project Does

This is an autonomous AI agent that finds restaurants which are likely to buy your SaaS product. It does this by:

1. Reading your problem statement (what your product solves)
2. Searching Google Maps for restaurants in a target city
3. Fetching real customer reviews for each restaurant
4. Using an LLM (Gemini) to read those reviews and detect if customers are complaining about the exact problems your product solves
5. Scoring and ranking those restaurants as sales leads
6. Writing the results to Google Sheets or a CSV file

You change the `problem_statement` in `config.yaml` and the entire agent adapts — no code changes needed.

---

## Project Structure

```
.
├── main.py                        # Entry point — CLI args, env validation, runs the agent
├── config.yaml                    # All configuration: city, problem, filters, LLM settings
├── .env                           # API keys (SerpAPI, Gemini, Google Sheets)
├── requirements.txt               # Python dependencies
│
├── agent/
│   ├── orchestrator.py            # Master controller — runs all 6 steps in sequence
│   ├── problem_analyzer.py        # Step 1 — LLM reads problem statement, generates keywords
│   ├── review_analyzer.py         # Step 4 — LLM reads reviews, scores each restaurant
│   └── lead_scorer.py             # Step 5 — combines LLM score + metadata into final score
│
├── scrapers/
│   ├── base.py                    # Data models: Restaurant, Review, BaseScraper (abstract)
│   └── serpapi_scraper.py         # Steps 2 & 3 — searches Google Maps, fetches reviews
│
├── output/
│   └── sheets_writer.py           # Step 6 — writes leads to Google Sheets or CSV
│
└── utils/
    ├── key_manager.py             # Multi-key rotation, cooldown, usage tracking
    ├── rate_limiter.py            # Token bucket limiter — prevents hitting API rate limits
    └── logger.py                  # Rich console + file logging
```

---

## The 6-Step Pipeline

### Step 1 — Problem Analysis (`agent/problem_analyzer.py`)

**What it does:**
Sends your `problem_statement` from `config.yaml` to Gemini and asks it to generate a structured lead generation strategy.

**Input:**
```
problem_statement: "My SaaS removes dirty menus and adds self-ordering..."
target_city: "New Delhi"
```

**LLM Prompt asks for:**
- Primary keywords (what angry customers write in reviews)
- Secondary keywords (indirect signals)
- Negative keywords (praise words to ignore)
- Scoring criteria with weights
- Optimized Google Maps search queries
- Problem categories

**Output (JSON from Gemini):**
```json
{
  "search_keywords": {
    "primary": ["dirty menu", "torn menu", "no waiter", "rude staff", "waited long", ...],
    "secondary": ["poor hygiene", "frustrated", "never coming back", ...],
    "negative": ["excellent service", "amazing food", "highly recommend", ...]
  },
  "scoring_criteria": [
    { "criterion": "Menu Quality Issues", "weight": 0.3, "example_phrases": ["sticky menu", "gross menu"] },
    { "criterion": "Service Wait Time", "weight": 0.25, "example_phrases": ["waited 30 mins", "no one came"] }
  ],
  "search_queries": [
    "restaurants in New Delhi with bad service",
    "family restaurants New Delhi",
    ...
  ],
  "problem_categories": [
    { "category": "Menu Issues", "keywords": ["dirty menu", "torn menu", "confusing menu"] },
    { "category": "Service Issues", "keywords": ["rude waiter", "long wait", "no service"] }
  ]
}
```

**Fallback:** If Gemini fails, it uses hardcoded keywords for the restaurant use case.

**Caching:** The analysis is cached in memory — Gemini is only called once per run.

---

### Step 2 — Restaurant Discovery (`scrapers/serpapi_scraper.py`)

**What it does:**
Uses the LLM-generated search queries (from Step 1) to search Google Maps via SerpAPI. Collects restaurant listings and deduplicates them.

**Input:**
- Search queries from Step 1 (e.g., `"restaurants in New Delhi"`, `"family restaurants New Delhi"`)
- `max_restaurants_per_query: 20` from config

**API Used:** SerpAPI `google_maps` engine

**Output — list of `Restaurant` objects:**
```python
Restaurant(
    name="Spice Garden",
    address="12 Connaught Place, New Delhi",
    city="New Delhi",
    rating=3.8,
    total_reviews=342,
    phone="+91-11-23456789",
    website="https://spicegarden.in",
    place_id="ChIJ...",       # Google's unique ID
    data_id="0x...:0x...",    # SerpAPI ID used to fetch reviews
    maps_url="https://maps.google.com/...",
    category="Indian Restaurant",
    price_level="$$",
    latitude=28.6315,
    longitude=77.2167
)
```

**Filters applied after this step:**
- `min_review_count: 10` — skip restaurants with too few reviews (not enough data)
- `max_rating: 4.8` — skip near-perfect restaurants (unlikely to have complaints)

---

### Step 3 — Review Fetching (`scrapers/serpapi_scraper.py`)

**What it does:**
For each restaurant that passed the filters, fetches up to N recent reviews using SerpAPI's reviews engine.

**Input:**
- Each `Restaurant` object (needs `data_id`)
- `max_reviews_per_restaurant: 30` from config
- Sorted by `newestFirst`

**API Used:** SerpAPI `google_maps_reviews` engine

**Output — list of `Review` objects per restaurant:**
```python
Review(
    author="Rahul Sharma",
    rating=2,
    text="The menu was absolutely filthy and torn. We waited 40 minutes and no waiter came...",
    date="2 months ago",
    language="en",
    likes=12,
    response=""   # owner reply, if any
)
```

Only reviews with actual text (>10 chars) are kept. Reviews without text are discarded.

---

### Step 4 — AI Review Analysis (`agent/review_analyzer.py`)

**What it does:**
For each restaurant, sends all its reviews to Gemini along with the keywords and problem categories from Step 1. Gemini reads the reviews and decides if this restaurant has the problems your product solves.

**Input per restaurant:**
- Restaurant metadata (name, rating, review count, address)
- All fetched reviews (formatted as text block)
- Problem categories from Step 1
- Primary and secondary keywords from Step 1

**LLM Prompt tells Gemini:**
- Here are the problem categories to look for
- Here are the keywords that signal those problems
- Read these reviews and score this restaurant 0-100

**Output (JSON from Gemini) per restaurant:**
```json
{
  "relevance_score": 78,
  "matching_issues": [
    {
      "category": "Service Issues",
      "severity": "high",
      "count": 8,
      "details": "Multiple reviews mention waiting 30+ minutes with no waiter attending"
    },
    {
      "category": "Menu Issues",
      "severity": "medium",
      "count": 3,
      "details": "Customers complained about torn and dirty physical menus"
    }
  ],
  "key_quotes": [
    {
      "quote": "We sat for 45 minutes and not a single waiter came to our table",
      "category": "Service Issues",
      "author": "Rahul Sharma"
    }
  ],
  "summary": "This restaurant has significant service issues with multiple customers reporting long waits and inattentive staff. Menu quality complaints are also present.",
  "recommended_pitch": "Pitch the self-ordering system to eliminate the wait time complaints that appear in 8+ recent reviews."
}
```

**Scoring guide Gemini follows:**
- 80–100 → Multiple reviews clearly match. Hot lead.
- 60–79 → Some reviews match. Warm lead.
- 40–59 → Few indirect mentions. Worth following up.
- 20–39 → Minimal relevance. Low priority.
- 0–19 → No relevant issues. Not a lead.

**Fallback:** If Gemini fails, falls back to simple keyword matching (counts keyword hits, adds 8 pts per primary match, 3 pts per secondary match).

---

### Step 5 — Lead Scoring (`agent/lead_scorer.py`)

**What it does:**
Takes the LLM relevance score from Step 4 and combines it with restaurant metadata signals to produce a final lead score.

**Input:**
- `relevance_score` from Step 4 (0–100)
- Restaurant metadata (rating, review count, has website, has phone, category)
- Matching issues and their severities

**Scoring formula:**

| Component | Weight | What it measures |
|---|---|---|
| LLM relevance score | 70% | How well reviews match your problem |
| Metadata signals | 20% | Review count, rating, has website/phone |
| Severity bonus | 10% | How severe the issues are |

**Metadata scoring logic:**
- 500+ reviews → +30 pts (lots of data, established place)
- Rating ≤ 3.0 → +30 pts (clearly struggling)
- Rating ≤ 3.5 → +25 pts
- Has website → +15 pts (can afford SaaS)
- Has phone → +15 pts (contactable)
- Is a restaurant/cafe/bistro → +10 pts

**Severity bonus logic:**
- High severity issue × count → +25 pts each (capped at 3)
- Medium severity issue × count → +15 pts each
- Low severity issue × count → +5 pts each

**Output per restaurant:**
```python
{
    "lead_score": 72,
    "priority": "🔥 Hot",
    "breakdown": {
        "llm_relevance": 78,
        "metadata_signals": 55,
        "severity_bonus": 75
    },
    "is_qualified": True   # True if lead_score >= min_relevance_score (default 30)
}
```

**Priority tiers:**
- `🔥 Hot` → score ≥ 70
- `🟡 Warm` → score ≥ 50
- `🟢 Cool` → score ≥ 30 (min_relevance_score)
- `⚪ Low` → below threshold, not a lead

---

### Step 6 — Output (`output/sheets_writer.py`)

**What it does:**
Writes all qualified leads to Google Sheets (primary) and always saves a CSV backup.

**Input:**
- All scored leads where `is_qualified = True`

**Output columns (Google Sheets / CSV):**

| Column | Example |
|---|---|
| Restaurant Name | Spice Garden |
| City | New Delhi |
| Rating | 3.8 |
| Total Reviews | 342 |
| Lead Score | 72 |
| Priority | 🔥 Hot |
| Phone | +91-11-23456789 |
| Website | https://spicegarden.in |
| Address | 12 Connaught Place, New Delhi |
| Category | Indian Restaurant |
| Matching Issues | Service Issues (high, x8): 30+ min waits; Menu Issues (medium, x3): torn menus |
| Key Quotes | "We sat 45 mins, no waiter came" — Rahul Sharma |
| Summary | Significant service issues with 8+ reviews mentioning inattentive staff... |
| Recommended Pitch | Pitch self-ordering system to eliminate wait time complaints in 8+ reviews |
| Google Maps Link | https://maps.google.com/... |
| Last Updated | 2026-04-20 08:32 |
| Run Date | 2026-04-20 08:30 |

**Smart deduplication:** If a restaurant already exists in the sheet (matched by name + address), it updates the row instead of adding a duplicate.

**CSV filename format:** `leads_new_delhi_20260420.csv`

---

## Data Flow Diagram

```
config.yaml (problem_statement, city, filters)
        │
        ▼
┌─────────────────────┐
│  Step 1             │  Gemini LLM
│  Problem Analyzer   │ ──────────►  keywords, scoring criteria,
└─────────────────────┘              search queries, problem categories
        │
        ▼
┌─────────────────────┐
│  Step 2             │  SerpAPI (Google Maps)
│  Restaurant Search  │ ──────────►  list of Restaurant objects
└─────────────────────┘              (name, rating, reviews, phone, website...)
        │
        │  [filter: min reviews, max rating]
        ▼
┌─────────────────────┐
│  Step 3             │  SerpAPI (Google Maps Reviews)
│  Review Fetching    │ ──────────►  list of Review objects per restaurant
└─────────────────────┘              (author, rating, text, date...)
        │
        ▼
┌─────────────────────┐
│  Step 4             │  Gemini LLM (one call per restaurant)
│  Review Analysis    │ ──────────►  relevance_score, matching_issues,
└─────────────────────┘              key_quotes, summary, recommended_pitch
        │
        ▼
┌─────────────────────┐
│  Step 5             │  Pure Python math
│  Lead Scoring       │ ──────────►  final lead_score (0-100), priority tier
└─────────────────────┘              (Hot / Warm / Cool / Low)
        │
        │  [filter: is_qualified = True]
        ▼
┌─────────────────────┐
│  Step 6             │  gspread + csv
│  Output             │ ──────────►  Google Sheets + CSV file
└─────────────────────┘
```

---

## Infrastructure

### Key Manager (`utils/key_manager.py`)

Handles multiple API keys for both SerpAPI and Gemini.

- **Round-robin rotation** — spreads load evenly across all keys
- **Automatic failover** — if a key gets rate-limited (429), it's marked exhausted with a cooldown timer and the next key is used
- **Daily reset** — counters reset each day
- **Persistent stats** — usage saved to `key_usage_stats.json` so counts survive restarts
- **Daily limits tracked:** SerpAPI = 250/month, Gemini = 1500 RPD

### Rate Limiter (`utils/rate_limiter.py`)

Token bucket limiter — enforces a minimum gap between API calls.

- SerpAPI: 5 requests/minute (conservative for free tier)
- Gemini: 15 requests/minute

### Logger (`utils/logger.py`)

- Rich console output (colored, formatted)
- File logging to `logs/agent_YYYYMMDD.log` (DEBUG level — more detail than console)

---

## Configuration Reference (`config.yaml`)

```yaml
problem_statement: |        # Free-form text — change this to retarget the agent
  ...

target_city: "New Delhi"    # Change to any city

filters:
  min_review_count: 10      # Skip restaurants with < 10 reviews
  max_rating: 4.8           # Skip restaurants rated > 4.8 (too good, no complaints)
  min_relevance_score: 30   # Minimum score to be a "qualified lead"
  review_recency_days: 120  # (defined but not yet enforced in filtering)
  max_restaurants_per_query: 20
  max_reviews_per_restaurant: 30

llm:
  model: "gemini-2.5-flash"
  temperature: 0.3          # Low = more consistent/deterministic output
  batch_size: 10            # (defined but reviews are analyzed per-restaurant)

schedule:
  enabled: false
  run_time: "08:00"         # Used with --schedule flag
```

---

## API Cost Estimate Per Run

| API | Calls Per Run | Free Tier |
|---|---|---|
| SerpAPI | ~5 search queries + ~100 review fetches = ~105 calls | 250/month |
| Gemini | 1 (problem analysis) + ~100 (one per restaurant) = ~101 calls | 1500 RPD |

A single full run costs roughly 105 SerpAPI calls and 101 Gemini calls.
With the free tier, you can run the agent ~2 times per month on SerpAPI before hitting limits.
Adding more SerpAPI keys (comma-separated in `.env`) multiplies your capacity.
