"""
🏗️ Base Scraper — Abstract interface for all scrapers.

Any scraper (SerpAPI, Playwright, Yelp, Zomato) implements this interface.
This makes it trivial to add new data sources later.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Restaurant:
    """Represents a restaurant found on a platform."""
    name: str
    address: str
    city: str
    rating: float = 0.0
    total_reviews: int = 0
    phone: str = ""
    website: str = ""
    place_id: str = ""      # Platform-specific ID
    data_id: str = ""       # SerpAPI data_id for reviews
    maps_url: str = ""      # Google Maps link
    price_level: str = ""   # $, $$, $$$
    category: str = ""      # e.g., "Indian Restaurant"
    latitude: float = 0.0
    longitude: float = 0.0
    source: str = "google_maps"  # Which platform this came from

    def __hash__(self):
        return hash(self.place_id or self.name + self.address)

    def __eq__(self, other):
        if isinstance(other, Restaurant):
            if self.place_id and other.place_id:
                return self.place_id == other.place_id
            return self.name == other.name and self.address == other.address
        return False


@dataclass
class Review:
    """Represents a single review."""
    author: str = ""
    rating: int = 0
    text: str = ""
    date: str = ""             # "2 months ago", "2024-01-15", etc.
    language: str = "en"
    likes: int = 0
    response: str = ""         # Owner's response if any
    source: str = "google_maps"

    @property
    def is_negative(self) -> bool:
        return self.rating <= 3

    @property
    def has_text(self) -> bool:
        return bool(self.text and len(self.text.strip()) > 10)


@dataclass
class ScraperResult:
    """Result from a scraper operation."""
    restaurants: list[Restaurant] = field(default_factory=list)
    reviews: dict[str, list[Review]] = field(default_factory=dict)  # place_id -> reviews
    errors: list[str] = field(default_factory=list)
    api_calls_used: int = 0


class BaseScraper(ABC):
    """Abstract base class for all scrapers."""

    @abstractmethod
    def search_restaurants(
        self, city: str, query: str, max_results: int = 20
    ) -> list[Restaurant]:
        """
        Search for restaurants in a given city.

        Args:
            city: Target city name
            query: Search query (e.g., "restaurants in Delhi")  
            max_results: Maximum number of restaurants to return

        Returns:
            List of Restaurant objects
        """
        pass

    @abstractmethod
    def get_reviews(
        self, restaurant: Restaurant, max_reviews: int = 30
    ) -> list[Review]:
        """
        Get reviews for a specific restaurant.

        Args:
            restaurant: The restaurant to get reviews for
            max_reviews: Maximum number of reviews to fetch

        Returns:
            List of Review objects
        """
        pass

    @abstractmethod
    def get_name(self) -> str:
        """Return the name of this scraper."""
        pass
