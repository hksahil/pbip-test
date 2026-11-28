#!/usr/bin/env python3
"""Validate Power BI Project (PBIP) folders and their TMDL semantic models.

Usage:
    python tests/validate_pbip.py [ROOT]

Finds every *.pbip under ROOT (default: repo root), then checks:
  * .pbip / .pbir / .pbism files are valid JSON and point at folders that exist
  * TMDL files use tab indentation
  * every `ref table` in model.tmdl has a tables/<name>.tmdl file and vice versa
  * no duplicate table, column, measure or lineageTag
  * relationships point at tables and columns that exist
  * DAX references like Table[Column] and [Measure] resolve
  * every measure has a description (/// comment) and a formatString

Exits 1 if any ERROR is found. WARNINGs are printed but don't fail the build.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ----------------------------------------------------------------- data model


@dataclass
class Measure:
    name: str
    expression: str
    props: dict = field(default_factory=dict)
    description: str = ""
    file: str = ""
    line: int = 0


@dataclass
class Column:
    name: str
    props: dict = field(default_factory=dict)
    line: int = 0


@dataclass
class Table:
    name: str
    file: str
    props: dict = field(default_factory=dict)
    columns: dict = field(default_factory=dict)
    measures: dict = field(default_factory=dict)


@dataclass
class Report:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def error(self, where, msg):
        self.errors.append(f"ERROR   {where}: {msg}")

    def warn(self, where, msg):
        self.warnings.append(f"WARNING {where}: {msg}")


# ------------------------------------------------------------------- parsing

NAME_RE = re.compile(r"^(?:'((?:[^']|'')*)'|([^\s=:]+))\s*(.*)$")


def split_name(rest: str) -> tuple[str, str]:
    """`'Total Sales' = SUM(x)` -> ("Total Sales", "= SUM(x)")."""
    m = NAME_RE.match(rest.strip())
    if not m:
        return rest.strip(), ""
    name = m.group(1).replace("''", "'") if m.group(1) is not None else m.group(2)
    return name, m.group(3).strip()


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip("\t"))


def parse_table(path: Path, rep: Report) -> Table | None:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    where = path.as_posix()

    for i, ln in enumerate(lines, 1):
        lead = ln[: len(ln) - len(ln.lstrip())]
        if " " in lead and ln.strip():
            rep.error(f"{where}:{i}", "indentation must use tabs, not spaces")
            return None

    table = None
    current = None  # Column | Measure | None
    doc: list[str] = []
    in_expr = False
    expr_indent = 0
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        stripped = raw.strip()
        level = indent_of(raw)

        if in_expr:
            if not stripped or level >= expr_indent:
                if isinstance(current, Measure):
                    current.expression += "\n" + stripped
                continue
            in_expr = False

        if not stripped:
            continue
        if stripped.startswith("///"):
            doc.append(stripped[3:].strip())
            continue
        if stripped.startswith("//"):
            continue

        if level == 0:
            kw, _, rest = stripped.partition(" ")
            if kw != "table":
                rep.error(f"{where}:{i}", f"expected 'table', found '{kw}'")
                return None
            name, _ = split_name(rest)
            table = Table(name=name, file=where)
            doc = []
            continue

        if table is None:
            rep.error(f"{where}:{i}", "content before 'table' declaration")
            return None

        if level == 1:
            kw, _, rest = stripped.partition(" ")
            if kw == "measure":
                name, tail = split_name(rest)
                expr = tail[1:].strip() if tail.startswith("=") else ""
                current = Measure(name, expr, description=" ".join(doc), file=where, line=i)
                if name in table.measures:
                    rep.error(f"{where}:{i}", f"duplicate measure '{name}'")
                table.measures[name] = current
                if tail.startswith("=") and not expr:
                    in_expr, expr_indent = True, 3
            elif kw == "column":
                name, tail = split_name(rest)
                current = Column(name, line=i)
                if name in table.columns:
                    rep.error(f"{where}:{i}", f"duplicate column '{name}'")
                table.columns[name] = current
                if tail.startswith("=") and not tail[1:].strip():
                    in_expr, expr_indent = True, 3
            elif kw in ("partition", "hierarchy", "calculationGroup", "annotation",
                        "changedProperty", "extendedProperty"):
                current = None
                _, tail = split_name(rest)
                if tail.startswith("=") and kw == "partition":
                    pass  # partition props follow; `source =` handled below
            elif ":" in stripped:
                k, _, v = stripped.partition(":")
                table.props[k.strip()] = v.strip()
                current = None
            else:
                table.props[stripped] = True
                current = None
            doc = []
            continue

        # level >= 2: properties of the current object
        if ":" in stripped and not stripped.endswith("="):
            k, _, v = stripped.partition(":")
            if current is not None:
                current.props[k.strip()] = v.strip()
        elif stripped.endswith("="):  # e.g. `source =` with a multi-line body
            in_expr, expr_indent = True, level + 2
        elif current is not None:
            current.props[stripped] = True

    if table is None:
        rep.error(where, "no 'table' declaration found")
    return table


def parse_model_refs(path: Path) -> list[str]:
    refs = []
    for ln in path.read_text(encoding="utf-8-sig").splitlines():
        s = ln.strip()
        if s.startswith("ref table "):
            refs.append(split_name(s[len("ref table "):])[0])
    return refs


def parse_relationships(path: Path) -> list[dict]:
    rels, cur = [], None
    for i, ln in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith("//"):
            continue
        if indent_of(ln) == 0 and s.startswith("relationship "):
            cur = {"id": s.split(" ", 1)[1], "line": i}
            rels.append(cur)
        elif cur is not None and ":" in s:
            k, _, v = s.partition(":")
            cur[k.strip()] = v.strip()
    return rels


def split_col_ref(ref: str) -> tuple[str, str]:
    """`Sales.ProductKey` or `'My Table'.'My Col'` -> (table, column)."""
    m = re.match(r"^(?:'((?:[^']|'')*)'|([^.]+))\.(?:'((?:[^']|'')*)'|(.+))$", ref)
    if not m:
        return ref, ""
    t = (m.group(1) or "").replace("''", "'") or m.group(2)
    c = (m.group(3) or "").replace("''", "'") or m.group(4)
    return t, c


# DAX refs: 'Table Name'[Col]  Table[Col]  [MeasureOrCol]
DAX_REF = re.compile(r"(?:'((?:[^']|'')+)'|\b([A-Za-z_][\w]*))?\[([^\]]+)\]")


def strip_dax_strings_comments(expr: str) -> str:
    expr = re.sub(r'"(?:[^"]|"")*"', '""', expr)
    expr = re.sub(r"//[^\n]*|--[^\n]*", "", expr)
    return re.sub(r"/\*.*?\*/", "", expr, flags=re.S)


# ---------------------------------------------------------------- validation


def load_json(path: Path, rep: Report):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        rep.error(path.as_posix(), "file is missing")
    except json.JSONDecodeError as e:
        rep.error(path.as_posix(), f"invalid JSON ({e})")
    return None


def validate_semantic_model(sm: Path, rep: Report) -> None:
    load_json(sm / "definition.pbism", rep)
    d = sm / "definition"
    if not (d / "model.tmdl").exists():
        if (sm / "model.bim").exists():
            rep.error(sm.as_posix(), "uses model.bim; save the model as TMDL "
                      "(Power BI Desktop > Options > Preview features > TMDL format)")
        else:
            rep.error(d.as_posix(), "model.tmdl is missing")
        return

    refs = parse_model_refs(d / "model.tmdl")
    tables: dict[str, Table] = {}
    for f in sorted((d / "tables").glob("*.tmdl")):
        t = parse_table(f, rep)
        if t is None:
            continue
        if t.name in tables:
            rep.error(f.as_posix(), f"duplicate table '{t.name}'")
        tables[t.name] = t

    for r in refs:
        if r not in tables:
            rep.error((d / "model.tmdl").as_posix(), f"ref table '{r}' has no tables/*.tmdl file")
    for name, t in tables.items():
        if refs and name not in refs:
            rep.warn(t.file, f"table '{name}' is not listed with 'ref table' in model.tmdl")

    # lineageTag uniqueness
    seen: dict[str, str] = {}
    for t in tables.values():
        objs = [("table", t.name, t.props)]
        objs += [("column", f"{t.name}[{c.name}]", c.props) for c in t.columns.values()]
        objs += [("measure", f"[{m.name}]", m.props) for m in t.measures.values()]
        for kind, label, props in objs:
            tag = props.get("lineageTag")
            if isinstance(tag, str):
                if tag in seen:
                    rep.error(t.file, f"lineageTag {tag} on {kind} {label} duplicates {seen[tag]}")
                seen[tag] = f"{kind} {label}"

    # measure names must be unique model-wide and not collide with column names in same table
    all_measures: dict[str, Measure] = {}
    for t in tables.values():
        for m in t.measures.values():
            if m.name in all_measures:
                rep.error(f"{m.file}:{m.line}", f"measure '{m.name}' also defined in "
                          f"{all_measures[m.name].file}")
            all_measures[m.name] = m
            if m.name in t.columns:
                rep.error(f"{m.file}:{m.line}", f"measure '{m.name}' has the same name as a column")

    # relationships
    rel_file = d / "relationships.tmdl"
    if rel_file.exists():
        for r in parse_relationships(rel_file):
            for end in ("fromColumn", "toColumn"):
                ref = r.get(end)
                where = f"{rel_file.as_posix()}:{r['line']}"
                if not ref:
                    rep.error(where, f"relationship {r['id']} has no {end}")
                    continue
                tn, cn = split_col_ref(ref)
                if tn not in tables:
                    rep.error(where, f"{end} table '{tn}' does not exist")
                elif cn not in tables[tn].columns:
                    rep.error(where, f"{end} column '{tn}[{cn}]' does not exist")

    # measure rules + DAX references
    for t in tables.values():
        for m in t.measures.values():
            where = f"{m.file}:{m.line}"
            if not m.expression.strip():
                rep.error(where, f"measure '{m.name}' has an empty expression")
            if not m.description:
                rep.error(where, f"measure '{m.name}' has no description (add a /// comment above it)")
            if "formatString" not in m.props and "formatStringDefinition" not in m.props:
                rep.error(where, f"measure '{m.name}' has no formatString")
            for qt, bt, obj in DAX_REF.findall(strip_dax_strings_comments(m.expression)):
                tbl = (qt.replace("''", "'") if qt else bt) or None
                if tbl:
                    if tbl not in tables:
                        rep.error(where, f"measure '{m.name}' references unknown table '{tbl}'")
                    elif obj not in tables[tbl].columns and obj not in tables[tbl].measures:
                        rep.error(where, f"measure '{m.name}' references unknown column '{tbl}[{obj}]'")
                elif obj not in all_measures and obj not in t.columns:
                    rep.error(where, f"measure '{m.name}' references unknown measure '[{obj}]'")

    # columns: warn on visible numeric columns that will auto-sum
    for t in tables.values():
        for c in t.columns.values():
            if c.props.get("dataType") in ("int64", "decimal", "double") \
                    and c.props.get("summarizeBy", "sum") != "none" and "isHidden" not in c.props:
                rep.warn(t.file, f"column '{t.name}[{c.name}]' is visible and summarizes by default; "
                         "set summarizeBy: none or hide it")


def validate_project(pbip: Path, rep: Report) -> None:
    data = load_json(pbip, rep)
    if data is None:
        return
    for art in data.get("artifacts", []):
        rpt = art.get("report", {}).get("path")
        if not rpt:
            continue
        rdir = pbip.parent / rpt
        if not rdir.is_dir():
            rep.error(pbip.as_posix(), f"report folder '{rpt}' does not exist")
            continue
        pbir = load_json(rdir / "definition.pbir", rep)
        if not (rdir / "report.json").exists() and not (rdir / "definition" / "report.json").exists():
            rep.error(rdir.as_posix(), "no report.json or definition/report.json found")
        elif (rdir / "report.json").exists():
            load_json(rdir / "report.json", rep)
        if pbir:
            by_path = pbir.get("datasetReference", {}).get("byPath", {}).get("path")
            if by_path:
                sm = (rdir / by_path).resolve()
                if not sm.is_dir():
                    rep.error((rdir / "definition.pbir").as_posix(),
                              f"semantic model '{by_path}' does not exist")


def validate_root(root: Path) -> Report:
    rep = Report()
    pbips = sorted(root.rglob("*.pbip"))
    models = sorted(p for p in root.rglob("*.SemanticModel") if p.is_dir())
    if not pbips and not models:
        rep.error(root.as_posix(), "no .pbip files or *.SemanticModel folders found")
    for p in pbips:
        validate_project(p, rep)
    for sm in models:
        validate_semantic_model(sm, rep)
    return rep


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    rep = validate_root(root)
    for line in rep.warnings + rep.errors:
        print(line)
    print(f"\n{len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
