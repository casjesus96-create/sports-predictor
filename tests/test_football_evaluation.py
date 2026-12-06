from football_evaluation_api import evaluate_rows


def row(home, draw, away, hs, aws, competition="PL"):
    return {
        "home_probability": home, "draw_probability": draw, "away_probability": away,
        "actual_home_score": hs, "actual_away_score": aws,
        "competition_code": competition,
    }


def test_evaluation_computes_metrics_and_groups_competition():
    result = evaluate_rows([
        row(0.7, 0.2, 0.1, 2, 0),
        row(0.2, 0.5, 0.3, 1, 1, "PD"),
        row(0.1, 0.2, 0.7, 0, 2),
    ])
    assert result["sample_size"] == 3
    assert result["metrics"]["accuracy"] == 1
    assert result["metrics"]["brier_score"] >= 0
    assert result["metrics"]["log_loss"] > 0
    assert set(result["by_outcome"]) == {"home", "draw", "away"}
    assert set(result["by_competition"]) == {"PL", "PD"}
    assert result["status"] == "insufficient_data"


def test_evaluation_skips_invalid_rows_and_handles_empty_input():
    result = evaluate_rows([
        row(0.8, 0.3, 0.1, 1, 0),
        row(0.5, 0.3, 0.2, None, 0),
    ])
    assert result["sample_size"] == 0
    assert result["skipped_rows"] == 2
    assert result["metrics"] is None
    assert result["status"] == "insufficient_data"


def test_evaluation_normalizes_small_probability_rounding_difference():
    result = evaluate_rows([row(0.6, 0.2, 0.21, 1, 0)])
    assert result["sample_size"] == 1
    assert result["metrics"]["accuracy"] == 1



def test_competition_calibration_reports_date_cluster_uncertainty_and_eligibility():
    from football_evaluation_api import _competition_calibration

    items = []
    for day in range(20):
        for match in range(3):
            actual = ("home", "draw", "away")[(day + match) % 3]
            probabilities = [0.50, 0.25, 0.25]
            items.append((
                {"kickoff_at": f"2026-01-{day + 1:02d}T12:00:00Z"},
                probabilities,
                actual,
                0,
            ))

    result = _competition_calibration(items, seed=77)
    assert result["sample_size"] == 60
    assert result["independent_dates"] == 20
    assert result["eligible_for_descriptive_comparison"] is True
    assert result["scope"] == "official_model_settled_snapshots_only"
    assert set(result["outcomes"]) == {"home", "draw", "away"}
    assert result["outcomes"]["home"]["bias_ci_95"] is not None
    assert result["outcomes"]["home"]["interpretation"] in {
        "SOBREESTIMACION", "SUBESTIMACION", "SIN_EVIDENCIA_CONCLUYENTE"
    }


def test_competition_calibration_marks_small_samples_and_missing_dates():
    from football_evaluation_api import _competition_calibration

    items = [
        ({"kickoff_at": None}, [0.5, 0.25, 0.25], "home", 0)
        for _ in range(60)
    ]
    result = _competition_calibration(items, seed=3)
    assert result["sample_size"] == 60
    assert result["independent_dates"] == 0
    assert result["eligible_for_descriptive_comparison"] is False
    assert result["outcomes"]["home"]["bias_ci_95"] is None
    assert result["outcomes"]["home"]["interpretation"] == "IC95_NO_ESTIMABLE"



def test_season_key_uses_july_to_june_boundaries():
    from football_evaluation_api import _season_key

    assert _season_key("2026-07-01T00:00:00Z") == "2026-27"
    assert _season_key("2026-11-08T12:00:00Z") == "2026-27"
    assert _season_key("2027-06-30T23:59:00Z") == "2026-27"
    assert _season_key("2027-07-01T00:00:00Z") == "2027-28"
    assert _season_key(None) is None
    assert _season_key("unknown") is None


def test_season_calibration_remains_descriptive_and_requires_independent_dates():
    from football_evaluation_api import _competition_calibration

    items = []
    for day in range(12):
        for match in range(5):
            items.append((
                {"kickoff_at": f"2026-08-{day + 1:02d}T12:00:00Z"},
                [0.50, 0.25, 0.25],
                ("home", "draw", "away")[(day + match) % 3],
                0,
            ))
    result = _competition_calibration(items, seed=2026)
    assert result["sample_size"] == 60
    assert result["independent_dates"] == 12
    assert result["eligible_for_descriptive_comparison"] is True
    assert result["scope"] == "official_model_settled_snapshots_only"


def test_season_metrics_use_home_draw_and_away_actual_indices():
    import math
    from football_evaluation_api import _season_metrics

    items = [
        ({"kickoff_at": "2026-08-01T12:00:00Z"}, [0.8, 0.1, 0.1], "home", 0),
        ({"kickoff_at": "2026-08-02T12:00:00Z"}, [0.1, 0.8, 0.1], "draw", 1),
        ({"kickoff_at": "2026-08-03T12:00:00Z"}, [0.1, 0.1, 0.8], "away", 2),
    ]

    metrics = _season_metrics(items)

    assert metrics["accuracy"] == 1.0
    assert metrics["brier_score"] == 0.06
    assert math.isclose(metrics["log_loss"], -math.log(0.8), abs_tol=1e-6)


def test_history_defaults_to_official_model_and_supports_all_competitions(monkeypatch):
    from types import SimpleNamespace
    import football_evaluation_api as api

    class FakeQuery:
        def __init__(self):
            self.filters = []
            self.orders = []
            self.selected = None
            self.range_value = None
        def select(self, value, count=None):
            self.selected = value
            return self
        def order(self, field, desc=False):
            self.orders.append((field, desc))
            return self
        def range(self, start, end):
            self.range_value = (start, end)
            return self
        def eq(self, field, value):
            self.filters.append(("eq", field, value))
            return self
        def neq(self, field, value):
            self.filters.append(("neq", field, value))
            return self
        def or_(self, value):
            self.filters.append(("or", value))
            return self
        def execute(self):
            return SimpleNamespace(data=[{"id": "snapshot-1"}], count=1)

    query = FakeQuery()
    class FakeClient:
        def table(self, name):
            assert name == "football_prediction_snapshots"
            return query

    monkeypatch.setattr(api, "get_supabase_client", lambda: FakeClient())
    result = api.football_prediction_history(
        competition=None, team=None, result_status=None,
        model_version=None, model_scope="OFFICIAL",
        date_from=None, date_to=None, page=1, limit=500,
    )

    assert result["count"] == 1
    assert result["filters"]["competition"] is None
    assert result["filters"]["model_scope"] == "OFFICIAL"
    assert ("eq", "model_version", api.MODEL_VERSION) in query.filters
    assert query.range_value == (0, 499)
    assert query.orders == [("kickoff_at", True), ("created_at", True)]


def test_history_can_separate_experimental_and_all_model_snapshots(monkeypatch):
    from types import SimpleNamespace
    import football_evaluation_api as api

    class FakeQuery:
        def __init__(self):
            self.filters = []
        def select(self, value, count=None): return self
        def order(self, field, desc=False): return self
        def range(self, start, end):
            self.range_value = (start, end)
            return self
        def eq(self, field, value):
            self.filters.append(("eq", field, value))
            return self
        def neq(self, field, value):
            self.filters.append(("neq", field, value))
            return self
        def execute(self): return SimpleNamespace(data=[], count=0)

    query = FakeQuery()
    class FakeClient:
        def table(self, name): return query

    monkeypatch.setattr(api, "get_supabase_client", lambda: FakeClient())
    experimental = api.football_prediction_history(
        competition="pl", team=None, result_status="PENDING",
        model_version=None, model_scope="EXPERIMENTAL",
        date_from=None, date_to=None, page=1, limit=200,
    )
    assert ("neq", "model_version", api.MODEL_VERSION) in query.filters
    assert ("eq", "competition_code", "PL") in query.filters
    assert ("eq", "result_status", "PENDING") in query.filters
    assert experimental["filters"]["model_scope"] == "EXPERIMENTAL"

    query.filters.clear()
    all_models = api.football_prediction_history(
        competition=None, team=None, result_status=None,
        model_version=None, model_scope="ALL",
        date_from=None, date_to=None, limit=200,
    )
    assert not any(item[1] == "model_version" for item in query.filters)
    assert all_models["filters"]["model_scope"] == "ALL"


def test_history_applies_team_and_inclusive_calendar_date_filters(monkeypatch):
    from datetime import date
    from types import SimpleNamespace
    import football_evaluation_api as api

    class FakeQuery:
        def __init__(self):
            self.filters = []
        def select(self, value, count=None): return self
        def order(self, field, desc=False): return self
        def range(self, start, end):
            self.range_value = (start, end)
            return self
        def eq(self, field, value):
            self.filters.append(("eq", field, value))
            return self
        def neq(self, field, value):
            self.filters.append(("neq", field, value))
            return self
        def gte(self, field, value):
            self.filters.append(("gte", field, value))
            return self
        def lt(self, field, value):
            self.filters.append(("lt", field, value))
            return self
        def or_(self, value):
            self.filters.append(("or", value))
            return self
        def execute(self):
            return SimpleNamespace(data=[{"id": "matching-snapshot"}], count=1)

    query = FakeQuery()
    class FakeClient:
        def table(self, name):
            assert name == "football_prediction_snapshots"
            return query

    monkeypatch.setattr(api, "get_supabase_client", lambda: FakeClient())
    result = api.football_prediction_history(
        competition="PL", team="Liverpool", result_status="SETTLED",
        model_version=None, model_scope="OFFICIAL",
        date_from=date(2026, 11, 1), date_to=date(2026, 11, 29), page=1, limit=500,
    )

    assert result["count"] == 1
    assert ("gte", "kickoff_at", "2026-11-01") in query.filters
    assert ("lt", "kickoff_at", "2026-11-30") in query.filters
    assert any(item[0] == "or" and "Liverpool" in item[1] for item in query.filters)
    assert result["filters"]["date_from"] == "2026-11-01"
    assert result["filters"]["date_to"] == "2026-11-29"


def test_history_rejects_reversed_date_range():
    from datetime import date
    import pytest
    from fastapi import HTTPException
    import football_evaluation_api as api

    with pytest.raises(HTTPException) as error:
        api.football_prediction_history(
            competition=None, team=None, result_status=None,
            model_version=None, model_scope="OFFICIAL",
            date_from=date(2026, 11, 30), date_to=date(2026, 11, 1), limit=200,
        )
    assert error.value.status_code == 422


def test_evaluation_endpoint_does_not_depend_on_history_date_filters(monkeypatch):
    from types import SimpleNamespace
    import football_evaluation_api as api

    class FakeQuery:
        def select(self, value): return self
        def eq(self, field, value): return self
        def order(self, field, desc=False): return self
        def limit(self, value): return self
        def execute(self): return SimpleNamespace(data=[])

    class FakeClient:
        def table(self, name):
            assert name == "football_prediction_snapshots"
            return FakeQuery()

    monkeypatch.setattr(api, "get_supabase_client", lambda: FakeClient())
    result = api.football_evaluation(competition=None, model_version=None, limit=2000)

    assert result["success"] is True
    assert result["read_only"] is True
    assert result["sample_size"] == 0
    assert result["source"] == "football_prediction_snapshots"


def test_history_uses_stable_page_ranges_and_returns_navigation_metadata(monkeypatch):
    from types import SimpleNamespace
    import football_evaluation_api as api

    class FakeQuery:
        def __init__(self):
            self.range_value = None
            self.filters = []
        def select(self, value, count=None): return self
        def order(self, field, desc=False): return self
        def range(self, start, end):
            self.range_value = (start, end)
            return self
        def eq(self, field, value):
            self.filters.append(("eq", field, value))
            return self
        def neq(self, field, value): return self
        def execute(self):
            return SimpleNamespace(data=[{"id": "snapshot-51"}], count=123)

    query = FakeQuery()
    class FakeClient:
        def table(self, name): return query

    monkeypatch.setattr(api, "get_supabase_client", lambda: FakeClient())
    result = api.football_prediction_history(
        competition=None, team=None, result_status=None,
        model_version=None, model_scope="OFFICIAL",
        date_from=None, date_to=None, page=2, page_size=50, limit=None,
    )

    assert query.range_value == (50, 99)
    assert result["count"] == 123
    assert result["pagination"] == {
        "page": 2, "page_size": 50, "total_pages": 3,
        "has_previous": True, "has_next": True, "start": 51, "end": 51,
    }


def test_history_reports_last_page_without_next_page(monkeypatch):
    from types import SimpleNamespace
    import football_evaluation_api as api

    class FakeQuery:
        def select(self, value, count=None): return self
        def order(self, field, desc=False): return self
        def range(self, start, end):
            self.range_value = (start, end)
            return self
        def eq(self, field, value): return self
        def execute(self): return SimpleNamespace(data=[{"id": "last"}], count=101)

    class FakeClient:
        def table(self, name): return FakeQuery()

    monkeypatch.setattr(api, "get_supabase_client", lambda: FakeClient())
    result = api.football_prediction_history(
        competition=None, team=None, result_status=None,
        model_version=None, model_scope="OFFICIAL",
        date_from=None, date_to=None, page=3, page_size=50, limit=None,
    )
    assert result["pagination"]["total_pages"] == 3
    assert result["pagination"]["has_next"] is False
    assert result["pagination"]["has_previous"] is True
