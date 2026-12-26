"""Tests for the decisions store: the idempotency memory."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.state import decisions  # noqa: E402


def test_record_load_filter_round_trip(tmp_path):
    path = tmp_path / "decisions.json"
    assert decisions.load_decisions(path) == {}

    decisions.record_decision("p1", "rejected", path=path)
    decisions.record_decision(
        "p2", "approved", applied=True,
        crm_result={"updated": {"id": "a1"}}, path=path)

    loaded = decisions.load_decisions(path)
    assert loaded["p1"]["decision"] == "rejected"
    assert loaded["p1"]["applied"] is False
    assert loaded["p2"]["decision"] == "approved"
    assert loaded["p2"]["applied"] is True
    assert loaded["p2"]["crm_result"] == {"updated": {"id": "a1"}}

    props = [{"id": "p1"}, {"id": "p2"}, {"id": "p3"}]
    assert decisions.filter_undecided(props, loaded) == [{"id": "p3"}]


def test_store_is_append_only(tmp_path):
    path = tmp_path / "decisions.json"
    decisions.record_decision("p1", "rejected", path=path)
    decisions.record_decision("p1", "approved", applied=True, path=path)
    import json
    events = json.loads(path.read_text(encoding="utf-8"))
    assert [e["decision"] for e in events] == ["rejected", "approved"]
    # The folded view shows the latest state.
    assert decisions.load_decisions(path)["p1"]["decision"] == "approved"
