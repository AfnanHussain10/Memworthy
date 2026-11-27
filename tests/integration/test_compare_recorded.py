"""Comparison signals on real recorded Jev answers (recorded 2026-11-27, jev-1.13.0)."""

from __future__ import annotations

from pathlib import Path

from memworthy.judges.recorded import RecordedJudge
from memworthy.policy.loader import load_policy, load_policy_text
from memworthy.testing import run_tests

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "tests" / "fixtures" / "policies" / "client-facts-compare.yaml"
FIXTURES = ROOT / "tests" / "fixtures" / "recorded" / "client-facts-compare.json"


def recorded() -> RecordedJudge:
    judge = RecordedJudge(FIXTURES)
    assert not judge.synthetic
    return judge


async def test_restatements_merge_when_restates_sees_the_store() -> None:
    results = await run_tests(load_policy(POLICY), recorded())
    assert all(r.passed for r in results), [r.reason for r in results if not r.passed]
    merges = [r for r in results if r.decision.action == "merge"]
    assert len(merges) == 4
    for r in merges:
        restates = r.decision.signals["restates"]
        assert restates is not None and isinstance(restates.value, float)
        assert restates.value > 0.7


async def test_without_compare_restatements_become_supersedes() -> None:
    # The reported bug, on the same recorded calls: the judge cannot see the stored fact.
    blind = load_policy_text(POLICY.read_text().replace("    compare: true\n", ""))
    results = await run_tests(blind, recorded())
    restated = [r for r in results if r.test.expect == "merge"]
    assert len(restated) == 4
    assert all(r.decision.action == "supersede" for r in restated)
