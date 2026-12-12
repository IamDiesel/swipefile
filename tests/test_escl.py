import io

from PIL import Image
from pypdf import PdfWriter

from brainmanager.modules.briefe.escl import to_pdf_pages


def test_jpeg_page_becomes_pdf_page():
    buffer = io.BytesIO()
    Image.new("L", (2480, 3508), 255).save(buffer, "JPEG")
    pages = to_pdf_pages(buffer.getvalue(), 300)
    assert len(pages) == 1
    assert round(float(pages[0].mediabox.width)) == 595  # A4 bei 300 dpi


def test_pdf_passes_through():
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    assert len(to_pdf_pages(buffer.getvalue(), 300)) == 2
