#!/usr/bin/env python3
"""Validate Power BI TMDL models:
  * Measures have a description (/// comment) and a formatString
  * Tables, columns, and measures start with uppercase and avoid default names
"""
import re
import sys
from pathlib import Path

DEFAULT_NAME = re.compile(r"^(?:Table|Column|Measure|Query)\s*\d+$", re.I)
NAME_RE = re.compile(r"^(?:'((?:[^']|'')*)'|([^\s=:]+))")


def clean_name(raw: str) -> str:
    m = NAME_RE.match(raw.strip())
    return (m.group(1).replace("''", "'") if m.group(1) is not None else m.group(2)) if m else raw.strip()


def validate(target: Path) -> list[str]:
    errors = []
    files = [target] if target.is_file() else sorted(target.rglob("tables/*.tmdl"))

    for path in files:
        docs, cur_m, m_line, has_fmt = [], None, 0, False

        def check(kind: str, name: str, line: int):
            if name != name.strip():
                errors.append(f"ERROR {path.as_posix()}:{line}: {kind} '{name}' has whitespace")
            elif DEFAULT_NAME.match(name):
                errors.append(f"ERROR {path.as_posix()}:{line}: {kind} '{name}' uses default auto-generated name")
            elif not name or not name[0].isupper():
                errors.append(f"ERROR {path.as_posix()}:{line}: {kind} '{name}' must start with an uppercase letter")

        for i, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            s = line.strip()
            if not s or s.startswith("//"):
                if s.startswith("///"):
                    docs.append(s[3:].strip())
                continue

            indent = len(line) - len(line.lstrip())

            if indent == 0 and s.startswith("table "):
                check("table", clean_name(s[6:]), i)
            elif indent == 1 and s.startswith("column "):
                check("column", clean_name(s[7:]), i)
            elif indent == 1 and s.startswith("measure "):
                if cur_m and not has_fmt:
                    errors.append(f"ERROR {path.as_posix()}:{m_line}: measure '{cur_m}' has no formatString")
                cur_m, m_line, has_fmt = clean_name(s[8:]), i, False
                check("measure", cur_m, i)
                if not docs:
                    errors.append(f"ERROR {path.as_posix()}:{i}: measure '{cur_m}' has no description")
            elif cur_m and "formatString" in s:
                has_fmt = True

            docs.clear()

        if cur_m and not has_fmt:
            errors.append(f"ERROR {path.as_posix()}:{m_line}: measure '{cur_m}' has no formatString")

    return errors


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    errs = validate(target)
    for e in errs:
        print(e)
    print(f"\n{len(errs)} error(s)")
    sys.exit(1 if errs else 0)
