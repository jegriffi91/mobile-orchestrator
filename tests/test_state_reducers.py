"""Reducer tests — table-driven.

Validates the four reducer flavors used in ``HarnessState``: ``replace_last``,
``keep_first``, ``operator.add``, and ``langgraph.add_messages``.
"""

from __future__ import annotations

from operator import add

import pytest
from langgraph.graph.message import add_messages

from mobile_orchestrator.state import append_or_clear, keep_first, replace_last


class TestReplaceLast:
    def test_overwrites_existing(self) -> None:
        assert replace_last("old", "new") == "new"

    def test_overwrites_with_none(self) -> None:
        assert replace_last("old", None) is None

    def test_first_write(self) -> None:
        assert replace_last(None, "new") == "new"

    @pytest.mark.parametrize("typ", [str, int, float, list, dict])
    def test_type_preservation(self, typ: type) -> None:
        old, new = typ(), typ()
        assert replace_last(old, new) is new


class TestKeepFirst:
    def test_preserves_initial(self) -> None:
        assert keep_first("first", "second") == "first"

    def test_accepts_first_when_old_none(self) -> None:
        assert keep_first(None, "new") == "new"

    def test_double_none(self) -> None:
        assert keep_first(None, None) is None

    def test_treats_falsy_as_unset(self) -> None:
        # LangGraph initializes str/list/int TypedDict fields to type defaults
        # before merging the payload; we treat those defaults as "unset" so the
        # payload's real value wins on the first merge.
        assert keep_first("", "set later") == "set later"
        assert keep_first([], ["item"]) == ["item"]
        assert keep_first(0, 5) == 5

    def test_preserves_set_value_against_later_writes(self) -> None:
        assert keep_first("first", "second") == "first"
        assert keep_first([1], [2]) == [1]


class TestListAdd:
    def test_concatenates(self) -> None:
        assert add([1, 2], [3, 4]) == [1, 2, 3, 4]

    def test_does_not_mutate_inputs(self) -> None:
        a = [1]
        b = [2]
        result = add(a, b)
        assert result == [1, 2]
        assert a == [1] and b == [2]


class TestAppendOrClear:
    def test_appends_when_both_set(self) -> None:
        assert append_or_clear([1, 2], [3, 4]) == [1, 2, 3, 4]

    def test_clears_on_explicit_none(self) -> None:
        assert append_or_clear([1, 2], None) == []

    def test_handles_none_old(self) -> None:
        assert append_or_clear(None, [1, 2]) == [1, 2]

    def test_does_not_mutate_inputs(self) -> None:
        a = [1, 2]
        b = [3]
        result = append_or_clear(a, b)
        assert result == [1, 2, 3]
        assert a == [1, 2] and b == [3]


class TestAddMessages:
    def test_appends_distinct(self) -> None:
        from langchain_core.messages import HumanMessage

        m1 = HumanMessage(content="a", id="1")
        m2 = HumanMessage(content="b", id="2")
        merged = add_messages([m1], [m2])
        assert [m.content for m in merged] == ["a", "b"]

    def test_dedupes_by_id(self) -> None:
        from langchain_core.messages import HumanMessage

        m1 = HumanMessage(content="a", id="1")
        m1_dup = HumanMessage(content="a-prime", id="1")
        merged = add_messages([m1], [m1_dup])
        assert len(merged) == 1
        assert merged[0].content == "a-prime"
