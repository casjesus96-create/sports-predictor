from datetime import datetime, timezone

import pytest

from football_open_matchday_archive import (
    SOURCE,
    _season_suffix,
    _source_url,
    parse_open_matchday_results,
)


HEADER = (
    "gw,date,time,home,away,ft_home,ft_away,ft_result,source\n"
)


def test_open_matchday_season_suffix_uses_football_season_code():
    assert _season_suffix(2026) == "2627"
    assert _season_suffix(2025) == "2526"


@pytest.mark.parametrize(
    ("competition", "folder"),
    [
        ("DED", "NED_1_eredivisie"),
        ("PPL", "POR_1_primeira-liga"),
        ("BSA", "BRA_1_serie-a"),
        ("CL", "UEFA_1_champions-league"),
        ("PL", "ENG_1_premier-league"),
        ("PD", "ESP_1_la-liga"),
        ("SA", "ITA_1_serie-a"),
        ("BL1", "GER_1_bundesliga"),
        ("FL1", "FRA_1_ligue-1"),
    ],
)
def test_source_url_targets_only_the_nine_existing_archive_competitions(competition, folder):
    url = _source_url(competition, 2026)
    assert folder in url
    assert url.endswith("/results_2627.csv")


def test_parser_imports_only_completed_matches_and_ignores_fixtures():
    content = HEADER + (
        "14,2026-11-28,16:30,Ajax,PSV,2,1,H,fixturedl\n"
        "15,2026-12-02,20:00,Ajax,PSV,,, ,fixturedl\n"
        "15,not-a-date,20:00,Ajax,PSV,1,0,H,fixturedl\n"
        "15,2026-11-29,20:00,Ajax,Ajax,1,0,H,fixturedl\n"
    )
    rows = parse_open_matchday_results(content, "DED", 2026)

    assert len(rows) == 1
    row = rows[0]
    assert row["source"] == SOURCE
    assert row["competition_code"] == "DED"
    assert row["season"] == "2026"
    assert row["match_date"] == "2026-11-28"
    assert (row["home_score"], row["away_score"], row["result"]) == (2, 1, "H")
    assert row["source_url"].startswith("https://github.com/oladeeayo/open-matchday")


def test_parser_reuses_legacy_openfootball_source_key_for_same_match():
    from football_open_data_archive import parse_openfootball_matches

    open_matchday = parse_open_matchday_results(
        HEADER + "10,2026-11-28,16:30,Ajax,PSV,2,1,H,fixturedl\n",
        "DED",
        2026,
    )
    legacy = parse_openfootball_matches(
        "▪ Matchday 10\n  Sat Nov 28\n           Ajax v PSV 2-1\n",
        "DED",
        2026,
    )

    assert len(open_matchday) == 1
    assert len(legacy) == 1
    assert open_matchday[0]["source_key"] == legacy[0]["source_key"]
    assert open_matchday[0]["source"] == "open-matchday"



@pytest.mark.parametrize("competition", ["PL", "PD", "SA", "BL1", "FL1"])
def test_major_league_refresh_reuses_existing_football_data_source_key(competition):
    from football_archive import build_match_payload

    refreshed = parse_open_matchday_results(
        HEADER + "14,2026-11-28,16:30,Man United,Chelsea,2,1,H,espn\\n",
        competition,
        2026,
    )
    existing = build_match_payload(
        {
            "Date": "28/11/2026",
            "HomeTeam": "Man United",
            "AwayTeam": "Chelsea",
            "FTHG": "2",
            "FTAG": "1",
        },
        competition,
        "2627",
    )

    assert len(refreshed) == 1
    assert existing is not None
    assert refreshed[0]["season"] == "2627"
    assert refreshed[0]["source"] == "open-matchday"
    assert refreshed[0]["source_key"] == existing["source_key"]


def test_parser_rejects_unconfigured_competitions():
    with pytest.raises(ValueError):
        parse_open_matchday_results(HEADER, "UNKNOWN", 2026)


def test_sync_reports_latest_match_date_and_upserts_completed_rows(monkeypatch):
    import football_archive
    import football_open_matchday_archive as archive

    class FakeTable:
        def upsert(self, rows, on_conflict=None):
            self.rows = rows
            return self

        def execute(self):
            return type("Result", (), {"data": []})()

    class FakeClient:
        def table(self, _name):
            return FakeTable()

    monkeypatch.setattr(football_archive, "get_supabase_client", lambda: FakeClient())
    monkeypatch.setattr(
        archive,
        "_download_season",
        lambda code, year: (
            parse_open_matchday_results(
                HEADER + "12,2026-11-29,20:00,Ajax,PSV,2,1,H,espn\n",
                code,
                year,
            ),
            _source_url(code, year),
        ),
    )
    monkeypatch.setattr(archive, "_store_rows", lambda _client, rows: len(rows))

    result = archive.sync_open_matchday_archive(
        start_year=2026, end_year=2026, competitions=["DED"]
    )

    assert result["success"] is True
    assert result["source"] == "open-matchday"
    assert result["downloaded"] == 1
    assert result["inserted_or_updated"] == 1
    assert result["season_results"][0]["latest_match_date"] == "2026-11-29"
    assert result["coverage_by_competition"][0]["latest_match_date"] == "2026-11-29"


def test_sync_refreshes_only_the_published_current_season(monkeypatch):
    import football_archive
    import football_open_matchday_archive as archive

    calls = []
    monkeypatch.setattr(football_archive, "get_supabase_client", lambda: object())

    def fake_download(code, year):
        calls.append((code, year))
        return [], _source_url(code, year)

    monkeypatch.setattr(archive, "_download_season", fake_download)

    result = archive.sync_open_matchday_archive(
        start_year=2025, end_year=2026, competitions=["DED"]
    )

    assert calls == [("DED", datetime.now(timezone.utc).year)]
    assert result["start_year"] == datetime.now(timezone.utc).year
    assert result["season_results"][0]["season"] == str(datetime.now(timezone.utc).year)
