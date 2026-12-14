import pytest

from pdf_tools.core.pages import parse_pages
from pdf_tools.core.tool import ToolError


@pytest.mark.parametrize("spec,expected", [
    ("", [0, 1, 2, 3, 4]),
    ("tout", [0, 1, 2, 3, 4]),
    ("1-3", [0, 1, 2]),
    ("2, 4", [1, 3]),
    ("4-", [3, 4]),
    ("-2", [0, 1]),
    ("fin", [4]),
    ("fin-1", [4, 3, 2, 1, 0]),
    ("impair", [0, 2, 4]),
    ("pair", [1, 3]),
    ("3,1,3", [2, 0]),
])
def test_parse(spec, expected):
    assert parse_pages(spec, 5) == expected


def test_duplicates_allowed():
    assert parse_pages("1,1,2", 3, allow_duplicates=True) == [0, 0, 1]


@pytest.mark.parametrize("spec", ["0", "6", "a-b", "2-9"])
def test_invalid(spec):
    with pytest.raises(ToolError):
        parse_pages(spec, 5)
