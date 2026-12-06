import hashlib

import pytest

from football_archive import (
    APP_FINALIZED_COMPETITIONS,
    AppFinalizedMatchRequest,
    _build_app_finalized_payload,
    create_app_finalized_verification_token,
)


class _Result:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, table_name):
        self.table_name = table_name
        self.filters = {}

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def execute(self):
        if self.table_name == "football_team_aliases":
            return _Result([])
        if self.table_name == "football_archive_teams":
            return _Result([{"canonical_team_key": self.filters["canonical_team_key"]}])
        raise AssertionError(f"Unexpected table: {self.table_name}")


class _Client:
    def table(self, table_name):
        return _Query(table_name)


@pytest.mark.parametrize(
    "competition",
    ["PL", "PD", "SA", "BL1", "FL1", "DED", "PPL", "BSA", "CL"],
)
def test_app_finalized_archive_accepts_all_nine_competitions(monkeypatch, competition):
    monkeypatch.setenv("FOOTBALL_ARCHIVE_SIGNING_SECRET", "test-secret")
    values = {
        "match_id": 987654,
        "competition_code": competition,
        "status": "FINISHED",
        "utc_date": "2026-12-02T20:30:00Z",
        "home_team": "Club Alpha",
        "away_team": "Club Beta",
        "home_score": 2,
        "away_score": 1,
    }
    payload = AppFinalizedMatchRequest(
        **values,
        verification_token=create_app_finalized_verification_token(values),
    )

    row = _build_app_finalized_payload(payload, _Client())

    assert competition in APP_FINALIZED_COMPETITIONS
    assert row["competition_code"] == competition
    assert row["competition_name"] == APP_FINALIZED_COMPETITIONS[competition]["name"]
    assert row["source"] == "APP_FINALIZED"
    assert row["status"] == "FINISHED"
    assert row["result"] == "H"


def test_brasileirao_manual_archive_uses_calendar_year_and_openfootball_identity(monkeypatch):
    monkeypatch.setenv("FOOTBALL_ARCHIVE_SIGNING_SECRET", "test-secret")
    values = {
        "match_id": 987655,
        "competition_code": "BSA",
        "status": "FINISHED",
        "utc_date": "2026-03-15T20:30:00Z",
        "home_team": "Club Alpha",
        "away_team": "Club Beta",
        "home_score": 0,
        "away_score": 0,
    }
    payload = AppFinalizedMatchRequest(
        **values,
        verification_token=create_app_finalized_verification_token(values),
    )

    row = _build_app_finalized_payload(payload, _Client())

    identity = "|".join((
        "openfootball", "BSA", "2026", row["match_date"],
        row["home_team_key"], row["away_team_key"],
    ))
    assert row["season"] == "2026"
    assert row["source_key"] == hashlib.sha256(identity.encode("utf-8")).hexdigest()
    assert row["result"] == "D"

@pytest.mark.parametrize(
    "competition, utc_date, expected_season",
    [
        ("PPL", "2026-03-15T20:30:00Z", "2025"),
        ("DED", "2026-03-15T20:30:00Z", "2025"),
        ("CL", "2026-03-15T20:30:00Z", "2025"),
        ("BSA", "2026-03-15T20:30:00Z", "2026"),
    ],
)
def test_openfootball_competitions_reuse_existing_natural_archive_key(
    monkeypatch, competition, utc_date, expected_season
):
    monkeypatch.setenv("FOOTBALL_ARCHIVE_SIGNING_SECRET", "test-secret")
    values = {
        "match_id": 987656,
        "competition_code": competition,
        "status": "FINISHED",
        "utc_date": utc_date,
        "home_team": "Club Alpha",
        "away_team": "Club Beta",
        "home_score": 1,
        "away_score": 1,
    }
    payload = AppFinalizedMatchRequest(
        **values,
        verification_token=create_app_finalized_verification_token(values),
    )

    row = _build_app_finalized_payload(payload, _Client())

    identity = "|".join((
        "openfootball", competition, expected_season, row["match_date"],
        row["home_team_key"], row["away_team_key"],
    ))
    assert row["season"] == expected_season
    assert row["source_key"] == hashlib.sha256(identity.encode("utf-8")).hexdigest()
