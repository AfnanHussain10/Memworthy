"""Comparison signals (``compare: true``) see the conflict shortlist in a second judge call."""

from __future__ import annotations

from pathlib import Path

from memworthy.engine import EXISTING_HEADER, plan_calls, questions_hash
from memworthy.judges.mock import MockJudge
from memworthy.models import Candidate
from memworthy.policy.loader import load_policy, load_policy_text
from memworthy.policy.schema import PolicyTest
from memworthy.replay import replay_rules
from memworthy.testing import existing_memories, run_tests

POLICY = Path(__file__).resolve().parents[1] / "fixtures" / "policies" / \
    "client-facts-compare.yaml"
DUP = "The client's budget is 2 million AED."


def blind_text() -> str:
    """The test policy with ``compare`` removed: the old single-call behaviour."""
    return POLICY.read_text().replace("    compare: true\n", "")


def test_no_compare_signal_keeps_one_plain_call() -> None:
    policy = load_policy_text(blind_text())
    test = policy.spec.tests[0]
    calls = plan_calls(policy, Candidate.from_text(test.input),
                       existing_memories(policy, test))
    assert len(calls) == 1
    state, qs = calls[0]
    assert EXISTING_HEADER not in state and DUP not in state
    assert {q.name for q in qs} == {"type", "worth_keeping", "restates", "conflict"}


def test_compare_signal_gets_second_call_with_shortlist() -> None:
    policy = load_policy(POLICY)
    test = policy.spec.tests[0]
    cand = Candidate.from_text(test.input, subject="client")
    (main_state, main_qs), (cmp_state, cmp_qs) = plan_calls(
        policy, cand, existing_memories(policy, test))
    assert [q.name for q in main_qs] == ["type", "worth_keeping", "conflict"]
    assert [q.name for q in cmp_qs] == ["restates"]
    assert EXISTING_HEADER not in main_state
    assert cmp_state == f"{EXISTING_HEADER}\nm0: {DUP}\n\n{main_state}"
    conflict = next(q for q in main_qs if q.name == "conflict")
    assert conflict.options is not None and conflict.options["m0"] == DUP


def test_compare_signal_without_shortlist_is_not_asked() -> None:
    policy = load_policy(POLICY)
    [(state, qs)] = plan_calls(policy, Candidate.from_text(DUP, subject="client"), [])
    assert [q.name for q in qs] == ["type", "worth_keeping"]
    assert EXISTING_HEADER not in state


async def test_first_fact_is_judged_not_sent_to_review() -> None:
    # A judge that refuses compare questions without stored memories (as gpt-6-luna does)
    # must never be asked them: the first fact about a subject is judged normally.
    def responder(state: str, questions: list) -> dict:  # type: ignore[type-arg]
        assert "restates" not in {q.name for q in questions}
        return {}

    judge = MockJudge(defaults={"type": "fact", "worth_keeping": 0.9}, responder=responder)
    policy = load_policy(POLICY)
    [res] = await run_tests(policy, judge, [policy.spec.tests[-1]])
    assert res.decision.action == "store" and res.decision.error is None
    assert res.decision.signals["restates"] is None
    again = replay_rules(policy, res.decision)  # null compare signal is not "missing"
    assert again.method == "rules" and again.new is not None and again.new.action == "store"


async def test_no_questions_left_means_no_judge_call() -> None:
    text = """\
policy: p
version: "1"
types:
  fact: A fact
signals:
  restates: {noul: "Does this say the same as a stored memory?", compare: true}
rules:
  - {name: dup, when: "restates > 0.7 and conflict", then: merge}
  - {else: store}
"""
    judge = MockJudge()
    policy = load_policy_text(text)
    [res] = await run_tests(policy, judge, [PolicyTest(input="first fact", expect="store")])
    assert res.decision.action == "store" and judge.calls == []


async def test_restatement_merges_when_judge_sees_stored_memory() -> None:
    # The mock only answers "restates" high when the stored fact is in its state, as a judge
    # can only when it sees it: merge with compare, supersede without (the reported bug).
    judge = MockJudge(defaults={"type": "fact", "worth_keeping": 0.9, "restates": 0.05,
                                "conflict": "m0"},
                      rules=[(r"m0: The client's budget", {"restates": 0.95})])
    [res] = await run_tests(load_policy(POLICY), judge, [load_policy(POLICY).spec.tests[0]])
    assert res.decision.action == "merge" and res.passed
    assert res.decision.target is not None and res.decision.target.text == DUP
    [blind] = await run_tests(load_policy_text(blind_text()), MockJudge(
        defaults=judge.defaults, rules=[(r"m0: The client's budget", {"restates": 0.95})]),
        [load_policy(POLICY).spec.tests[0]])
    assert blind.decision.action == "supersede"


async def test_either_call_failing_applies_on_error() -> None:
    def responder(state: str, questions: list) -> dict:  # type: ignore[type-arg]
        if EXISTING_HEADER in state:
            return {"restates": "not-a-number"}
        return {}

    judge = MockJudge(defaults={"type": "fact", "worth_keeping": 0.9, "conflict": "m0"},
                      responder=responder)
    [res] = await run_tests(load_policy(POLICY), judge, [load_policy(POLICY).spec.tests[0]])
    assert res.decision.rule == "on_error" and res.decision.error


def test_questions_hash_stable_without_compare_and_changes_with_it() -> None:
    # Values from before compare signals existed: old ledgers still replay by rules.
    assert questions_hash(load_policy("personal-memory")) == "c07b6309c6dfa6b6"
    assert questions_hash(load_policy("dev-sessions")) == "06b13626ec787617"
    assert questions_hash(load_policy(POLICY)) != questions_hash(load_policy_text(blind_text()))


async def test_replay_reuses_recorded_compare_answers() -> None:
    judge = MockJudge(defaults={"type": "fact", "worth_keeping": 0.9, "restates": 0.95,
                                "conflict": "m0"})
    policy = load_policy(POLICY)
    [res] = await run_tests(policy, judge, [policy.spec.tests[0]])
    again = replay_rules(policy, res.decision)
    assert again.method == "rules" and again.new is not None and again.new.action == "merge"
