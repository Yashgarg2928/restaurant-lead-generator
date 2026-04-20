"""
📊 Google Sheets Writer — Writes lead data to Google Sheets.

Features:
- Auto-creates spreadsheet if it doesn't exist
- Smart updates: updates existing rows, appends new ones
- Adds header formatting and conditional formatting
- Deduplicates by restaurant name + address
"""

import os
from datetime import datetime
from typing import Optional

import gspread
from google.oauth2.service_account import Credentials

from scrapers.base import Restaurant
from utils.logger import logger


# Column headers for the leads sheet
HEADERS = [
    "Restaurant Name",
    "City",
    "Rating",
    "Total Reviews",
    "Lead Score",
    "Priority",
    "Phone",
    "Website",
    "Address",
    "Category",
    "Matching Issues",
    "Key Quotes",
    "Summary",
    "Recommended Pitch",
    "Google Maps Link",
    "Last Updated",
    "Run Date",
]


class SheetsWriter:
    """Writes lead data to Google Sheets."""

    SCOPES = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]

    def __init__(
        self,
        credentials_path: str = None,
        spreadsheet_name: str = "Restaurant Leads",
        worksheet_name: str = "Leads",
    ):
        self.credentials_path = credentials_path or os.getenv(
            "GOOGLE_SHEETS_CREDENTIALS_PATH", "credentials/service_account.json"
        )
        self.spreadsheet_name = spreadsheet_name
        self.worksheet_name = worksheet_name
        self.client = None
        self.spreadsheet = None
        self.worksheet = None

    def connect(self) -> bool:
        """Authenticate and connect to Google Sheets."""
        try:
            if not os.path.exists(self.credentials_path):
                logger.error(
                    f"❌ Service account file not found: {self.credentials_path}\n"
                    f"   Follow these steps:\n"
                    f"   1. Go to Google Cloud Console → APIs & Services → Credentials\n"
                    f"   2. Create a Service Account\n"
                    f"   3. Download the JSON key file\n"
                    f"   4. Place it at: {self.credentials_path}\n"
                    f"   5. Share your Google Sheet with the service account email"
                )
                return False

            creds = Credentials.from_service_account_file(
                self.credentials_path, scopes=self.SCOPES
            )
            self.client = gspread.authorize(creds)
            logger.info("✓ Connected to Google Sheets")
            return True

        except Exception as e:
            logger.error(f"❌ Failed to connect to Google Sheets: {e}")
            return False

    def _get_or_create_spreadsheet(self):
        """Get existing spreadsheet or create a new one."""
        try:
            self.spreadsheet = self.client.open(self.spreadsheet_name)
            logger.info(f"  📄 Opened spreadsheet: '{self.spreadsheet_name}'")
        except gspread.SpreadsheetNotFound:
            logger.info(f"  📄 Creating new spreadsheet: '{self.spreadsheet_name}'")
            self.spreadsheet = self.client.create(self.spreadsheet_name)
            # Note: The spreadsheet will be accessible via the
            # service account's drive. User needs to share it with themselves.
            logger.info(
                f"  ℹ️ Spreadsheet created. Share it with your Google account "
                f"to access it in your browser."
            )

    def _get_or_create_worksheet(self):
        """Get existing worksheet or create a new one."""
        try:
            self.worksheet = self.spreadsheet.worksheet(self.worksheet_name)
            logger.info(f"  📋 Opened worksheet: '{self.worksheet_name}'")
        except gspread.WorksheetNotFound:
            self.worksheet = self.spreadsheet.add_worksheet(
                title=self.worksheet_name, rows=1000, cols=len(HEADERS)
            )
            logger.info(f"  📋 Created worksheet: '{self.worksheet_name}'")
            # Add headers
            self.worksheet.update("A1", [HEADERS])
            self._format_headers()

    def _format_headers(self):
        """Format header row with bold and colors."""
        try:
            self.worksheet.format("A1:Q1", {
                "backgroundColor": {"red": 0.15, "green": 0.15, "blue": 0.15},
                "textFormat": {
                    "bold": True,
                    "foregroundColor": {"red": 1, "green": 1, "blue": 1},
                    "fontSize": 11,
                },
                "horizontalAlignment": "CENTER",
            })
            # Freeze header row
            self.worksheet.freeze(rows=1)
            # Auto-resize columns
            self.spreadsheet.batch_update({
                "requests": [{
                    "autoResizeDimensions": {
                        "dimensions": {
                            "sheetId": self.worksheet.id,
                            "dimension": "COLUMNS",
                            "startIndex": 0,
                            "endIndex": len(HEADERS),
                        }
                    }
                }]
            })
        except Exception as e:
            logger.debug(f"  Header formatting skipped: {e}")

    def write_leads(self, leads: list[dict]) -> bool:
        """
        Write leads to the Google Sheet.
        
        Args:
            leads: List of dicts, each containing:
                - restaurant: Restaurant object
                - analysis: LLM analysis result
                - score: Lead scoring result
        
        Returns:
            True if successful
        """
        if not self.client:
            if not self.connect():
                return False

        try:
            self._get_or_create_spreadsheet()
            self._get_or_create_worksheet()

            # Get existing data to check for duplicates
            existing_data = self.worksheet.get_all_values()
            existing_keys = set()
            if len(existing_data) > 1:  # Skip header
                for row in existing_data[1:]:
                    if len(row) >= 2:
                        key = f"{row[0]}|{row[8]}"  # name|address
                        existing_keys.add(key)

            # Prepare rows
            new_rows = []
            updated_count = 0
            run_date = datetime.now().strftime("%Y-%m-%d %H:%M")

            for lead in leads:
                restaurant = lead["restaurant"]
                analysis = lead.get("analysis", {})
                score_data = lead.get("score", {})

                if not score_data.get("is_qualified", False):
                    continue

                # Format matching issues
                issues = analysis.get("matching_issues", [])
                issues_text = "; ".join(
                    f"{iss.get('category', 'Unknown')} ({iss.get('severity', 'low')}, "
                    f"x{iss.get('count', 1)}): {iss.get('details', '')}"
                    for iss in issues
                )

                # Format key quotes
                quotes = analysis.get("key_quotes", [])
                quotes_text = " | ".join(
                    f'"{q.get("quote", "")}" — {q.get("author", "")}'
                    for q in quotes[:3]
                )

                row = [
                    restaurant.name,
                    restaurant.city,
                    str(restaurant.rating),
                    str(restaurant.total_reviews),
                    str(score_data.get("lead_score", 0)),
                    score_data.get("priority", "⚪ Low"),
                    restaurant.phone,
                    restaurant.website,
                    restaurant.address,
                    restaurant.category,
                    issues_text[:500],  # Truncate for sheet
                    quotes_text[:500],
                    analysis.get("summary", "")[:500],
                    analysis.get("recommended_pitch", "")[:300],
                    restaurant.maps_url,
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                    run_date,
                ]

                key = f"{restaurant.name}|{restaurant.address}"

                if key in existing_keys:
                    # Update existing row
                    for row_idx, existing_row in enumerate(existing_data[1:], start=2):
                        if len(existing_row) >= 9:
                            existing_key = f"{existing_row[0]}|{existing_row[8]}"
                            if existing_key == key:
                                self.worksheet.update(
                                    f"A{row_idx}:Q{row_idx}", [row]
                                )
                                updated_count += 1
                                break
                else:
                    new_rows.append(row)

            # Batch append new rows
            if new_rows:
                self.worksheet.append_rows(new_rows, value_input_option="USER_ENTERED")

            # Sort by lead score (column E) descending
            try:
                self.worksheet.sort((5, "des"), range=f"A2:Q{self.worksheet.row_count}")
            except Exception:
                pass  # Sort may fail if sheet is empty

            total = len(new_rows) + updated_count
            logger.info(
                f"  ✅ Sheet updated: {len(new_rows)} new leads, "
                f"{updated_count} updated | Total qualified: {total}"
            )

            # Print the sheet URL
            url = self.spreadsheet.url
            logger.info(f"  🔗 Sheet URL: {url}")

            return True

        except Exception as e:
            logger.error(f"❌ Failed to write to Google Sheets: {e}")
            return False

    def write_to_csv(self, leads: list[dict], filename: str = "leads_output.csv"):
        """Fallback: write to local CSV if Google Sheets is not configured."""
        import csv

        try:
            qualified = [l for l in leads if l.get("score", {}).get("is_qualified", False)]

            with open(filename, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(HEADERS)

                run_date = datetime.now().strftime("%Y-%m-%d %H:%M")

                for lead in qualified:
                    r = lead["restaurant"]
                    a = lead.get("analysis", {})
                    s = lead.get("score", {})

                    issues = "; ".join(
                        f"{iss.get('category')}: {iss.get('details')}"
                        for iss in a.get("matching_issues", [])
                    )
                    quotes = " | ".join(
                        f'"{q.get("quote", "")}"'
                        for q in a.get("key_quotes", [])[:3]
                    )

                    writer.writerow([
                        r.name, r.city, r.rating, r.total_reviews,
                        s.get("lead_score", 0), s.get("priority", ""),
                        r.phone, r.website, r.address, r.category,
                        issues[:500], quotes[:500],
                        a.get("summary", "")[:500],
                        a.get("recommended_pitch", "")[:300],
                        r.maps_url, datetime.now().strftime("%Y-%m-%d %H:%M"),
                        run_date,
                    ])

            logger.info(f"  📁 CSV saved: {filename} ({len(qualified)} leads)")
            return True

        except Exception as e:
            logger.error(f"Failed to write CSV: {e}")
            return False
