"""
🤖 Orchestrator — The main agent loop that ties everything together.

Flow:
1. Load config → read problem statement, city, filters
2. Problem Analyzer → LLM generates keywords & criteria
3. Scraper → find restaurants on Google Maps
4. Scraper → fetch reviews for each restaurant
5. Review Analyzer → LLM analyzes each set of reviews
6. Lead Scorer → score and rank leads
7. Sheets Writer → output to Google Sheets
"""

import time
from datetime import datetime

import yaml
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn
from rich.panel import Panel
from rich.table import Table

from agent.problem_analyzer import ProblemAnalyzer
from agent.review_analyzer import ReviewAnalyzer
from agent.lead_scorer import LeadScorer
from scrapers.serpapi_scraper import SerpAPIScraper
from scrapers.base import Restaurant
from output.sheets_writer import SheetsWriter
from utils.key_manager import key_manager
from utils.logger import logger
from utils.llm_client import llm_client
from utils.run_tracker import run_tracker
from utils.parallel import parallel_search, parallel_reviews, parallel_analyze

console = Console()


class Orchestrator:
    """Main agent orchestrator — runs the full lead generation pipeline."""

    def __init__(self, config_path: str = "config.yaml"):
        self.config = self._load_config(config_path)
        llm_cfg = self.config.get("llm", {})

        # Configure the unified LLM client from config
        llm_client.configure(
            provider=llm_cfg.get("provider", "auto"),
            gemini_model=llm_cfg.get("model", "gemini-2.0-flash"),
            github_model=llm_cfg.get("github_model", "openai/gpt-4.1-mini"),
            temperature=llm_cfg.get("temperature", 0.3),
        )

        self.problem_analyzer = ProblemAnalyzer()
        self.review_analyzer = ReviewAnalyzer()
        self.lead_scorer = LeadScorer(
            min_relevance_score=self.config.get("filters", {}).get(
                "min_relevance_score", 30
            )
        )
        self.scraper = self._init_scraper()
        self.sheets_writer = SheetsWriter(
            spreadsheet_name=self.config.get("output", {}).get(
                "spreadsheet_name", "Restaurant Leads"
            ),
            worksheet_name=self.config.get("output", {}).get(
                "worksheet_name", "Leads"
            ),
        )

    def _init_scraper(self):
        """Instantiate the scraper engine configured in config.yaml."""
        scraper_cfg = self.config.get("scraper", {})
        engine = scraper_cfg.get("engine", "serpapi").lower()

        if engine == "playwright":
            from scrapers.playwright_scraper import PlaywrightScraper
            headless = scraper_cfg.get("headless", True)
            slow_mo = scraper_cfg.get("slow_mo", 0)
            logger.info(f"🎭 Using Playwright scraper (headless={headless})")
            return PlaywrightScraper(headless=headless, slow_mo=slow_mo)
        else:
            logger.info("🔍 Using SerpAPI scraper")
            return SerpAPIScraper()

    def _load_config(self, config_path: str) -> dict:
        """Load configuration from YAML file."""
        try:
            with open(config_path) as f:
                config = yaml.safe_load(f)
            logger.info(f"📄 Loaded config from {config_path}")
            return config
        except FileNotFoundError:
            logger.error(f"Config file not found: {config_path}")
            raise
        except yaml.YAMLError as e:
            logger.error(f"Invalid YAML in config: {e}")
            raise

    def run(self, city_override: str = None, problem_override: str = None) -> list[dict]:
        """
        Execute the full lead generation pipeline.

        Args:
            city_override: Override the city from config
            problem_override: Override the problem statement from config

        Returns:
            List of qualified leads
        """
        start_time = time.time()

        # === CONFIG ===
        city = city_override or self.config.get("target_city", "New Delhi")
        problem = problem_override or self.config.get("problem_statement", "")
        filters = self.config.get("filters", {})
        search_queries = self.config.get("search_queries", [f"restaurants in {city}"])
        scraper_cfg = self.config.get("scraper", {})
        parallel_cfg = self.config.get("parallel", {})
        workers = parallel_cfg.get("workers", 1)
        headless = scraper_cfg.get("headless", True)
        slow_mo = scraper_cfg.get("slow_mo", 0)
        use_playwright = scraper_cfg.get("engine", "serpapi") == "playwright"

        # Display banner
        self._print_banner(city, problem)

        # Start run tracker
        run_tracker.start(
            city=city,
            problem=problem,
            llm_provider=self.config.get("llm", {}).get("provider", "auto"),
        )

        # ============================================================
        # STEP 1: Analyze Problem Statement
        # ============================================================
        console.print("\n[bold cyan]━━━ STEP 1: Problem Analysis ━━━[/bold cyan]")
        analysis = self.problem_analyzer.analyze(problem, city)

        run_tracker.save_step1(analysis)

        keywords = analysis.get("search_keywords", {})
        primary_kw = keywords.get("primary", [])
        console.print(f"  Generated [green]{len(primary_kw)}[/green] primary keywords")
        if primary_kw:
            console.print(f"  Sample: {', '.join(primary_kw[:8])}...")

        llm_queries = analysis.get("search_queries", [])
        if llm_queries:
            search_queries = llm_queries
            console.print(f"  Using [green]{len(search_queries)}[/green] LLM-optimized search queries")

        # ============================================================
        # STEP 2: Search for Restaurants
        # ============================================================
        console.print("\n[bold cyan]━━━ STEP 2: Finding Restaurants ━━━[/bold cyan]")
        max_per_query = filters.get("max_restaurants_per_query", 20)

        if use_playwright and workers > 1:
            all_restaurants = parallel_search(
                queries=search_queries, city=city,
                max_per_query=max_per_query, workers=workers,
                headless=headless, slow_mo=slow_mo,
            )
        else:
            all_restaurants: list[Restaurant] = []
            for query in search_queries:
                if not key_manager.get_available_count("serpapi"):
                    logger.warning("All SerpAPI keys exhausted, stopping search.")
                    break
                restaurants = self.scraper.search_restaurants(
                    city=city, query=query, max_results=max_per_query
                )
                for r in restaurants:
                    if r not in all_restaurants:
                        all_restaurants.append(r)

        filtered = self._apply_filters(all_restaurants, filters)

        run_tracker.save_step2(all_restaurants, filtered)

        console.print(
            f"  Total unique restaurants: [green]{len(all_restaurants)}[/green] → "
            f"After filters: [green]{len(filtered)}[/green]"
        )

        if not filtered:
            console.print("[yellow]No restaurants passed the filters. Try adjusting config.[/yellow]")
            run_tracker.mark_failed("No restaurants passed filters")
            return []

        # ============================================================
        # STEP 3: Fetch Reviews
        # ============================================================
        console.print("\n[bold cyan]━━━ STEP 3: Fetching Reviews ━━━[/bold cyan]")
        max_reviews = filters.get("max_reviews_per_restaurant", 30)

        run_tracker.init_step3()

        if use_playwright and workers > 1:
            restaurants_with_reviews = parallel_reviews(
                restaurants=filtered, max_reviews=max_reviews,
                workers=workers, headless=headless, slow_mo=slow_mo,
            )
            for restaurant, reviews in restaurants_with_reviews:
                run_tracker.add_step3_restaurant(restaurant, reviews)
        else:
            restaurants_with_reviews = []
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TextColumn("{task.completed}/{task.total}"),
                console=console,
            ) as progress:
                task = progress.add_task("Fetching reviews...", total=len(filtered))
                for restaurant in filtered:
                    if not key_manager.get_available_count("serpapi"):
                        logger.warning("All SerpAPI keys exhausted, stopping review fetch.")
                        break
                    progress.update(task, description=f"Reviews: {restaurant.name[:30]}...")
                    reviews = self.scraper.get_reviews(restaurant, max_reviews=max_reviews)
                    if reviews:
                        restaurants_with_reviews.append((restaurant, reviews))
                        run_tracker.add_step3_restaurant(restaurant, reviews)
                    progress.advance(task)

        console.print(
            f"  ✓ Got reviews for [green]{len(restaurants_with_reviews)}[/green] "
            f"/ {len(filtered)} restaurants"
        )

        if not restaurants_with_reviews:
            console.print("[yellow]No reviews fetched. Check API keys.[/yellow]")
            run_tracker.mark_failed("No reviews fetched")
            return []

        # ============================================================
        # STEP 4: Analyze Reviews with LLM
        # ============================================================
        console.print("\n[bold cyan]━━━ STEP 4: AI Review Analysis ━━━[/bold cyan]")
        run_tracker.init_step4()

        llm_cfg = self.config.get("llm", {})
        if workers > 1 and llm_cfg.get("provider", "auto") in ("github", "auto"):
            analysis_results = parallel_analyze(
                restaurants_with_reviews=restaurants_with_reviews,
                analysis=analysis,
                workers=workers,
                github_model=llm_cfg.get("github_model", "openai/gpt-4.1-mini"),
                temperature=llm_cfg.get("temperature", 0.3),
            )
            # Save to tracker
            for restaurant, _ in restaurants_with_reviews:
                key = restaurant.place_id or restaurant.name
                result = analysis_results.get(key, {})
                run_tracker.add_step4_result(restaurant, result)
        else:
            analysis_results = self.review_analyzer.analyze_batch(
                restaurants_with_reviews, analysis
            )

        # ============================================================
        # STEP 5: Score and Rank Leads
        # ============================================================
        console.print("\n[bold cyan]━━━ STEP 5: Scoring Leads ━━━[/bold cyan]")
        leads = []

        for restaurant, reviews in restaurants_with_reviews:
            key = restaurant.place_id or restaurant.name
            llm_result = analysis_results.get(key, {})
            score_result = self.lead_scorer.score(restaurant, llm_result)

            leads.append({
                "restaurant": restaurant,
                "reviews": reviews,
                "analysis": llm_result,
                "score": score_result,
            })

        leads.sort(key=lambda x: x["score"]["lead_score"], reverse=True)
        qualified = [l for l in leads if l["score"]["is_qualified"]]

        run_tracker.save_step5(leads)

        console.print(
            f"  ✓ Qualified leads: [green]{len(qualified)}[/green] "
            f"/ {len(leads)} total"
        )

        # ============================================================
        # STEP 6: Output to Google Sheets
        # ============================================================
        console.print("\n[bold cyan]━━━ STEP 6: Writing Results ━━━[/bold cyan]")

        csv_filename = f"leads_{city.lower().replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.csv"
        sheets_success = False

        if self.sheets_writer is not None:
            try:
                sheets_success = self.sheets_writer.write_leads(leads)
            except Exception as e:
                logger.warning(f"Google Sheets failed: {e}")
            self.sheets_writer.write_to_csv(leads, csv_filename)
        else:
            # csv-only mode — write CSV directly
            from output.sheets_writer import SheetsWriter
            SheetsWriter().write_to_csv(leads, csv_filename)
            logger.info("  📁 CSV-only mode — skipped Google Sheets")

        run_tracker.save_step6(csv_filename, sheets_success)

        # ============================================================
        # SUMMARY
        # ============================================================
        elapsed = time.time() - start_time
        run_tracker.finish(elapsed)

        self._print_summary(leads, qualified, elapsed, sheets_success)

        return qualified

    def _apply_filters(
        self, restaurants: list[Restaurant], filters: dict
    ) -> list[Restaurant]:
        """Apply configured filters to restaurant list."""
        min_reviews = filters.get("min_review_count", 10)
        max_rating = filters.get("max_rating", 4.8)

        filtered = []
        for r in restaurants:
            if r.total_reviews < min_reviews:
                continue
            if r.rating > max_rating:
                continue
            filtered.append(r)

        return filtered

    def _print_banner(self, city: str, problem: str):
        """Print a nice banner at start."""
        problem_preview = problem.strip()[:150] + "..." if len(problem.strip()) > 150 else problem.strip()
        
        banner = Panel(
            f"[bold white]🎯 Target City:[/bold white] [green]{city}[/green]\n"
            f"[bold white]📋 Problem:[/bold white] [dim]{problem_preview}[/dim]\n"
            f"[bold white]🕐 Started:[/bold white] {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            title="[bold magenta]🤖 AI Lead Generation Agent[/bold magenta]",
            border_style="magenta",
            padding=(1, 2),
        )
        console.print(banner)

    def _print_summary(
        self, all_leads: list, qualified: list, elapsed: float, sheets_ok: bool
    ):
        """Print a final summary table."""
        hot = sum(1 for l in qualified if "Hot" in l["score"].get("priority", ""))
        warm = sum(1 for l in qualified if "Warm" in l["score"].get("priority", ""))
        cool = sum(1 for l in qualified if "Cool" in l["score"].get("priority", ""))

        table = Table(title="📊 Run Summary", show_header=False, border_style="cyan")
        table.add_column("Metric", style="bold")
        table.add_column("Value", style="green")

        table.add_row("Total Restaurants Analyzed", str(len(all_leads)))
        table.add_row("Qualified Leads", str(len(qualified)))
        table.add_row("🔥 Hot Leads", str(hot))
        table.add_row("🟡 Warm Leads", str(warm))
        table.add_row("🟢 Cool Leads", str(cool))
        table.add_row("Google Sheets", "✅ Updated" if sheets_ok else "❌ Failed (CSV saved)")
        table.add_row("Time Elapsed", f"{elapsed:.1f}s")

        console.print("\n")
        console.print(table)

        # Show top 5 leads
        if qualified:
            top_table = Table(title="🏆 Top 5 Leads", show_header=True, border_style="green")
            top_table.add_column("#", style="dim", width=3)
            top_table.add_column("Restaurant", style="bold white", max_width=30)
            top_table.add_column("Rating", justify="center", width=7)
            top_table.add_column("Score", justify="center", width=7)
            top_table.add_column("Priority", justify="center", width=10)
            top_table.add_column("Key Issue", max_width=40)

            for i, lead in enumerate(qualified[:5], 1):
                r = lead["restaurant"]
                s = lead["score"]
                issues = lead["analysis"].get("matching_issues", [])
                top_issue = issues[0]["category"] if issues else "—"

                top_table.add_row(
                    str(i),
                    r.name[:30],
                    f"⭐{r.rating}",
                    str(s["lead_score"]),
                    s["priority"],
                    top_issue,
                )

            console.print(top_table)
