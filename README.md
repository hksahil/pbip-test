# PBIP + TMDL with CI

A sample Power BI Project (`SalesDemo.pbip`) whose semantic model is saved as TMDL, with a GitHub Actions check that runs on every push and pull request.

```
SalesDemo.pbip                     # open this in Power BI Desktop
SalesDemo.Report/                  # report (definition.pbir + report.json)
SalesDemo.SemanticModel/
  definition.pbism
  definition/
    database.tmdl
    model.tmdl                     # model settings + ref table list
    relationships.tmdl
    tables/Sales.tmdl              # 4 measures, fact columns
    tables/Product.tmdl
    tables/Calendar.tmdl
tests/validate_pbip.py             # the validator (stdlib only)
tests/test_pbip.py                 # pytest: project passes, broken edits fail
.github/workflows/pbip-ci.yml      # runs both on every push
```

Data is inline M (`#table`, `List.Dates`), so the model refreshes with no external source.

## What the CI checks

The build fails if any of these is wrong:

- `.pbip`, `definition.pbir`, `definition.pbism` and `report.json` are valid JSON, and their paths point at folders that exist
- TMDL files are indented with tabs
- every `ref table` in `model.tmdl` has a `tables/<name>.tmdl` file
- no duplicate tables, columns, measures or `lineageTag`s
- relationships reference tables and columns that exist
- DAX references (`Table[Column]`, `[Measure]`) in measures resolve
- every measure has a description (`///` comment) and a `formatString`

Visible numeric columns that auto-summarize are reported as warnings only.

## Run locally

```bash
python tests/validate_pbip.py      # validate the project
pip install pytest && pytest -v tests
```

## Push to GitHub

```bash
gh repo create pbip-ci --public --source . --push
# or: git remote add origin https://github.com/<you>/pbip-ci.git && git push -u origin main
```

## Using your own model

Replace the `SalesDemo.*` files with your own PBIP. In Power BI Desktop, turn on **Options → Preview features → Store semantic model using TMDL format**, then **File → Save as → Power BI Project**. The validator finds every `*.pbip` and `*.SemanticModel` folder in the repo, so no config is needed. `test_pbip.py`'s negative tests edit the sample files, so delete or adapt them if you remove the sample.
