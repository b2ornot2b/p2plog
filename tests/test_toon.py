from __future__ import annotations

from p2plog.toon import encode


def test_empty_list() -> None:
    assert encode([]) == "[0]{}:\n"


def test_single_row() -> None:
    result = encode([{"a": 1, "b": "hello"}])
    assert result == "[1]{a,b}:\n1,hello\n"


def test_multiple_rows() -> None:
    rows = [{"x": 1, "y": 2}, {"x": 3, "y": 4}]
    result = encode(rows)
    assert result == "[2]{x,y}:\n1,2\n3,4\n"


def test_quoting_commas() -> None:
    result = encode([{"msg": "a,b", "n": 1}])
    assert result == '[1]{msg,n}:\n"a,b",1\n'


def test_quoting_quotes() -> None:
    result = encode([{"msg": 'say "hi"', "n": 1}])
    assert result == '[1]{msg,n}:\n"say ""hi""",1\n'


def test_quoting_newlines() -> None:
    result = encode([{"msg": "line1\nline2", "n": 1}])
    assert result == '[1]{msg,n}:\n"line1\nline2",1\n'


def test_none_values() -> None:
    result = encode([{"a": None, "b": "ok"}])
    assert result == "[1]{a,b}:\n,ok\n"
