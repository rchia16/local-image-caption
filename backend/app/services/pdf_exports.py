import io
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

from app.services.events import ReviewIssue

FONT_NAME = "EvidenceText"
FONT_PATH = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH)))
BODY = ParagraphStyle("EvidenceCaption", fontName=FONT_NAME, fontSize=11, leading=15)


def document(pairs) -> bytes:
    output = io.BytesIO()
    width, height = A4
    margin = 48
    content_width = width - 2 * margin
    pdf = Canvas(output, pagesize=A4, pageCompression=1)
    pdf.setTitle("Photographic evidence")
    ink = colors.HexColor("#1c3135")
    supported = pdfmetrics.getFont(FONT_NAME).face.charWidths
    for index, pair in enumerate(pairs, 1):
        approved_caption = " ".join(pair["caption"].split())
        if any(ord(char) not in supported for char in approved_caption):
            raise ReviewIssue("pdf_unsupported_caption_characters", 422)
        caption = Paragraph(escape(approved_caption), BODY)
        _, caption_height = caption.wrap(content_width, height)
        date_label = "Capture date unknown"
        if pair["capture_date"]:
            captured = date.fromisoformat(pair["capture_date"])
            date_label = f"{captured.day} {captured:%B %Y}"
        pdf.setFillColor(ink)
        pdf.setFont("Helvetica-Bold", 16)
        pdf.drawString(margin, height - margin, "Photographic evidence")
        pdf.setFont("Helvetica", 11)
        pdf.drawString(margin, height - margin - 25, date_label)
        image = ImageReader(io.BytesIO(pair["thumbnail"]))
        image_width, image_height = image.getSize()
        image_top = height - margin - 48
        max_image_height = image_top - margin - 24 - caption_height
        if max_image_height <= 0:
            raise ReviewIssue("pdf_caption_too_long", 422)
        factor = min(content_width / image_width, max_image_height / image_height)
        display_width, display_height = image_width * factor, image_height * factor
        image_bottom = image_top - display_height
        pdf.drawImage(image, (width - display_width) / 2, image_bottom, display_width, display_height)
        caption.drawOn(pdf, margin, image_bottom - 16 - caption_height)
        pdf.setFillColor(ink)
        pdf.setFont("Helvetica", 9)
        pdf.drawRightString(width - margin, 28, f"{index} / {len(pairs)}")
        pdf.showPage()
    pdf.save()
    return output.getvalue()
