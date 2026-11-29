from pathlib import Path

from sync_football_archive import resolve_year_range


def test_archive_sync_defaults_to_current_and_previous_season():
    assert resolve_year_range(current_year=2026) == (2025, 2026)


def test_archive_sync_honors_manual_historical_range():
    assert resolve_year_range("2000", "2026", current_year=2026) == (2000, 2026)


def test_archive_sync_can_override_only_one_year_bound():
    assert resolve_year_range("2022", None, current_year=2026) == (2022, 2026)
    assert resolve_year_range(None, "2024", current_year=2026) == (2023, 2024)


def test_workflow_refreshes_archive_twice_daily():
    workflow = Path(".github/workflows/football_archive_sync.yml").read_text()
    assert 'cron: "17 5 * * *"' in workflow
    assert 'cron: "17 15 * * *"' in workflow
    assert "github.event.inputs.start_year || ''" in workflow
    assert "github.event.inputs.end_year || ''" in workflow


def test_archive_sync_distinguishes_missing_source_file_from_empty_csv(monkeypatch):
    import requests
    from types import SimpleNamespace

    import football_archive as archive

    monkeypatch.setattr(archive, "get_supabase_client", lambda: object())

    def missing_file(_competition, _season):
        raise requests.HTTPError(
            "404 Client Error",
            response=SimpleNamespace(status_code=404),
        )

    monkeypatch.setattr(archive, "_download_season", missing_file)
    result = archive.sync_football_archive(
        start_year=2026, end_year=2026, competitions=["PL"]
    )

    assert result["success"] is True
    assert result["available_files"] == 0
    assert result["unavailable_files"] == 1
    assert result["failed_files"] == 0
    assert result["season_results"] == [{
        "competition": "PL",
        "season": "2627",
        "status": "unavailable",
        "matches": 0,
    }]
    assert result["coverage_by_competition"][0]["unavailable_files"] == 1


def test_archive_sync_reports_available_season_with_zero_matches(monkeypatch):
    import football_archive as archive

    monkeypatch.setattr(archive, "get_supabase_client", lambda: object())
    monkeypatch.setattr(archive, "_download_season", lambda _competition, _season: [])

    result = archive.sync_football_archive(
        start_year=2026, end_year=2026, competitions=["PL"]
    )

    assert result["success"] is True
    assert result["available_files"] == 1
    assert result["unavailable_files"] == 0
    assert result["season_results"][0]["status"] == "available"
    assert result["season_results"][0]["matches"] == 0
    assert result["coverage_by_competition"][0]["seasons_with_zero_matches"] == 1


def test_sync_report_lists_each_competition_and_distinguishes_404_from_failure(tmp_path):
    from sync_football_archive import build_sync_markdown_summary, write_github_step_summary

    combined = {
        "success": True,
        "sources": [{
            "source": "openfootball",
            "downloaded": 12,
            "inserted_or_updated": 12,
            "failed_files": 0,
            "unavailable_files": 1,
            "season_results": [
                {"competition": "CL", "season": "2025", "status": "available", "matches": 12},
                {"competition": "CL", "season": "2026", "status": "unavailable", "matches": 0},
            ],
            "errors": [],
        }],
    }

    report = build_sync_markdown_summary(combined)
    assert "| CL | 2025 | Available | 12 |" in report
    assert "Not published / unavailable (404)" in report
    assert "not treated as a download error" in report
    assert "Overall result:** SUCCESS" in report

    summary_path = tmp_path / "summary.md"
    assert write_github_step_summary(combined, str(summary_path)) is True
    assert summary_path.read_text(encoding="utf-8") == report


def test_sync_report_marks_zero_match_source_file_as_warning():
    from sync_football_archive import build_sync_markdown_summary

    report = build_sync_markdown_summary({
        "success": True,
        "sources": [{
            "source": "football-data.co.uk",
            "season_results": [{
                "competition": "PL", "season": "2627",
                "status": "available", "matches": 0,
            }],
        }],
    })

    assert "Available, zero matches" in report
    assert "contains no completed matches" in report


def test_sync_report_marks_import_failure_clearly():
    from sync_football_archive import build_sync_markdown_summary

    report = build_sync_markdown_summary({
        "success": False,
        "sources": [{
            "source": "openfootball",
            "failed_files": 1,
            "unavailable_files": 0,
            "season_results": [{
                "competition": "PPL", "season": "2026",
                "status": "failed", "matches": 0,
            }],
            "errors": ["PPL/2026: network error"],
        }],
    })

    assert "Overall result:** FAILED" in report
    assert "FAILED" in report
    assert "Import error: PPL/2026: network error" in report


def test_sync_report_shows_open_matchday_attribution_and_latest_result():
    from sync_football_archive import build_sync_markdown_summary

    report = build_sync_markdown_summary({
        "success": True,
        "sources": [{
            "source": "open-matchday",
            "downloaded": 10,
            "inserted_or_updated": 10,
            "failed_files": 0,
            "unavailable_files": 0,
            "attribution": "open-matchday (personal, non-commercial use; attribution required)",
            "source_url": "https://github.com/oladeeayo/open-matchday",
            "season_results": [{
                "competition": "DED", "season": "2026",
                "status": "available", "matches": 10,
                "latest_match_date": "2026-11-29",
            }],
            "coverage_by_competition": [{
                "competition": "DED", "latest_match_date": "2026-11-29",
            }],
            "errors": [],
        }],
    })

    assert "| open-matchday | DED | 2026 | Available | 10 | 2026-11-29 |" in report
    assert "personal, non-commercial use" in report
    assert "Latest result — DED: 2026-11-29" in report
