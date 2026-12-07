import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FakeRag:
    """In-memory stand-in for rag.case_store (same interface)."""

    def __init__(self):
        self.cases = {}

    def lookup(self, fault, prio, features):
        from rag.case_store import signature
        sig = signature(fault, prio, features)
        if sig in self.cases:
            self.cases[sig]["hit_count"] += 1
            return {"hit": True, "match": "exact", "signature": sig, "report": self.cases[sig]["report"],
                    "similarity": 1.0, "hit_count": self.cases[sig]["hit_count"]}
        return {"hit": False, "match": None, "signature": sig, "report": None, "similarity": None, "hit_count": 0}

    def store(self, fault, prio, features, report, source="llm"):
        from rag.case_store import signature
        sig = signature(fault, prio, features)
        self.cases[sig] = {"signature": sig, "report": report, "hit_count": 0, "fault_type": fault}
        return sig

    def list_cases(self):
        return list(self.cases.values())


class FakeLLM:
    def __init__(self):
        self.calls = 0

    def __call__(self, snapshot, knowledge):
        self.calls += 1
        r = snapshot["result"]
        return f"STATUS: {r['priority'].upper()}\nWHAT IS HAPPENING: mocked report for {r['fault_type']}"


@pytest.fixture
def fake_rag():
    return FakeRag()


@pytest.fixture
def fake_llm():
    return FakeLLM()


@pytest.fixture
def tmp_event_log(tmp_path):
    from api.pipeline import EventLog
    return EventLog(tmp_path / "events.sqlite")
