"""pytest suite: the real project must pass, and known-bad edits must be caught."""
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from validate_pbip import validate_root  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SALES = "SalesDemo.SemanticModel/definition/tables/Sales.tmdl"


def test_project_is_valid():
    rep = validate_root(ROOT)
    assert rep.errors == [], "\n".join(rep.errors)


@pytest.fixture
def copy(tmp_path):
    dst = tmp_path / "proj"
    shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(".git", "tests", ".github"))
    return dst


def edit(path: Path, old: str, new: str):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def errors(root):
    return "\n".join(validate_root(root).errors)


def test_catches_unknown_column_in_dax(copy):
    edit(copy / SALES, "SUM(Sales[Amount])", "SUM(Sales[Revenue])")
    assert "unknown column 'Sales[Revenue]'" in errors(copy)


def test_catches_unknown_measure_in_dax(copy):
    edit(copy / SALES, "[Order Count]\n", "[Orders]\n")
    assert "unknown measure '[Orders]'" in errors(copy)


def test_catches_missing_description(copy):
    edit(copy / SALES, "\t/// Number of distinct orders.\n", "")
    assert "'Order Count' has no description" in errors(copy)


def test_catches_missing_format_string(copy):
    edit(copy / SALES, "\t\tformatString: #,0\n", "")
    assert "'Order Count' has no formatString" in errors(copy)


def test_catches_broken_relationship(copy):
    edit(copy / "SalesDemo.SemanticModel/definition/relationships.tmdl",
         "Product.ProductKey", "Product.ProductID")
    assert "column 'Product[ProductID]' does not exist" in errors(copy)


def test_catches_missing_table_file(copy):
    (copy / "SalesDemo.SemanticModel/definition/tables/Product.tmdl").unlink()
    assert "ref table 'Product' has no tables/*.tmdl file" in errors(copy)


def test_catches_space_indentation(copy):
    edit(copy / SALES, "\tlineageTag: 1d5e0c4a-0001-4a00-9000-000000000001",
         "    lineageTag: 1d5e0c4a-0001-4a00-9000-000000000001")
    assert "must use tabs" in errors(copy)


def test_catches_bad_json(copy):
    (copy / "SalesDemo.Report/definition.pbir").write_text("{ not json")
    assert "invalid JSON" in errors(copy)


def test_catches_duplicate_lineage_tag(copy):
    edit(copy / SALES, "000000000102", "000000000101")
    assert "duplicates" in errors(copy)
