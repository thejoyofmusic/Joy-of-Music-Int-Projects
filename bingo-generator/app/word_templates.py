"""Read bundled question lists and populate the printable bingo template."""

from __future__ import annotations

import os
import re
from typing import Any, BinaryIO

from docx import Document

from app.database import PROJECT_ROOT

RESOURCE_DIR = PROJECT_ROOT / "resources"

CONCERT_LIST_FILENAME = "input_bingo_questions.docx"
MCQ_LIST_FILENAME = "input_multiple_choice_Q&A.docx"
TEMPLATE_FILENAME = "input_reference_bingo_sheet.docx"
CONCERT_TITLE_SKIP = "Bingo quiz concerts"
EXPECTED_CLUES = 24
EXPECTED_MCQS = 20

GRID_LABELS = [
    f"{r}{c}" for r in "ABCDE" for c in range(1, 6) if not (r == "C" and c == 3)
]

_SHEET_TITLE_RE = re.compile(
    r"(Carnatic Bingo\s*\|\s*Bingo Sheet #)\d+", re.IGNORECASE
)
_CLUE_LABEL_RE = re.compile(r"^([A-E][1-5])\.\s*", re.IGNORECASE)

_OPTION_RE = re.compile(r"^[A-D]\.\s*(.+)$", re.IGNORECASE)
_ANSWER_RE = re.compile(r"^Answer:\s*([A-D])\s*$", re.IGNORECASE)


def get_template_path(root: str | None = None) -> str:
    bingo_root = root or os.environ.get("BINGO_ROOT", str(RESOURCE_DIR))
    path = os.environ.get(
        "BINGO_TEMPLATE_FILE", os.path.join(bingo_root, TEMPLATE_FILENAME)
    )
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Bingo template not found: {path}")
    return path


def _normalize_text(text: str) -> str:
    return text.replace("\xa0", " ").strip()


def parse_concert_clues(path: str) -> list[str]:
    doc = Document(path)
    clues: list[str] = []
    seen = set()
    for paragraph in doc.paragraphs:
        text = _normalize_text(paragraph.text)
        style = paragraph.style.name.casefold()
        if not text or style.startswith(("heading", "title", "subtitle")):
            continue
        if text.casefold() in {CONCERT_TITLE_SKIP.casefold(), "bingo questions"}:
            continue
        # Word numbering is stored separately; strip typed list markers as well.
        text = re.sub(r"^(?:[•●▪]\s*|\d+[.)]\s+)", "", text).strip()
        key = " ".join(text.casefold().split())
        if text and key not in seen:
            clues.append(text)
            seen.add(key)
    if len(clues) < EXPECTED_CLUES:
        raise ValueError(
            f"Expected at least {EXPECTED_CLUES} concert clues in {path}, found {len(clues)}"
        )
    return clues


def _parse_mcq_block(block: str) -> dict[str, Any]:
    lines = [_normalize_text(line) for line in block.split("\n") if _normalize_text(line)]
    if not lines:
        raise ValueError("Empty MCQ block")

    answer = None
    options: list[str] = []
    question_lines: list[str] = []

    for line in lines:
        m_ans = _ANSWER_RE.match(line)
        if m_ans:
            answer = m_ans.group(1).upper()
            continue
        m_opt = _OPTION_RE.match(line)
        if m_opt:
            options.append(m_opt.group(1).strip())
            continue
        if not options and answer is None:
            question_lines.append(line)

    question = " ".join(question_lines).strip()
    if not question or len(options) != 4 or answer not in "ABCD":
        raise ValueError(f"Invalid MCQ block: {block[:80]}...")
    return {"question": question, "options": options, "answer": answer}


def parse_mcqs(path: str) -> list[dict[str, Any]]:
    doc = Document(path)
    blocks: list[str] = []
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text or text.startswith("Bingo Sheet") or "Form" in text:
            continue
        blocks.append(text)

    mcqs = [_parse_mcq_block(b) for b in blocks]
    if len(mcqs) != EXPECTED_MCQS:
        raise ValueError(f"Expected {EXPECTED_MCQS} MCQs in {path}, found {len(mcqs)}")
    return mcqs


def _find_table(doc: Document, rows: int, cols: int):
    for table in doc.tables:
        if len(table.rows) == rows and len(table.columns) == cols:
            return table
    raise ValueError(f"Template missing {rows}x{cols} table")


def _cell_label(cell) -> str:
    text = _normalize_text(cell.text)
    m = _CLUE_LABEL_RE.match(text)
    if m:
        return m.group(1).upper()
    if cell.paragraphs[0].runs:
        run_text = _normalize_text(cell.paragraphs[0].runs[0].text)
        m = _CLUE_LABEL_RE.match(run_text)
        if m:
            return m.group(1).upper()
    raise ValueError(f"Could not parse grid label from clue cell: {text!r}")


def _set_run_text(run, text: str) -> None:
    run.text = text


def _update_sheet_titles(doc: Document, sheet_number: int) -> None:
    replacement = rf"\g<1>{sheet_number}"
    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            if "Bingo Sheet #" in run.text:
                run.text = _SHEET_TITLE_RE.sub(replacement, run.text)


def _clear_bingo_data_cells(grid_table) -> None:
    for ri in range(1, 6):
        for ci in range(1, 6):
            if ri == 3 and ci == 3:
                continue
            cell = grid_table.rows[ri].cells[ci]
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.text = ""


def _update_i_heard_table(doc: Document, clue_map: dict[str, str]) -> None:
    heard = _find_table(doc, 12, 2)
    for row in heard.rows:
        for cell in row.cells:
            label = _cell_label(cell)
            clue_text = clue_map[label]
            paragraph = cell.paragraphs[0]
            if len(paragraph.runs) >= 2:
                _set_run_text(paragraph.runs[0], f"{label}.  ")
                _set_run_text(paragraph.runs[1], clue_text)
            else:
                paragraph.clear()
                bold_run = paragraph.add_run(f"{label}.  ")
                bold_run.bold = True
                paragraph.add_run(clue_text)


def _update_mcq_cell(cell, mcq: dict[str, Any]) -> None:
    paragraphs = cell.paragraphs
    if len(paragraphs) < 5:
        raise ValueError(
            f"Template MCQ cell expected 5 paragraphs, found {len(paragraphs)}"
        )
    _set_run_text(paragraphs[0].runs[0], mcq["question"])
    for idx, opt in enumerate(mcq["options"]):
        letter = chr(65 + idx)
        _set_run_text(paragraphs[idx + 1].runs[0], f"  \u25a1  {letter})  {opt}")


def build_bingo_docx(
    sheet_number: int,
    clues: list[str],
    clue_order: list[int],
    mcq: dict[str, Any],
    output_path: str | BinaryIO,
    template_path: str,
) -> str | BinaryIO:
    """Fill template with dynamic sheet number, clues, and MCQ.

    ``output_path`` may be a filesystem path or a writable binary stream (the web
    backend streams the document without touching disk).
    """
    clue_map = {
        GRID_LABELS[i]: clues[clue_order[i]] for i in range(len(GRID_LABELS))
    }

    doc = Document(template_path)
    _update_sheet_titles(doc, sheet_number)
    _clear_bingo_data_cells(_find_table(doc, 6, 6))
    _update_i_heard_table(doc, clue_map)
    _update_mcq_cell(_find_table(doc, 1, 1).rows[0].cells[0], mcq)

    if isinstance(output_path, (str, os.PathLike)):
        os.makedirs(os.path.dirname(os.fspath(output_path)) or ".", exist_ok=True)
    doc.save(output_path)
    return output_path
