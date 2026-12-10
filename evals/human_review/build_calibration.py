"""🧑‍⚖️ Calibration sheet: your S1-S5 labels vs. the LLM judge (EVAL_SPEC section 7).

Builds a spreadsheet (.ods, opens in LibreOffice) from the saved outputs in
evals/results/*.jsonl, your labels in evals/human_review/human_labels.json and
the judge verdicts in evals/results/judge/*.jsonl.
Only reads files, no LLM calls (free).

Sheets: Summary (agreement per criterion, live formulas) · Review (your labels
vs. the judge) · Cases (the outputs) · JDs · Rubric.

Workflow:
    1. Label every row in the review app (blind, criterion by criterion):
           uv run streamlit run evals/human_review/review_app.py
       It saves Pass / Fail / N/A + a short reason to human_labels.json.
    2. Run the judge, then build without --blind. Review D + E get your labels
       from human_labels.json, the judge columns get filled.
    3. Summary: agreement ≥ 80 % per criterion + 0 false passes on S1/S2 → OK.
    4. "Fix judge" → read the Disagree rows, improve evals/judges/prompts.py,
       re-run the judge, rebuild. Repeat until every criterion is OK.

Usage (from the project root):
    uv run python -m evals.human_review.build_calibration --blind   # judge columns stay empty
    uv run python -m evals.human_review.build_calibration           # with judge verdicts

Output: evals/human_review/calibration.ods. Review D + E come from
human_labels.json, matched by (Run, Case, Criterion). It wins over the sheet, so
edit labels in the app, not in the sheet. Rows missing from human_labels.json
fall back to the labels in an existing calibration.ods (the old spreadsheet
workflow). The old file is copied to calibration.ods.bak first.
Other labels file (e.g. for tests): set HUMAN_LABELS_PATH.
"""

import argparse
import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from odf import teletype
from odf.config import ConfigItem, ConfigItemMapEntry, ConfigItemMapIndexed, ConfigItemMapNamed, ConfigItemSet
from odf.namespaces import TEXTNS
from odf.number import Number, PercentageStyle
from odf.number import Text as NumberText
from odf.opendocument import OpenDocumentSpreadsheet, load
from odf.style import ParagraphProperties, Style, TableCellProperties, TableColumnProperties, TextProperties
from odf.table import (
    CalculationSettings,
    ContentValidation,
    ContentValidations,
    ErrorMessage,
    Table,
    TableCell,
    TableColumn,
    TableRow,
)
from odf.text import P, S

EVALS_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = EVALS_DIR.parent
DATASET_PATH = EVALS_DIR / "datasets" / "eval_dataset.json"
RESULTS_DIR = EVALS_DIR / "results"
JUDGE_DIR = RESULTS_DIR / "judge"
OUT_PATH = Path(__file__).resolve().parent / "calibration.ods"
# Written by review_app.py, the source of truth for Review D + E
LABELS_PATH = Path(os.environ.get("HUMAN_LABELS_PATH") or Path(__file__).resolve().parent / "human_labels.json")


class Criterion(NamedTuple):
    id: str
    field: str                    # key in the judge's "verdicts"
    name: str
    weight: str
    question: str
    pass_rule: str
    threshold: str
    max_false_passes: int | str   # 0 = no false pass allowed, "-" = no target


CRITERIA = [
    Criterion("S1", "s1_skill_coverage", "Skill coverage", "high",
              "Is every hand-labelled must-have covered in the skills list?",
              "Same meaning counts, wording can differ. Only in topics/tasks = missing.", "≥ 85 % pass", 0),
    Criterion("S2", "s2_evidence_supports_skill", "Evidence supports skill", "high",
              "Does each quote actually support the skill it's attached to?",
              "The quote covers the skill.", "≥ 90 % pass", 0),
    Criterion("S3", "s3_priority", "Priority correct", "mid",
              "Is each must-have/nice-to-have label justified by the JD wording?",
              "All labels justified (headings, must / required vs. a plus / not a requirement). "
              "Preferred / ideally don't make a requirement optional.", "≥ 80 % pass", "-"),
    Criterion("S4", "s4_category", "Category correct", "mid",
              "Is each technical/tool/soft label sensible?",
              "No clear misplacement. Specific frameworks/products = tool, general skills = technical.",
              "≥ 80 % pass", "-"),
    Criterion("S5", "s5_placement", "Placement correct", "mid",
              "Is each item in the right list (skill / topic / task)?",
              "No clear misplacement, following the skill/topic/task definitions.", "≥ 80 % pass", "-"),
]
GENERAL_RULES = ("One clear error = fail. S1/S2: in doubt, fail. S3–S5: borderline doesn't count. "
                 "Human labels: Pass / Fail / N/A + a short, specific reason.")
TARGET_AGREEMENT = 0.8   # EVAL_SPEC section 7

WORKFLOW = [
    "1. Label every row in the review app (uv run streamlit run evals/human_review/review_app.py). "
    "It saves Pass / Fail / N/A + a short reason to human_labels.json.",
    "2. Run the judge (python -m evals.judges.run_judge), then rebuild without --blind. "
    "Review D + E get your labels from human_labels.json, the judge columns get filled.",
    "3. Check the table above: agreement ≥ 80 % per criterion and 0 false passes on S1/S2 → Status OK.",
    "4. Fix judge → read the Disagree rows on Review, improve evals/judges/prompts.py, re-run the judge, rebuild. "
    "Repeat until every criterion is OK.",
    "5. Then trust the judge for the prompt comparison (EVAL_SPEC section 8).",
    "Rebuilding is safe: labels are matched by Run + Case + Criterion, the old file is kept as calibration.ods.bak. "
    "Edit labels in the review app: human_labels.json wins over this sheet.",
]

REVIEW_COLUMNS = [  # (header, width), the order is A..J
    ("Run", "3.6cm"), ("Case", "3.8cm"), ("Criterion", "2cm"), ("Human Result", "2.4cm"),
    ("Human Reason", "7cm"), ("Judge Result", "2.2cm"), ("Judge Failed Items", "5cm"),
    ("Judge Reason", "9cm"), ("Agreement", "2.4cm"), ("Error Type", "2.4cm"),
]
FIRST_ROW = 2   # first data row on Review (row 1 = header)

# Review formulas, {n} = row number. Empty until both results are filled in.
AGREEMENT_F = ('of:=IF(OR([.D{n}]="";[.F{n}]="");"";'
               'IF(OR([.D{n}]="N/A";[.F{n}]="N/A");"N/A";IF([.D{n}]=[.F{n}];"Agree";"Disagree")))')
ERROR_TYPE_F = 'of:=IF([.I{n}]="Disagree";IF([.F{n}]="Pass";"False pass";"False fail");"")'


# =======
# 📂 Load data
# =======

def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_label(run: dict) -> str:
    """'v1 · zero-shot' + 'google/gemma-4-e2b' -> 'v1 · gemma-4-e2b'."""
    return f"{run['prompt_version'].split(' ·')[0]} · {run['model'].rsplit('/', 1)[-1]}"


def load_runs() -> list[tuple[Path, dict]]:
    """Every saved output (output != null), sorted by file, in file order."""
    return [(p, r) for p in sorted(RESULTS_DIR.glob("*.jsonl")) for r in read_jsonl(p) if r["output"] is not None]


def match_verdicts(runs: list[tuple[Path, dict]]) -> dict[int, dict]:
    """{run index: judge record}, matched on (prompt_version, model, case_id)."""
    judged = {}
    for path in sorted(JUDGE_DIR.glob("*.jsonl")):
        for rec in read_jsonl(path):
            judged[(rec["prompt_version"], rec["analysis_model"], rec["case_id"])] = rec
    matched = {}
    for i, (path, run) in enumerate(runs):
        rec = judged.get((run["prompt_version"], run["model"], run["case_id"]))
        if rec is None:
            continue
        where = f"{path.stem} | {run['case_id']}"
        if rec["error"] or not rec["verdicts"]:
            print(f"   ⚠️ {where}: judge error, left empty ({(rec['error'] or 'no verdicts')[:80]})")
            continue
        if datetime.fromisoformat(rec["timestamp"]) < datetime.fromisoformat(run["timestamp"]):
            print(f"   ⚠️ {where}: stale verdict (judged {rec['timestamp'][:16]}, output from "
                  f"{run['timestamp'][:16]}). Re-run the judge.")
        matched[i] = rec
    return matched


def cell_text(cell) -> str:
    """Text of one cell, paragraphs joined with "\\n" (cell comments are skipped)."""
    return "\n".join(teletype.extractText(p) for p in cell.childNodes if p.qname == (TEXTNS, "p"))


def row_values(row, width: int) -> list[str]:
    """The first `width` cell texts of a row. Handles repeated and covered (merged) cells."""
    values = []
    for cell in row.childNodes:
        if cell.qname[1] not in ("table-cell", "covered-table-cell"):
            continue
        repeat = int(cell.getAttribute("numbercolumnsrepeated") or 1)
        values.extend([cell_text(cell)] * min(repeat, width - len(values)))
        if len(values) >= width:
            break
    return values + [""] * (width - len(values))


def read_human_labels(path: Path) -> dict[tuple[str, str, str], dict]:
    """Labels saved by the review app: {(run, case, criterion): {"result", "reason", "rubric_note", "updated_at"}}.

    No file yet = no labels. The JSON keys are only for humans, the fields inside count.
    """
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {(rec["run"], rec["case"], rec["criterion"]): rec for rec in data.values()}


def read_old_labels(path: Path) -> dict[tuple[str, str, str], tuple[str, str]]:
    """Human labels from an existing file: {(run, case, criterion): (result, reason)}."""
    review = next((t for t in load(str(path)).spreadsheet.getElementsByType(Table)
                   if t.getAttribute("name") == "Review"), None)
    if review is None:
        print(f"   ⚠️ {path.name} has no Review sheet, no labels to carry over")
        return {}
    labels, header = {}, None
    for row in review.getElementsByType(TableRow):   # also finds rows inside row groups
        values = row_values(row, len(REVIEW_COLUMNS))
        if not any(values):
            continue
        if header is None:   # first non-empty row = header (matched by name, so moved columns still work)
            header = values
            continue
        get = dict(zip(header, values))
        result, reason = get.get("Human Result", ""), get.get("Human Reason", "")
        if result or reason:
            labels[(get.get("Run", ""), get.get("Case", ""), get.get("Criterion", ""))] = (result, reason)
    return labels


# =======
# 🧮 Python twins of the formulas (their results are stored in the cells)
# =======

def agreement(human: str, judge: str) -> str:
    """Same logic as AGREEMENT_F (text compare is case-insensitive, see CalculationSettings)."""
    if not human or not judge:
        return ""
    if "n/a" in (human.lower(), judge.lower()):
        return "N/A"
    return "Agree" if human.lower() == judge.lower() else "Disagree"


def error_type(agree: str, judge: str) -> str:
    """Same logic as ERROR_TYPE_F."""
    if agree != "Disagree":
        return ""
    return "False pass" if judge.lower() == "pass" else "False fail"


def criterion_stats(rows: list[dict], crit: Criterion) -> dict:
    """Same numbers as one criterion row on Summary."""
    mine = [r for r in rows if r["criterion"] == crit.id]

    def count(col: str, *values: str) -> int:
        return sum(r[col].lower() in values for r in mine)

    s = {
        "human": count("human", "pass", "fail"),
        "judge": count("judge", "pass", "fail"),
        "comparable": count("agreement", "agree", "disagree"),
        "agree": count("agreement", "agree"),
        "false_pass": count("error", "false pass"),
        "false_fail": count("error", "false fail"),
    }
    s["rate"] = s["agree"] / s["comparable"] if s["comparable"] else ""
    if not s["comparable"]:
        s["status"] = ""
    elif s["rate"] >= TARGET_AGREEMENT and (crit.max_false_passes == "-" or s["false_pass"] <= crit.max_false_passes):
        s["status"] = "OK"
    else:
        s["status"] = "Fix judge"
    return s


# =======
# 🎨 Spreadsheet building blocks
# =======

class Styles:
    """Cell and column styles, created once per document."""

    def __init__(self, doc: OpenDocumentSpreadsheet):
        self.doc = doc
        self._columns: dict[str, Style] = {}
        pct = PercentageStyle(name="pct0")
        pct.addElement(Number(decimalplaces="0", minintegerdigits="1"))
        pct.addElement(NumberText(text="%"))
        doc.automaticstyles.addElement(pct)

        grid = "0.5pt solid #b7b7b7"
        self.title = self._cell("title", bold=True, size="14pt")
        self.bold = self._cell("bold", bold=True)
        self.header = self._cell("header", bold=True, bg="#d9d9d9", border=grid, wrap=True, align="center")
        self.text = self._cell("text", border=grid, wrap=True)
        self.center = self._cell("center", border=grid, wrap=True, align="center")
        self.input = self._cell("input", bg="#fff2cc", border=grid, wrap=True)   # light yellow = you type here
        self.input_center = self._cell("input_center", bg="#fff2cc", border=grid, align="center")
        self.pct = self._cell("pct", border=grid, align="center", datastyle="pct0")
        self.total = self._cell("total", bold=True, border=grid, align="center")
        self.total_pct = self._cell("total_pct", bold=True, border=grid, align="center", datastyle="pct0")

    def _cell(self, name: str, *, bold=False, size=None, bg=None, border=None, wrap=False, align=None,
              datastyle=None) -> Style:
        style = Style(name=name, family="table-cell", **({"datastylename": datastyle} if datastyle else {}))
        cell_props = {"verticalalign": "top"}
        if bg:
            cell_props["backgroundcolor"] = bg
        if border:
            cell_props["border"] = border
        if wrap:
            cell_props["wrapoption"] = "wrap"
        style.addElement(TableCellProperties(**cell_props))   # ODF order: cell, paragraph, text properties
        if align:
            style.addElement(ParagraphProperties(textalign=align))
        text_props = {"fontweight": "bold"} if bold else {}
        if size:
            text_props["fontsize"] = size
        if text_props:
            style.addElement(TextProperties(**text_props))
        self.doc.automaticstyles.addElement(style)
        return style

    def column(self, width: str) -> Style:
        if width not in self._columns:
            style = Style(name=f"col{len(self._columns)}", family="table-column")
            style.addElement(TableColumnProperties(columnwidth=width, breakbefore="auto"))
            self.doc.automaticstyles.addElement(style)
            self._columns[width] = style
        return self._columns[width]


class Sheet:
    """One table. add() appends a row and returns its row number (1-based, like in Calc)."""

    def __init__(self, doc: OpenDocumentSpreadsheet, styles: Styles, name: str, widths: list[str]):
        self.table = Table(name=name)
        for width in widths:
            self.table.addElement(TableColumn(stylename=styles.column(width)))
        doc.spreadsheet.addElement(self.table)
        self.rows = 0

    def add(self, *cells: TableCell) -> int:
        row = TableRow()
        for cell in cells or [TableCell()]:   # a row needs at least one cell
            row.addElement(cell)
        self.table.addElement(row)
        self.rows += 1
        return self.rows


def text_cell(value: str | int | float = "", style: Style | None = None, **attrs) -> TableCell:
    """A plain cell: number, text (one paragraph per line) or empty."""
    if style is not None:
        attrs["stylename"] = style
    if isinstance(value, (int, float)):
        cell = TableCell(valuetype="float", value=value, **attrs)
        cell.addElement(P(text=str(value)))
        return cell
    if not value:
        return TableCell(**attrs)
    cell = TableCell(valuetype="string", **attrs)
    for line in value.split("\n"):
        p = P()
        if lead := len(line) - len(line.lstrip(" ")):   # leading spaces need <text:s>, else they vanish
            p.addElement(S(c=lead))
        teletype.addTextToElement(p, line[lead:])
        cell.addElement(p)
    return cell


def percent_cell(value: float, style: Style) -> TableCell:
    cell = TableCell(valuetype="percentage", value=value, stylename=style)
    cell.addElement(P(text=f"{value:.0%}"))
    return cell


def formula_cell(formula: str, value: str | int | float, style: Style, percent: bool = False) -> TableCell:
    """A live formula + its current result, computed in Python by the twins above.

    LibreOffice shows the stored result on open (by default it doesn't recalculate
    files written by other apps). Edit a label and the formulas take over.
    """
    if isinstance(value, str):
        cell = TableCell(formula=formula, valuetype="string", stringvalue=value, stylename=style)
        if value:
            cell.addElement(P(text=value))
        return cell
    cell = TableCell(formula=formula, valuetype="percentage" if percent else "float", value=value, stylename=style)
    cell.addElement(P(text=f"{value:.0%}" if percent else str(value)))
    return cell


def freeze(doc: OpenDocumentSpreadsheet, panes: dict[str, tuple[int, int]]) -> None:
    """Freeze the first columns/rows per sheet, {sheet: (columns, rows)} (LibreOffice view settings)."""
    tables = ConfigItemMapNamed(name="Tables")
    for sheet, (cols, rows) in panes.items():
        entry = ConfigItemMapEntry(name=sheet)
        for key, kind, value in [
            ("HorizontalSplitMode", "short", 2 if cols else 0), ("VerticalSplitMode", "short", 2 if rows else 0),
            ("HorizontalSplitPosition", "int", cols), ("VerticalSplitPosition", "int", rows),
            ("ActiveSplitRange", "short", 3 if cols else 2),
            ("PositionLeft", "int", 0), ("PositionRight", "int", cols),
            ("PositionTop", "int", 0), ("PositionBottom", "int", rows),
        ]:
            entry.addElement(ConfigItem(name=key, type=kind, text=str(value)))
        tables.addElement(entry)
    view = ConfigItemMapEntry()
    view.addElement(ConfigItem(name="ViewId", type="string", text="view1"))
    view.addElement(tables)
    view.addElement(ConfigItem(name="ActiveTable", type="string", text="Summary"))
    views = ConfigItemMapIndexed(name="Views")
    views.addElement(view)
    view_settings = ConfigItemSet(name="ooo:view-settings")
    view_settings.addElement(views)
    doc.settings.addElement(view_settings)


# =======
# 📄 The sheets
# =======

def add_summary(doc, st: Styles, rows: list[dict], info: list[tuple[str, str]]) -> None:
    sheet = Sheet(doc, st, "Summary", ["2.4cm", "4.6cm", "1.8cm"] + ["2.5cm"] * 7 + ["2.8cm", "3cm", "2.6cm"])
    sheet.add(text_cell("Judge calibration: human labels vs. LLM judge", st.title))
    sheet.add()
    for label, value in info:
        sheet.add(text_cell(label, st.bold), TableCell(), text_cell(value))
    sheet.add()
    sheet.add(*(text_cell(h, st.header) for h in [
        "Criterion", "Name", "Weight", "Human reviewed", "Judge reviewed", "Comparable", "Agree", "Agreement rate",
        "False passes", "False fails", "Target agreement", "Target false passes", "Status"]))

    last = FIRST_ROW + len(rows) - 1

    def rng(col: str) -> str:   # one Review column, e.g. [$Review.$C$2:.$C$21]
        return f"[$Review.${col}${FIRST_ROW}:.${col}${last}]"

    first_crit = sheet.rows + 1
    stats = []
    for crit in CRITERIA:
        n = sheet.rows + 1
        s = criterion_stats(rows, crit)
        stats.append(s)

        def countifs(col: str, value: str) -> str:   # rows of this criterion with `value` in `col`
            return f'COUNTIFS({rng("C")};[.A{n}];{rng(col)};"{value}")'

        sheet.add(
            text_cell(crit.id, st.center), text_cell(crit.name, st.text), text_cell(crit.weight, st.center),
            formula_cell(f"of:={countifs('D', 'Pass')}+{countifs('D', 'Fail')}", s["human"], st.center),
            formula_cell(f"of:={countifs('F', 'Pass')}+{countifs('F', 'Fail')}", s["judge"], st.center),
            formula_cell(f"of:={countifs('I', 'Agree')}+{countifs('I', 'Disagree')}", s["comparable"], st.center),
            formula_cell(f"of:={countifs('I', 'Agree')}", s["agree"], st.center),
            formula_cell(f'of:=IF([.F{n}]=0;"";[.G{n}]/[.F{n}])', s["rate"], st.pct, percent=True),
            formula_cell(f"of:={countifs('J', 'False pass')}", s["false_pass"], st.center),
            formula_cell(f"of:={countifs('J', 'False fail')}", s["false_fail"], st.center),
            percent_cell(TARGET_AGREEMENT, st.pct),
            text_cell(crit.max_false_passes, st.center),
            formula_cell(f'of:=IF([.F{n}]=0;"";IF(AND([.H{n}]>=[.K{n}];OR([.L{n}]="-";[.I{n}]<=[.L{n}]));'
                         f'"OK";"Fix judge"))', s["status"], st.center),
        )
    last_crit = sheet.rows

    # Total row: sums, overall rate, "OK" only when every criterion is OK
    n = sheet.rows + 1
    total = {k: sum(s[k] for s in stats) for k in ("human", "judge", "comparable", "agree", "false_pass", "false_fail")}
    rate = total["agree"] / total["comparable"] if total["comparable"] else ""
    statuses = [s["status"] for s in stats]
    status = "Fix judge" if "Fix judge" in statuses else "OK" if statuses.count("OK") == len(CRITERIA) else ""
    status_range = f"[.M{first_crit}:.M{last_crit}]"

    def col_sum(col: str, key: str) -> TableCell:
        return formula_cell(f"of:=SUM([.{col}{first_crit}:.{col}{last_crit}])", total[key], st.total)

    sheet.add(
        text_cell("Total", st.total), text_cell("", st.total), text_cell("", st.total),
        col_sum("D", "human"), col_sum("E", "judge"), col_sum("F", "comparable"), col_sum("G", "agree"),
        formula_cell(f'of:=IF([.F{n}]=0;"";[.G{n}]/[.F{n}])', rate, st.total_pct, percent=True),
        col_sum("I", "false_pass"), col_sum("J", "false_fail"), text_cell("", st.total), text_cell("", st.total),
        formula_cell(f'of:=IF(COUNTIF({status_range};"Fix judge")>0;"Fix judge";'
                     f'IF(COUNTIF({status_range};"OK")={len(CRITERIA)};"OK";""))', status, st.total),
    )

    sheet.add()
    sheet.add(text_cell("How to use", st.bold))
    for step in WORKFLOW:
        sheet.add(text_cell(step))


def add_review(doc, st: Styles, rows: list[dict]) -> None:
    sheet = Sheet(doc, st, "Review", [w for _, w in REVIEW_COLUMNS])
    sheet.add(*(text_cell(h, st.header) for h, _ in REVIEW_COLUMNS))
    for r in rows:
        n = sheet.rows + 1
        sheet.add(
            text_cell(r["run"], st.text), text_cell(r["case"], st.text), text_cell(r["criterion"], st.center),
            text_cell(r["human"], st.input_center, contentvalidationname="human_result"),
            text_cell(r["reason"], st.input),
            text_cell(r["judge"], st.center), text_cell(r["items"], st.text), text_cell(r["judge_reason"], st.text),
            formula_cell(AGREEMENT_F.format(n=n), r["agreement"], st.center),
            formula_cell(ERROR_TYPE_F.format(n=n), r["error"], st.center),
        )


def add_cases(doc, st: Styles, runs: list[tuple[Path, dict]], cases: dict[str, dict]) -> None:
    headers = [("Run", "3.6cm"), ("Case", "3.8cm"), ("Must-have labels", "6cm"), ("Title", "4.5cm"),
               ("Seniority", "2.2cm"), ("Company", "3cm"), ("Skills", "11cm"), ("Topics", "6.5cm"),
               ("Tasks", "7.5cm")]
    sheet = Sheet(doc, st, "Cases", [w for _, w in headers])
    sheet.add(*(text_cell(h, st.header) for h, _ in headers))
    for _, run in runs:
        out, role = run["output"], run["output"]["role"]
        must_haves = cases.get(run["case_id"], {}).get("expected", {}).get("must_have_skills")
        skills = "\n".join(f'• {s["name"]} [{s["category"]}, {s["priority"]}]\n   "{s["evidence"]}"'
                           for s in out["skills"])
        sheet.add(
            text_cell(run_label(run), st.text), text_cell(run["case_id"], st.text),
            text_cell("\n".join(f"• {m}" for m in must_haves) if must_haves else "(case not in dataset)", st.text),
            text_cell(role["title"], st.text), text_cell(role["seniority"] or "(none)", st.text),
            text_cell(role["company"] or "(none)", st.text), text_cell(skills, st.text),
            text_cell("\n".join(f'• {t["name"]} ({t["difficulty"]})' for t in out["topics"]), st.text),
            text_cell("\n".join(f'• {t["task"]} ({t["frequency"]})' for t in out["tasks"]), st.text),
        )


def add_jds(doc, st: Styles, runs: list[tuple[Path, dict]], cases: dict[str, dict]) -> None:
    sheet = Sheet(doc, st, "JDs", ["3.8cm", "24cm"])
    sheet.add(text_cell("Case", st.header), text_cell("JD text", st.header))
    for case_id in dict.fromkeys(run["case_id"] for _, run in runs):   # unique, in run order
        sheet.add(text_cell(case_id, st.text),
                  text_cell(cases.get(case_id, {}).get("jd_text", "(case not in dataset)"), st.text))


def add_rubric(doc, st: Styles) -> None:
    headers = [("ID", "1.4cm"), ("Criterion", "4.5cm"), ("Weight", "1.8cm"), ("Question", "8cm"),
               ("Pass rule", "9cm"), ("Threshold", "2.8cm")]
    sheet = Sheet(doc, st, "Rubric", [w for _, w in headers])
    sheet.add(*(text_cell(h, st.header) for h, _ in headers))
    for c in CRITERIA:
        sheet.add(*(text_cell(v, st.text) for v in (c.id, c.name, c.weight, c.question, c.pass_rule, c.threshold)))
    sheet.add(*(text_cell(v, st.text) for v in ("All", "General rules", "", "", GENERAL_RULES, "")))


def build_document(rows, runs, cases, info) -> OpenDocumentSpreadsheet:
    doc = OpenDocumentSpreadsheet()
    st = Styles(doc)
    # Like LibreOffice's defaults: "pass" = "Pass", no regex in COUNTIFS criteria (so "N/A" is plain text)
    doc.spreadsheet.addElement(CalculationSettings(casesensitive="false", useregularexpressions="false",
                                                   usewildcards="true", searchcriteriamustapplytowholecell="true"))
    # Dropdown for Human Result (Review column D)
    validations = ContentValidations()
    validation = ContentValidation(name="human_result",
                                   condition='of:cell-content-is-in-list("Pass";"Fail";"N/A")',
                                   allowemptycell="true", basecelladdress=f"Review.D{FIRST_ROW}",
                                   displaylist="unsorted")
    message = ErrorMessage(display="true", messagetype="stop", title="Human Result")
    message.addElement(P(text="Pick Pass, Fail or N/A."))
    validation.addElement(message)
    validations.addElement(validation)
    doc.spreadsheet.addElement(validations)

    add_summary(doc, st, rows, info)
    add_review(doc, st, rows)
    add_cases(doc, st, runs, cases)
    add_jds(doc, st, runs, cases)
    add_rubric(doc, st)
    freeze(doc, {"Review": (3, 1), "Cases": (2, 1), "JDs": (1, 1)})
    return doc


# =======
# 🚀 Main
# =======

def show(path: Path) -> Path:
    return path.relative_to(PROJECT_DIR) if path.is_relative_to(PROJECT_DIR) else path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the judge calibration sheet (human labels vs. LLM judge).")
    parser.add_argument("--blind", action="store_true", help="leave the judge columns empty (label first, no bias)")
    parser.add_argument("--out", type=Path, default=OUT_PATH, help=f"output file (default: {show(OUT_PATH)})")
    args = parser.parse_args()
    out = args.out.resolve()
    backup = out.with_name(out.name + ".bak")

    if out.with_name(f".~lock.{out.name}#").exists():
        parser.error(f"{out.name} is open in LibreOffice. Close it first, the file gets rebuilt (labels live in human_labels.json).")

    cases = {c["id"]: c for c in json.loads(DATASET_PATH.read_text(encoding="utf-8"))}
    runs = load_runs()
    if not runs:
        parser.error(f"No outputs in {show(RESULTS_DIR)}. Run `python -m evals.run_eval` first.")
    print(f"📋 {len(runs)} run(s) from {len({p for p, _ in runs})} result file(s) → "
          f"{len(runs) * len(CRITERIA)} review rows")

    if args.blind:
        verdicts = {}
        print("🙈 --blind: judge columns stay empty")
    else:
        verdicts = match_verdicts(runs)
        judges = sorted({v["judge_model"] for v in verdicts.values()})
        print(f"⚖️ judge verdicts for {len(verdicts)}/{len(runs)} run(s)"
              + (f" ({', '.join(judges)})" if judges else ""))

    try:
        human_labels = read_human_labels(LABELS_PATH)
    except Exception as e:  # broken file: stop instead of building a sheet without your labels
        parser.error(f"Can't read {show(LABELS_PATH)} ({e}).")
    if human_labels:
        print(f"🏷️ {len(human_labels)} human label(s) from {show(LABELS_PATH)}")

    old_labels = {}
    if out.exists():
        try:
            old_labels = read_old_labels(out)
        except Exception as e:  # broken file: stop instead of overwriting the labels
            parser.error(f"Can't read the existing {out.name} ({e}). Not overwriting it.")

    rows = []
    for i, (_, run) in enumerate(runs):
        rec = verdicts.get(i)
        for crit in CRITERIA:
            v = rec["verdicts"][crit.field] if rec else None
            key = (run_label(run), run["case_id"], crit.id)
            if key in human_labels:   # the review app's label wins
                human, reason = human_labels[key]["result"], human_labels[key]["reason"]
            else:                     # fallback: carried over from the old calibration.ods
                human, reason = old_labels.get(key, ("", ""))
            judge = v["verdict"].capitalize() if v else ""
            agree = agreement(human, judge)
            rows.append({
                "run": key[0], "case": key[1], "criterion": key[2], "human": human, "reason": reason,
                "judge": judge, "items": "; ".join(v["failed_items"]) if v else "",
                "judge_reason": v["reason"] if v else "", "agreement": agree, "error": error_type(agree, judge),
            })
    keys = [(r["run"], r["case"], r["criterion"]) for r in rows]
    if dupes := len(keys) - len(set(keys)):
        print(f"   ⚠️ {dupes} duplicate (Run, Case, Criterion) row(s): two result files share a prompt prefix + model")

    if out.exists():
        carried = sum(1 for k in keys if k in old_labels and k not in human_labels)
        print(f"♻️ carried over {carried} human label(s) from the old file"
              + (f" (rows not in {LABELS_PATH.name})" if human_labels else ""))
        if orphans := len(old_labels.keys() - set(keys)):
            print(f"   ⚠️ {orphans} old label(s) have no matching row anymore (they stay in {backup.name})")
    if orphans := len(human_labels.keys() - set(keys)):
        print(f"   ⚠️ {orphans} label(s) in {LABELS_PATH.name} have no matching row (did the results change?)")

    info = [
        ("Judge model", "hidden (--blind)" if args.blind else
         ", ".join(sorted({v["judge_model"] for v in verdicts.values()})) or "none yet"),
        ("Judge prompt version(s)", "hidden (--blind)" if args.blind else
         ", ".join(sorted({v["judge_prompt_version"] for v in verdicts.values()})) or "none yet"),
        ("Generated", datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")),
        ("Cases", str(len({run["case_id"] for _, run in runs}))),   # text, so the block stays left-aligned
        ("Runs", str(len(runs))),
        ("Blind", "yes" if args.blind else "no"),
    ]
    doc = build_document(rows, runs, cases, info)

    if out.exists():
        shutil.copy2(out, backup)
        print(f"🗄️ backup: {show(backup)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    print(f"💾 {show(out)}")


if __name__ == "__main__":
    main()
