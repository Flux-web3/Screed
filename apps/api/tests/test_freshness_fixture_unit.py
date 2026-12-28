from datetime import UTC, datetime, timedelta

from screed_api.ingestion.connectors.fixture import recent_dataset

NOW = datetime(2030, 5, 5, tzinfo=UTC)


def test_the_example_jobs_are_recent_and_the_wrong_date_stays_wrong() -> None:
    for board in ("fixture_board_a", "fixture_board_b"):
        dates = {r["id"]: r["published_at"] for r in recent_dataset(board, NOW)}
        wrong = dates.pop("A-1012", None)
        assert wrong is None or wrong.startswith("2099")
        moved = [datetime.fromisoformat(d) for d in dates.values() if d]
        assert NOW - timedelta(days=2) < max(moved) <= NOW - timedelta(days=1)
        assert min(moved) > NOW - timedelta(days=30)


def test_a_second_import_finds_the_same_dates() -> None:
    later = NOW + timedelta(seconds=90, microseconds=7)
    for board in ("fixture_board_a", "fixture_board_b"):
        assert recent_dataset(board, later) == recent_dataset(board, NOW)
