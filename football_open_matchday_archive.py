"""Daily results adapter for the open-matchday CSV publication.

The upstream dataset permits informational, non-commercial use with attribution.
This adapter imports only nine already-configured archive competitions. It does
not ingest odds, fixtures, or other competitions, and never changes predictions.

The source_key deliberately matches the legacy Openfootball key format so that
a matching (competition, season, date, home, away) result refreshes the existing
row instead of creating a second row in football_match_archive.
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
from datetime import date, datetime, timezone
from typing import Any

import requests

from football_archive import (
    SOURCE_NAME as FOOTBALL_DATA_SOURCE,
    normalize_team_key,
    season_code,
    UPSERT_BATCH_SIZE,
)
from football_open_data_archive import _store_rows

logger = logging.getLogger(__name__)

SOURCE = "open-matchday"
SOURCE_REPOSITORY_URL = "https://github.com/oladeeayo/open-matchday"
BASE_URL = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"
TIMEOUT_SECONDS = 30
MAX_SCORE = 30

# These are the nine competitions already present in the owned archive.
# The source publishes the current season as YY(YY+1), including the calendar-
# year Brasileirão file (e.g. results_2627.csv contains 2026 results).
OPEN_MATCHDAY_COMPETITIONS = {
    "DED": {
        "name": "Eredivisie",
        "folder": "NED_1_eredivisie",
    },
    "PPL": {
        "name": "Primeira Liga",
        "folder": "POR_1_primeira-liga",
    },
    "BSA": {
        "name": "Brasileirão Série A",
        "folder": "BRA_1_serie-a",
    },
    "CL": {
        "name": "UEFA Champions League",
        "folder": "UEFA_1_champions-league",
    },
    "PL": {
        "name": "Premier League",
        "folder": "ENG_1_premier-league",
    },
    "PD": {
        "name": "LaLiga",
        "folder": "ESP_1_la-liga",
    },
    "SA": {
        "name": "Serie A",
        "folder": "ITA_1_serie-a",
    },
    "BL1": {
        "name": "Bundesliga",
        "folder": "GER_1_bundesliga",
    },
    "FL1": {
        "name": "Ligue 1",
        "folder": "FRA_1_ligue-1",
    },
}


def _season_suffix(start_year: int) -> str:
    """Return the upstream season filename, e.g. 2026 -> 2627."""
    return f"{int(start_year) % 100:02d}{(int(start_year) + 1) % 100:02d}"


def _source_url(competition: str, start_year: int) -> str:
    config = OPEN_MATCHDAY_COMPETITIONS[competition]
    return (
        f"{BASE_URL}/{config['folder']}/"
        f"results_{_season_suffix(start_year)}.csv"
    )


def _parse_score(value: Any) -> int | None:
    raw = str(value if value is not None else "").strip()
    if not raw:
        return None
    try:
        score = int(raw)
    except (TypeError, ValueError):
        return None
    if score < 0 or score > MAX_SCORE:
        return None
    return score


def parse_open_matchday_results(
    content: str | bytes,
    competition: str,
    season_year: int,
    source_url: str | None = None,
) -> list[dict[str, Any]]:
    """Parse only rows with valid dates, teams and completed full-time scores."""
    code = str(competition or "").strip().upper()
    config = OPEN_MATCHDAY_COMPETITIONS.get(code)
    if not config:
        raise ValueError(f"Unsupported open-matchday competition: {code}")
    if isinstance(content, bytes):
        content = content.decode("utf-8-sig", errors="replace")

    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    rows = []
    for raw in reader:
        try:
            match_date = date.fromisoformat(str(raw.get("date") or "").strip()).isoformat()
        except ValueError:
            continue

        home_name = str(raw.get("home") or "").strip()
        away_name = str(raw.get("away") or "").strip()
        home_score = _parse_score(raw.get("ft_home"))
        away_score = _parse_score(raw.get("ft_away"))
        home_key = normalize_team_key(home_name)
        away_key = normalize_team_key(away_name)
        if (
            not home_name or not away_name or not home_key or not away_key
            or home_key == away_key or home_score is None or away_score is None
        ):
            continue

        # Preserve the existing archive's exact natural identity. The four
        # Openfootball competitions use its legacy Openfootball key; the five
        # major European leagues use the Football-Data key so this refresh
        # updates the existing row instead of inserting a duplicate.
        if code in {"PL", "PD", "SA", "BL1", "FL1"}:
            archive_season = season_code(int(season_year))
            identity = "|".join((
                FOOTBALL_DATA_SOURCE, code, archive_season,
                match_date, home_key, away_key,
            ))
        else:
            archive_season = str(int(season_year))
            identity = "|".join((
                "openfootball", code, archive_season,
                match_date, home_key, away_key,
            ))
        source_key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        rows.append({
            "source_key": source_key,
            "source": SOURCE,
            "source_url": source_url or SOURCE_REPOSITORY_URL,
            "competition_code": code,
            "competition_name": config["name"],
            "season": archive_season,
            "match_date": match_date,
            "home_team": home_name,
            "home_team_key": home_key,
            "away_team": away_name,
            "away_team_key": away_key,
            "home_score": home_score,
            "away_score": away_score,
            "result": "H" if home_score > away_score else "A" if home_score < away_score else "D",
        })
    return rows


def _download_season(competition: str, year: int) -> tuple[list[dict[str, Any]], str]:
    url = _source_url(competition, year)
    response = requests.get(url, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return parse_open_matchday_results(
        response.content, competition, year, source_url=url
    ), url


def sync_open_matchday_archive(
    start_year: int = 2025,
    end_year: int | None = None,
    competitions: list[str] | None = None,
) -> dict[str, Any]:
    """Refresh the four configured competitions from daily published result CSVs."""
    current_year = datetime.now(timezone.utc).year
    end_year = current_year if end_year is None else int(end_year)
    start_year = int(start_year)
    if start_year < 1990 or end_year < start_year or end_year > current_year:
        raise ValueError("Rango de temporadas no válido.")

    selected = [str(code).upper() for code in (competitions or OPEN_MATCHDAY_COMPETITIONS)]
    unknown = sorted(set(selected) - set(OPEN_MATCHDAY_COMPETITIONS))
    if unknown:
        raise ValueError(f"Competiciones open-matchday no admitidas: {', '.join(unknown)}")

    totals = {
        "downloaded": 0,
        "inserted_or_updated": 0,
        "available_files": 0,
        "unavailable_files": 0,
        "failed_files": 0,
    }
    errors = []
    season_results = []

    # Import lazily so parser/unit tests do not need Supabase credentials.
    from football_archive import get_supabase_client
    client = get_supabase_client()

    # open-matchday currently publishes the active 2026/27 season only.
    # Keep this adapter on the live season even when the other importers are
    # manually backfilled across older years.
    refresh_year = current_year
    for code in selected:
        for year in (refresh_year,):
            item = {
                "competition": code,
                "season": str(year),
                "status": "available",
                "matches": 0,
                "latest_match_date": None,
            }
            try:
                rows, _url = _download_season(code, year)
                item["matches"] = len(rows)
                item["latest_match_date"] = max(
                    (row["match_date"] for row in rows), default=None
                )
                totals["available_files"] += 1
                totals["downloaded"] += len(rows)
                for offset in range(0, len(rows), UPSERT_BATCH_SIZE):
                    batch = rows[offset:offset + UPSERT_BATCH_SIZE]
                    totals["inserted_or_updated"] += _store_rows(client, batch)
            except requests.HTTPError as exc:
                status_code = getattr(exc.response, "status_code", None)
                if status_code == 404:
                    item["status"] = "unavailable"
                    totals["unavailable_files"] += 1
                else:
                    item["status"] = "failed"
                    totals["failed_files"] += 1
                    errors.append(f"{code}/{year}: HTTP {status_code or 'error'}")
                    logger.warning("open-matchday source failed for %s/%s: %s", code, year, exc)
            except requests.RequestException:
                item["status"] = "failed"
                totals["failed_files"] += 1
                errors.append(f"{code}/{year}: network error")
                logger.exception("open-matchday download failed for %s/%s", code, year)
            except Exception:
                item["status"] = "failed"
                totals["failed_files"] += 1
                errors.append(f"{code}/{year}: storage/import error")
                logger.exception("open-matchday import failed for %s/%s", code, year)
            season_results.append(item)

    coverage = []
    for code in selected:
        items = [item for item in season_results if item["competition"] == code]
        coverage.append({
            "competition": code,
            "seasons_checked": len(items),
            "available_files": sum(item["status"] == "available" for item in items),
            "unavailable_files": sum(item["status"] == "unavailable" for item in items),
            "failed_files": sum(item["status"] == "failed" for item in items),
            "matches_downloaded": sum(item["matches"] for item in items),
            "latest_match_date": max(
                (item["latest_match_date"] for item in items if item["latest_match_date"]),
                default=None,
            ),
        })

    return {
        "success": totals["failed_files"] == 0,
        "source": SOURCE,
        "source_url": SOURCE_REPOSITORY_URL,
        "attribution": "open-matchday (personal, non-commercial use; attribution required)",
        "start_year": refresh_year,
        "end_year": refresh_year,
        "competitions": selected,
        **totals,
        "coverage_by_competition": coverage,
        "season_results": season_results,
        "errors": errors[:50],
    }
