"""
⚡ Parallel Workers — Splits Steps 2, 3, 4 across multiple CPU cores.

Each worker runs in its own process with its own:
  - Playwright browser instance (Steps 2 & 3)
  - GitHub token / LLM client (Step 4)

Architecture:
  Main process splits work into chunks → ProcessPoolExecutor dispatches
  → each worker process does its chunk → results merged back in main process

Top-level functions are required for pickling with ProcessPoolExecutor.
"""

import os
import math
from concurrent.futures import ProcessPoolExecutor, as_completed
from dotenv import load_dotenv

from utils.logger import logger


# ── Chunk helpers ─────────────────────────────────────────────────────────────

def _chunk(lst: list, n: int) -> list[list]:
    """Split list into n roughly equal chunks."""
    if n <= 1 or not lst:
        return [lst]
    size = math.ceil(len(lst) / n)
    return [lst[i:i + size] for i in range(0, len(lst), size)]


def _get_github_tokens() -> list[str]:
    """Load all GitHub tokens from env (GITHUB_TOKENS comma-separated, fallback GITHUB_TOKEN)."""
    tokens_str = os.getenv("GITHUB_TOKENS", "") or os.getenv("GITHUB_TOKEN", "")
    tokens = [t.strip() for t in tokens_str.split(",") if t.strip()]
    return tokens


# ── Step 2 worker — search restaurants ───────────────────────────────────────

def _worker_search(args: dict) -> list[dict]:
    """
    Worker: runs in a separate process.
    Searches Google Maps for a chunk of queries using its own Playwright instance.
    Returns list of restaurant dicts (dataclasses can't be pickled easily).
    """
    load_dotenv()
    queries = args["queries"]
    city = args["city"]
    max_per_query = args["max_per_query"]
    headless = args["headless"]
    slow_mo = args["slow_mo"]
    worker_id = args["worker_id"]

    from scrapers.playwright_scraper import PlaywrightScraper
    from scrapers.base import Restaurant

    results = []
    scraper = PlaywrightScraper(headless=headless, slow_mo=slow_mo)

    try:
        for query in queries:
            restaurants = scraper.search_restaurants(
                city=city, query=query, max_results=max_per_query
            )
            for r in restaurants:
                results.append(_restaurant_to_dict(r))
    finally:
        scraper._stop()

    return results


# ── Step 3 worker — fetch reviews ─────────────────────────────────────────────

def _worker_reviews(args: dict) -> list[dict]:
    """
    Worker: runs in a separate process.
    Fetches reviews for a chunk of restaurants using its own Playwright instance.
    Returns list of {restaurant: dict, reviews: list[dict]}.
    """
    load_dotenv()
    restaurants_data = args["restaurants"]
    max_reviews = args["max_reviews"]
    headless = args["headless"]
    slow_mo = args["slow_mo"]
    worker_id = args["worker_id"]

    from scrapers.playwright_scraper import PlaywrightScraper
    from scrapers.base import Restaurant

    results = []
    scraper = PlaywrightScraper(headless=headless, slow_mo=slow_mo)

    try:
        for r_dict in restaurants_data:
            restaurant = _dict_to_restaurant(r_dict)
            reviews = scraper.get_reviews(restaurant, max_reviews=max_reviews)
            if reviews:
                results.append({
                    "restaurant": _restaurant_to_dict(restaurant),
                    "reviews": [_review_to_dict(rv) for rv in reviews],
                })
    finally:
        scraper._stop()

    return results


# ── Step 4 worker — LLM analysis ─────────────────────────────────────────────

def _worker_analyze(args: dict) -> list[dict]:
    """
    Worker: runs in a separate process.
    Analyzes a chunk of restaurants using its own GitHub token.
    Returns list of {key: str, result: dict}.
    """
    load_dotenv()
    restaurants_reviews = args["restaurants_reviews"]  # list of {restaurant, reviews}
    analysis = args["analysis"]
    github_token = args["github_token"]
    github_model = args["github_model"]
    temperature = args["temperature"]
    worker_id = args["worker_id"]

    # Override the token for this worker process BEFORE creating any clients
    os.environ["GITHUB_TOKEN"] = github_token
    os.environ["GITHUB_TOKENS"] = github_token

    from utils.llm_client import LLMClient
    from scrapers.base import Restaurant, Review
    from agent.review_analyzer import ReviewAnalyzer

    # Each worker gets its own fresh LLM client with its own token
    worker_llm = LLMClient()
    worker_llm.configure(
        provider="github",
        github_model=github_model,
        temperature=temperature,
    )
    # Force fresh github client so it picks up the new token
    worker_llm._github_client = None

    # Patch the module-level singleton so ReviewAnalyzer picks it up
    import utils.llm_client as llm_module
    llm_module.llm_client = worker_llm

    analyzer = ReviewAnalyzer(temperature=temperature)
    results = []

    for item in restaurants_reviews:
        restaurant = _dict_to_restaurant(item["restaurant"])
        reviews = [_dict_to_review(rv) for rv in item["reviews"]]

        result = analyzer.analyze_restaurant(restaurant, reviews, analysis)
        key = restaurant.place_id or restaurant.name
        results.append({"key": key, "result": result, "restaurant": item["restaurant"]})

    return results


# ── Serialization helpers ─────────────────────────────────────────────────────
# dataclasses need to be converted to dicts to cross process boundaries

def _restaurant_to_dict(r) -> dict:
    return {
        "name": r.name, "address": r.address, "city": r.city,
        "rating": r.rating, "total_reviews": r.total_reviews,
        "phone": r.phone, "website": r.website, "place_id": r.place_id,
        "data_id": r.data_id, "maps_url": r.maps_url,
        "price_level": r.price_level, "category": r.category,
        "latitude": r.latitude, "longitude": r.longitude, "source": r.source,
    }

def _dict_to_restaurant(d: dict):
    from scrapers.base import Restaurant
    return Restaurant(**d)

def _review_to_dict(r) -> dict:
    return {
        "author": r.author, "rating": r.rating, "text": r.text,
        "date": r.date, "language": r.language, "likes": r.likes,
        "response": r.response, "source": r.source,
    }

def _dict_to_review(d: dict):
    from scrapers.base import Review
    return Review(**d)


# ── Public parallel runners ───────────────────────────────────────────────────

def parallel_search(
    queries: list[str],
    city: str,
    max_per_query: int,
    workers: int,
    headless: bool = True,
    slow_mo: int = 0,
) -> list:
    """Run Step 2 in parallel. Returns deduplicated list of Restaurant objects."""
    from scrapers.base import Restaurant

    chunks = _chunk(queries, workers)
    actual_workers = len(chunks)
    logger.info(f"⚡ Step 2 parallel: {len(queries)} queries → {actual_workers} workers")

    all_dicts = []
    with ProcessPoolExecutor(max_workers=actual_workers) as executor:
        futures = {
            executor.submit(_worker_search, {
                "queries": chunk,
                "city": city,
                "max_per_query": max_per_query,
                "headless": headless,
                "slow_mo": slow_mo,
                "worker_id": i,
            }): i
            for i, chunk in enumerate(chunks)
        }
        for future in as_completed(futures):
            try:
                all_dicts.extend(future.result())
            except Exception as e:
                logger.error(f"  Search worker failed: {e}")

    # Deduplicate
    seen = set()
    restaurants = []
    for d in all_dicts:
        key = d.get("place_id") or (d["name"] + d["address"])
        if key not in seen:
            seen.add(key)
            restaurants.append(_dict_to_restaurant(d))

    logger.info(f"  ⚡ Step 2 done: {len(restaurants)} unique restaurants")
    return restaurants


def parallel_reviews(
    restaurants: list,
    max_reviews: int,
    workers: int,
    headless: bool = True,
    slow_mo: int = 0,
) -> list[tuple]:
    """Run Step 3 in parallel. Returns list of (Restaurant, list[Review]) tuples."""
    r_dicts = [_restaurant_to_dict(r) for r in restaurants]
    chunks = _chunk(r_dicts, workers)
    actual_workers = len(chunks)
    logger.info(f"⚡ Step 3 parallel: {len(restaurants)} restaurants → {actual_workers} workers")

    results = []
    with ProcessPoolExecutor(max_workers=actual_workers) as executor:
        futures = {
            executor.submit(_worker_reviews, {
                "restaurants": chunk,
                "max_reviews": max_reviews,
                "headless": headless,
                "slow_mo": slow_mo,
                "worker_id": i,
            }): i
            for i, chunk in enumerate(chunks)
        }
        for future in as_completed(futures):
            try:
                for item in future.result():
                    restaurant = _dict_to_restaurant(item["restaurant"])
                    reviews = [_dict_to_review(rv) for rv in item["reviews"]]
                    results.append((restaurant, reviews))
            except Exception as e:
                logger.error(f"  Reviews worker failed: {e}")

    logger.info(f"  ⚡ Step 3 done: {len(results)} restaurants with reviews")
    return results


def parallel_analyze(
    restaurants_with_reviews: list[tuple],
    analysis: dict,
    workers: int,
    github_model: str,
    temperature: float,
) -> dict[str, dict]:
    """
    Run Step 4 in parallel. Each worker gets its own GitHub token.
    Returns place_id -> analysis result dict.
    """
    tokens = _get_github_tokens()
    if not tokens:
        logger.error("No GitHub tokens found for parallel analysis.")
        return {}

    # Prepare serializable list
    items = [
        {"restaurant": _restaurant_to_dict(r), "reviews": [_review_to_dict(rv) for rv in reviews]}
        for r, reviews in restaurants_with_reviews
    ]

    chunks = _chunk(items, workers)
    actual_workers = min(len(chunks), len(tokens))
    chunks = chunks[:actual_workers]

    logger.info(
        f"⚡ Step 4 parallel: {len(items)} restaurants → "
        f"{actual_workers} workers × {len(tokens)} tokens"
    )

    all_results = {}
    with ProcessPoolExecutor(max_workers=actual_workers) as executor:
        futures = {
            executor.submit(_worker_analyze, {
                "restaurants_reviews": chunk,
                "analysis": analysis,
                "github_token": tokens[i % len(tokens)],
                "github_model": github_model,
                "temperature": temperature,
                "worker_id": i,
            }): i
            for i, chunk in enumerate(chunks)
        }
        for future in as_completed(futures):
            try:
                for item in future.result():
                    all_results[item["key"]] = item["result"]
            except Exception as e:
                logger.error(f"  Analysis worker failed: {e}")

    logger.info(f"  ⚡ Step 4 done: {len(all_results)} restaurants analyzed")
    return all_results
