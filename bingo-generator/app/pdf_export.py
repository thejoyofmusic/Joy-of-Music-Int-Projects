"""Printable bingo PDFs, rendered in memory without answer keys."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter as LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

from app.models import GRID_POSITIONS


def render_sheets_pdf(records) -> bytes:
    """Render one or more (sheet, 24 clue texts, MCQ dict) records."""
    output = BytesIO()
    styles = getSampleStyleSheet()
    title = ParagraphStyle("SheetTitle", parent=styles["Heading1"], fontSize=18, leading=22,
                           textColor=colors.HexColor("#243b53"), spaceAfter=7)
    small = ParagraphStyle("SheetSmall", parent=styles["Normal"], fontSize=9, leading=13)
    cell_style = ParagraphStyle("Clue", fontName="Helvetica", fontSize=9, leading=11,
                                alignment=TA_CENTER, textColor=colors.HexColor("#243b53"))
    coord = ParagraphStyle("Coordinate", parent=cell_style, fontSize=8, leading=10,
                           fontName="Helvetica-Bold")
    story = []
    for index, (sheet, clues, mcq) in enumerate(records):
        if index:
            story.append(PageBreak())
        if len(clues) != 24 or any(not clue for clue in clues):
            raise ValueError("A printable sheet needs all 24 clues.")
        story.extend([
            Paragraph("Carnatic Bingo", title),
            Paragraph(f"<b>{escape(sheet.student_name)}</b> | Sheet {escape(sheet.sheet_id)}", small),
            Spacer(1, 6),
            Paragraph("Mark a tile when you hear its clue. Answer the question to unlock C3.", small),
            Spacer(1, 12),
        ])
        by_position = dict(zip(GRID_POSITIONS, clues))
        overflow = []
        data = [[""] + [str(i) for i in range(1, 6)]]
        for row in "ABCDE":
            cells = [row]
            for column in range(1, 6):
                position = f"{row}{column}"
                if position == "C3":
                    cells.append([Paragraph("C3", coord), Spacer(1, 14), Paragraph("<b>FREE</b>", cell_style)])
                    continue
                text = escape(by_position[position]).replace("\n", "<br/>")
                paragraph = Paragraph(text, cell_style)
                if paragraph.wrap(82, 1000)[1] > 70:
                    smaller = ParagraphStyle("SmallerClue", parent=cell_style, fontSize=8, leading=9.5)
                    paragraph = Paragraph(text, smaller)
                if paragraph.wrap(82, 1000)[1] > 70:
                    overflow.append((position, by_position[position]))
                    paragraph = Paragraph("See the full clue on the following pages.", cell_style)
                cells.append([Paragraph(position, coord), Spacer(1, 6), paragraph])
            data.append(cells)
        board = Table(data, colWidths=[20] + [96] * 5, rowHeights=[18] + [96] * 5)
        board.setStyle(TableStyle([
            ("BACKGROUND", (1, 1), (-1, -1), colors.HexColor("#edf5fc")),
            ("BACKGROUND", (3, 3), (3, 3), colors.HexColor("#fff1a8")),
            ("BOX", (1, 1), (-1, -1), 1, colors.HexColor("#526b82")),
            ("INNERGRID", (1, 1), (-1, -1), .5, colors.HexColor("#a8bacb")),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
            ("LEFTPADDING", (1, 1), (-1, -1), 7),
            ("RIGHTPADDING", (1, 1), (-1, -1), 7),
        ]))
        story.extend([board, Spacer(1, 12), Paragraph("C3 - Multiple-choice question", styles["Heading3"]),
                      Paragraph(escape(str(mcq["question"])), small), Spacer(1, 5)])
        for letter, option in zip("ABCD", mcq["options"]):
            story.append(Paragraph(f"<b>{letter}.</b> {escape(str(option))}", small))
        if overflow:
            story.extend([PageBreak(), Paragraph(f"Full clues | {escape(sheet.sheet_id)}", title)])
            for position, text in overflow:
                story.extend([Paragraph(f"<b>{position}</b> - {escape(text)}", small), Spacer(1, 10)])

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#627d98"))
        canvas.drawString(36, 22, "Carnatic Bingo")
        canvas.drawRightString(576, 22, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(output, pagesize=LETTER, rightMargin=36, leftMargin=36,
                      topMargin=30, bottomMargin=36, title="Carnatic Bingo sheets",
                      author="Carnatic Bingo").build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
