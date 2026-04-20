"""
🎭 Playwright Scraper — Free Google Maps scraper using a headless browser.

No API key needed. Directly scrapes Google Maps search results and reviews.

Tradeoffs vs SerpAPI:
  ✅ Completely free
  ✅ No rate limits from a paid service
  ⚠️  Slower (real browser rendering)
  ⚠️  Fragile — breaks if Google changes their UI
  ⚠️  Requires playwright browsers installed:
        playwright install chromium

Usage in config.yaml:
    scraper:
      engine: "playwright"
"""

import re
import time
import random
from urllib.parse import quote

from scrapers.base import BaseScraper, Restaurant, Review
from utils.logger import logger

# Playwright is optional — only imported when this scraper is used
try:
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False


# ── Selectors ────────────────────────────────────────────────────────────────
# These may need updating if Google changes their Maps UI

# Search results page
SEL_RESULT_ITEMS   = 'div[role="feed"] > div > div[jsaction]'
SEL_RESULT_NAME    = "div.fontHeadlineSmall"
SEL_RESULT_RATING  = 'span[role="img"]'
SEL_RESULT_REVIEWS = "span.UY7F9"          # "(1,234)" review count
SEL_RESULT_ADDRESS = "div.W4Efsd span.W4Efsd > span:last-child"
SEL_RESULT_CATEGORY= "div.W4Efsd > div.W4Efsd > span:first-child"

# Place detail panel
SEL_REVIEWS_TAB    = 'button[aria-label*="Reviews"]'
SEL_REVIEW_ITEMS   = 'div[data-review-id]'
SEL_REVIEW_AUTHOR  = "div.d4r55"
SEL_REVIEW_RATING  = 'span[role="img"]'
SEL_REVIEW_DATE    = "span.rsqaWe"
SEL_REVIEW_TEXT    = "span.wiI7pd"
SEL_REVIEW_MORE    = 'button[aria-label="See more"]'
SEL_REVIEW_LIKES   = "span.pkWtMe"
SEL_SORT_BUTTON    = 'button[aria-label*="Sort"]'
SEL_SORT_NEWEST    = 'li[data-index="1"]'   # "Newest" option in sort menu


class PlaywrightScraper(BaseScraper):
    """
    Scrapes Google Maps using Playwright (headless Chromium).
    Implements the same BaseScraper interface as SerpAPIScraper.
    """

    def __init__(self, headless: bool = True, slow_mo: int = 0):
        """
        Args:
            headless: Run browser in headless mode (no visible window)
            slow_mo: Add delay (ms) between actions — helps avoid detection
        """
        if not PLAYWRIGHT_AVAILABLE:
            raise ImportError(
                "Playwright is not installed.\n"
                "Run: pip install playwright && playwright install chromium"
            )
        self.headless = headless
        self.slow_mo = slow_mo
        self._playwright = None
        self._browser = None
        self._context = None

    def get_name(self) -> str:
        return "Playwright (Google Maps)"

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def _start(self):
        """Launch browser if not already running."""
        if self._browser is None:
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(
                headless=self.headless,
                slow_mo=self.slow_mo,
                args=[
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                ],
            )
            self._context = self._browser.new_context(
                viewport={"width": 1280, "height": 800},
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                ),
                locale="en-US",
            )
            logger.info("🎭 Playwright browser started")

    def _stop(self):
        """Close browser and clean up."""
        if self._browser:
            self._browser.close()
            self._playwright.stop()
            self._browser = None
            self._playwright = None
            logger.info("🎭 Playwright browser closed")

    def _new_page(self):
        self._start()
        page = self._context.new_page()
        # Block images/fonts/media to speed up loading
        page.route(
            "**/*",
            lambda route: route.abort()
            if route.request.resource_type in ("image", "media", "font", "stylesheet")
            else route.continue_(),
        )
        return page

    def _random_delay(self, min_ms: int = 800, max_ms: int = 2000):
        """Random human-like delay between actions."""
        time.sleep(random.uniform(min_ms / 1000, max_ms / 1000))

    # ── Search Restaurants ────────────────────────────────────────────────────

    def search_restaurants(
        self, city: str, query: str, max_results: int = 20
    ) -> list[Restaurant]:
        """
        Search Google Maps for restaurants matching the query.
        Opens the Maps search URL and extracts listing cards.
        """
        search_query = query.replace("{city}", city)
        encoded = quote(search_query)
        url = f"https://www.google.com/maps/search/{encoded}"

        logger.info(f"🎭 Playwright searching: '{search_query}'")

        restaurants = []
        page = self._new_page()

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            self._random_delay(1500, 3000)

            # Scroll the results feed to load more listings
            self._scroll_results(page, max_results)

            # Extract all result cards
            cards = page.query_selector_all(SEL_RESULT_ITEMS)
            logger.debug(f"  Found {len(cards)} result cards")

            for card in cards:
                if len(restaurants) >= max_results:
                    break

                restaurant = self._parse_result_card(card, city)
                if restaurant and restaurant not in restaurants:
                    restaurants.append(restaurant)

        except PlaywrightTimeout:
            logger.warning(f"  Timeout loading search results for: {search_query}")
        except Exception as e:
            logger.error(f"  Playwright search error: {e}")
        finally:
            page.close()

        logger.info(f"  ✓ Found {len(restaurants)} restaurants")
        return restaurants

    def _scroll_results(self, page, target_count: int):
        """Scroll the results feed until we have enough listings."""
        feed = page.query_selector('div[role="feed"]')
        if not feed:
            return

        prev_count = 0
        max_scrolls = max(target_count // 5, 5)

        for _ in range(max_scrolls):
            feed.evaluate("el => el.scrollBy(0, 800)")
            self._random_delay(600, 1200)

            current = len(page.query_selector_all(SEL_RESULT_ITEMS))
            if current >= target_count:
                break
            if current == prev_count:
                break  # No new results loaded
            prev_count = current

    def _parse_result_card(self, card, city: str) -> Restaurant | None:
        """Extract restaurant data from a search result card."""
        try:
            # Name
            name_el = card.query_selector(SEL_RESULT_NAME)
            if not name_el:
                return None
            name = name_el.inner_text().strip()
            if not name:
                return None

            # Rating — aria-label like "4.3 stars"
            rating = 0.0
            rating_el = card.query_selector(SEL_RESULT_RATING)
            if rating_el:
                label = rating_el.get_attribute("aria-label") or ""
                m = re.search(r"([\d.]+)\s*star", label)
                if m:
                    rating = float(m.group(1))

            # Review count — "(1,234)"
            total_reviews = 0
            rev_el = card.query_selector(SEL_RESULT_REVIEWS)
            if rev_el:
                text = rev_el.inner_text().strip()
                digits = re.sub(r"[^\d]", "", text)
                if digits:
                    total_reviews = int(digits)

            # Address
            address = ""
            addr_el = card.query_selector(SEL_RESULT_ADDRESS)
            if addr_el:
                address = addr_el.inner_text().strip()

            # Category
            category = ""
            cat_el = card.query_selector(SEL_RESULT_CATEGORY)
            if cat_el:
                category = cat_el.inner_text().strip()

            # Maps URL — click to get the place URL
            maps_url = ""
            link_el = card.query_selector("a")
            if link_el:
                maps_url = link_el.get_attribute("href") or ""

            # Extract place_id from URL if present
            place_id = ""
            m = re.search(r"place/([^/]+)/", maps_url)
            if m:
                place_id = m.group(1)

            return Restaurant(
                name=name,
                address=address,
                city=city,
                rating=rating,
                total_reviews=total_reviews,
                category=category,
                maps_url=maps_url,
                place_id=place_id,
                source="playwright",
            )

        except Exception as e:
            logger.debug(f"  Card parse error: {e}")
            return None

    # ── Get Reviews ───────────────────────────────────────────────────────────

    def get_reviews(
        self, restaurant: Restaurant, max_reviews: int = 30
    ) -> list[Review]:
        """
        Open the restaurant's Google Maps page, click Reviews tab,
        sort by newest, scroll to load reviews, extract text.
        """
        if not restaurant.maps_url:
            logger.debug(f"  ⚠ No maps_url for '{restaurant.name}', skipping")
            return []

        logger.debug(f"  🎭 Fetching reviews for: {restaurant.name}")

        reviews = []
        page = self._new_page()

        try:
            page.goto(restaurant.maps_url, wait_until="domcontentloaded", timeout=30000)
            self._random_delay(1500, 2500)

            # Click the Reviews tab
            try:
                reviews_tab = page.wait_for_selector(SEL_REVIEWS_TAB, timeout=8000)
                reviews_tab.click()
                self._random_delay(1000, 2000)
            except PlaywrightTimeout:
                logger.debug(f"  No reviews tab found for {restaurant.name}")
                return []

            # Sort by newest
            self._sort_by_newest(page)

            # Scroll to load reviews
            self._scroll_reviews(page, max_reviews)

            # Expand "See more" buttons
            self._expand_reviews(page)

            # Extract review cards
            cards = page.query_selector_all(SEL_REVIEW_ITEMS)
            for card in cards:
                if len(reviews) >= max_reviews:
                    break
                review = self._parse_review_card(card)
                if review and review.has_text:
                    reviews.append(review)

        except PlaywrightTimeout:
            logger.warning(f"  Timeout loading reviews for: {restaurant.name}")
        except Exception as e:
            logger.error(f"  Playwright review error for {restaurant.name}: {e}")
        finally:
            page.close()

        logger.debug(f"  ✓ Got {len(reviews)} reviews for {restaurant.name}")
        return reviews

    def _sort_by_newest(self, page):
        """Click the sort button and select 'Newest'."""
        try:
            sort_btn = page.wait_for_selector(SEL_SORT_BUTTON, timeout=5000)
            sort_btn.click()
            self._random_delay(500, 1000)

            newest = page.wait_for_selector(SEL_SORT_NEWEST, timeout=3000)
            newest.click()
            self._random_delay(1000, 2000)
        except Exception:
            pass  # Sort is best-effort

    def _scroll_reviews(self, page, target_count: int):
        """Scroll the reviews panel to load more."""
        # Reviews are inside a scrollable div
        scrollable = page.query_selector('div[tabindex="-1"]')
        if not scrollable:
            scrollable = page.query_selector("div.m6QErb")

        if not scrollable:
            return

        prev_count = 0
        max_scrolls = max(target_count // 3, 10)

        for _ in range(max_scrolls):
            scrollable.evaluate("el => el.scrollBy(0, 1000)")
            self._random_delay(700, 1400)

            current = len(page.query_selector_all(SEL_REVIEW_ITEMS))
            if current >= target_count:
                break
            if current == prev_count:
                break
            prev_count = current

    def _expand_reviews(self, page):
        """Click all 'See more' buttons to expand truncated reviews."""
        try:
            more_buttons = page.query_selector_all(SEL_REVIEW_MORE)
            for btn in more_buttons:
                try:
                    btn.click()
                    self._random_delay(100, 300)
                except Exception:
                    pass
        except Exception:
            pass

    def _parse_review_card(self, card) -> Review | None:
        """Extract data from a single review card."""
        try:
            # Author
            author = ""
            author_el = card.query_selector(SEL_REVIEW_AUTHOR)
            if author_el:
                author = author_el.inner_text().strip()

            # Rating — aria-label like "4 stars"
            rating = 0
            rating_el = card.query_selector(SEL_REVIEW_RATING)
            if rating_el:
                label = rating_el.get_attribute("aria-label") or ""
                m = re.search(r"(\d+)\s*star", label)
                if m:
                    rating = int(m.group(1))

            # Date
            date = ""
            date_el = card.query_selector(SEL_REVIEW_DATE)
            if date_el:
                date = date_el.inner_text().strip()

            # Review text
            text = ""
            text_el = card.query_selector(SEL_REVIEW_TEXT)
            if text_el:
                text = text_el.inner_text().strip()

            # Likes
            likes = 0
            likes_el = card.query_selector(SEL_REVIEW_LIKES)
            if likes_el:
                likes_text = likes_el.inner_text().strip()
                if likes_text.isdigit():
                    likes = int(likes_text)

            return Review(
                author=author,
                rating=rating,
                text=text,
                date=date,
                likes=likes,
                source="playwright",
            )

        except Exception as e:
            logger.debug(f"  Review card parse error: {e}")
            return None

    def __enter__(self):
        self._start()
        return self

    def __exit__(self, *args):
        self._stop()

    def __del__(self):
        self._stop()
