"""
🔍 SerpAPI Scraper — Primary scraper using SerpAPI for Google Maps data.

Uses the google_maps and google_maps_reviews engines to find restaurants
and fetch their reviews. Integrates with KeyManager for multi-key rotation.
"""

import re
from typing import Optional

from serpapi import GoogleSearch

from scrapers.base import BaseScraper, Restaurant, Review
from utils.key_manager import key_manager
from utils.rate_limiter import serpapi_limiter
from utils.logger import logger


class SerpAPIScraper(BaseScraper):
    """Google Maps scraper using SerpAPI."""

    def get_name(self) -> str:
        return "SerpAPI (Google Maps)"

    def search_restaurants(
        self, city: str, query: str, max_results: int = 20
    ) -> list[Restaurant]:
        """
        Search Google Maps for restaurants using SerpAPI.
        
        Uses the 'google_maps' engine to find local results.
        """
        restaurants = []
        search_query = query.replace("{city}", city)

        logger.info(f"🔍 Searching: '{search_query}' (max {max_results})")

        # SerpAPI returns ~20 results per page, paginate if needed
        start = 0
        while len(restaurants) < max_results:
            api_key = key_manager.get_key("serpapi")
            if not api_key:
                logger.error("No SerpAPI keys available!")
                break

            serpapi_limiter.wait("search")

            try:
                params = {
                    "engine": "google_maps",
                    "q": search_query,
                    "type": "search",
                    "api_key": api_key,
                    "start": start,
                    "hl": "en",
                }

                search = GoogleSearch(params)
                results = search.get_dict()

                key_manager.mark_used("serpapi", api_key)

                # Check for errors
                if "error" in results:
                    error_msg = results["error"]
                    if "limit" in error_msg.lower() or "429" in str(error_msg):
                        key_manager.mark_exhausted("serpapi", api_key)
                        continue  # Try next key
                    else:
                        logger.error(f"SerpAPI error: {error_msg}")
                        break

                local_results = results.get("local_results", [])
                if not local_results:
                    logger.debug("No more results found.")
                    break

                for place in local_results:
                    if len(restaurants) >= max_results:
                        break

                    restaurant = Restaurant(
                        name=place.get("title", "Unknown"),
                        address=place.get("address", ""),
                        city=city,
                        rating=float(place.get("rating", 0)),
                        total_reviews=int(place.get("reviews", 0)),
                        phone=place.get("phone", ""),
                        website=place.get("website", ""),
                        place_id=place.get("place_id", ""),
                        data_id=place.get("data_id", ""),
                        maps_url=place.get("link", place.get("place_id_search", "")),
                        price_level=place.get("price", ""),
                        category=place.get("type", ""),
                        latitude=place.get("gps_coordinates", {}).get("latitude", 0),
                        longitude=place.get("gps_coordinates", {}).get("longitude", 0),
                        source="google_maps",
                    )

                    # Skip duplicates
                    if restaurant not in restaurants:
                        restaurants.append(restaurant)

                # Pagination
                start += len(local_results)

                # Check if there are more pages
                if not results.get("serpapi_pagination", {}).get("next"):
                    break

            except Exception as e:
                error_str = str(e).lower()
                if "429" in error_str or "rate" in error_str or "limit" in error_str:
                    key_manager.mark_exhausted("serpapi", api_key)
                    continue
                logger.error(f"Error searching restaurants: {e}")
                break

        logger.info(f"  ✓ Found {len(restaurants)} restaurants")
        return restaurants

    def get_reviews(
        self, restaurant: Restaurant, max_reviews: int = 30
    ) -> list[Review]:
        """
        Fetch reviews for a specific restaurant using SerpAPI's
        google_maps_reviews engine.
        """
        reviews = []
        data_id = restaurant.data_id

        if not data_id:
            logger.debug(
                f"  ⚠ No data_id for '{restaurant.name}', skipping reviews."
            )
            return reviews

        logger.debug(f"  📖 Fetching reviews for: {restaurant.name}")

        next_page_token = None
        while len(reviews) < max_reviews:
            api_key = key_manager.get_key("serpapi")
            if not api_key:
                logger.error("No SerpAPI keys available!")
                break

            serpapi_limiter.wait("reviews")

            try:
                params = {
                    "engine": "google_maps_reviews",
                    "data_id": data_id,
                    "api_key": api_key,
                    "hl": "en",
                    "sort_by": "newestFirst",
                }

                if next_page_token:
                    params["next_page_token"] = next_page_token

                search = GoogleSearch(params)
                results = search.get_dict()

                key_manager.mark_used("serpapi", api_key)

                # Check for errors
                if "error" in results:
                    error_msg = results["error"]
                    if "limit" in error_msg.lower() or "429" in str(error_msg):
                        key_manager.mark_exhausted("serpapi", api_key)
                        continue
                    else:
                        logger.debug(f"  Review fetch error: {error_msg}")
                        break

                review_results = results.get("reviews", [])
                if not review_results:
                    break

                for rev in review_results:
                    if len(reviews) >= max_reviews:
                        break

                    review = Review(
                        author=rev.get("user", {}).get("name", "Anonymous"),
                        rating=int(rev.get("rating", 0)),
                        text=rev.get("snippet", rev.get("extracted_snippet", {}).get("original", "")),
                        date=rev.get("date", ""),
                        language=rev.get("language", "en"),
                        likes=int(rev.get("likes", 0)),
                        response=rev.get("response", {}).get("snippet", "") if rev.get("response") else "",
                        source="google_maps",
                    )

                    # Only include reviews with actual text
                    if review.has_text:
                        reviews.append(review)

                # Handle pagination
                next_page_token = results.get("serpapi_pagination", {}).get(
                    "next_page_token"
                )
                if not next_page_token:
                    break

            except Exception as e:
                error_str = str(e).lower()
                if "429" in error_str or "rate" in error_str or "limit" in error_str:
                    key_manager.mark_exhausted("serpapi", api_key)
                    continue
                logger.error(f"  Error fetching reviews for {restaurant.name}: {e}")
                break

        logger.debug(f"  ✓ Got {len(reviews)} reviews for {restaurant.name}")
        return reviews
