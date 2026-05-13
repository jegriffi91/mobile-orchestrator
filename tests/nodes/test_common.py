"""Tests for the shared signature helpers.

C1 review finding: ``failure_signature([])`` returned the literal ``"build-error"``
for every build failure, so consecutive build failures of different causes all hashed
identically and tripped ``stuck_counter`` after just two iterations of any build error.
We split out ``build_failure_signature(output: str)`` to canonicalize build-stage
failures from the build log directly.
"""

from __future__ import annotations

from mobile_orchestrator.nodes._common import (
    build_failure_signature,
    failure_signature,
)


def test_build_failure_signature_distinguishes_errors() -> None:
    a = build_failure_signature("foo.swift:42:1: error: Cannot find 'foo' in scope")
    b = build_failure_signature("bar.swift:88:1: error: Type 'X' has no member 'y'")
    assert a != b, "different build errors must produce different signatures"


def test_build_failure_signature_stable_for_identical_output() -> None:
    output = "Some build noise\nbar.swift:88:1: error: oops\nmore output"
    assert build_failure_signature(output) == build_failure_signature(output)


def test_build_failure_signature_extracts_first_error_line() -> None:
    """The first ``error:`` line dominates the signature so cosmetic log noise
    (timestamps, warnings, build phase headers) doesn't shift the hash."""
    a = build_failure_signature(
        "[Build] 12:00:01 starting\n"
        "warning: deprecated API\n"
        "foo.swift:42:1: error: real failure\n"
        "more noise\n"
    )
    b = build_failure_signature(
        "[Build] 12:05:01 starting\n"
        "warning: different warning\n"
        "foo.swift:42:1: error: real failure\n"
        "different tail\n"
    )
    assert a == b, "differing prefixes/suffixes with the same first error must hash equal"


def test_build_failure_signature_handles_empty() -> None:
    sig = build_failure_signature("")
    assert sig and sig != "build-error", "empty output must still hash to something stable"


def test_build_failure_signature_is_distinct_from_test_signature() -> None:
    """A build-stage failure and a test-stage failure should NEVER look identical
    to ``stuck_counter`` even by accident."""
    build_sig = build_failure_signature("foo.swift:1:1: error: nope")
    test_sig = failure_signature([{"name": "T.testA", "file": "foo.swift", "line": 1}])
    assert build_sig != test_sig
