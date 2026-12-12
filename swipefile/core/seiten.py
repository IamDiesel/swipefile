"""Eine Seite eines Briefs als Bild, damit ein Modell, das sehen kann, sie selbst anschaut: Formulare, Tabellen,
Ankreuzfelder, Stempel und Handschrift gehen in der Texterkennung oft verloren. Nur lokal; das Bild geht nie in die Cloud."""
from __future__ import annotations

import io

SIDE = 1280      # laengere Seite in Pixeln; so liest Qwen 4 ein A4-Schreiben in rund 15 s (gemessen 8.12.2026)
QUALITY = 85


def render(pdf: bytes, page: int, side: int = SIDE) -> tuple[bytes, int]:
    """Seite `page` (ab 1) als JPEG und die Zahl der Seiten. ValueError, wenn es die Seite nicht gibt."""
    import pypdfium2 as pdfium   # erst hier: nur wer Seiten ansieht, braucht den Renderer

    document = pdfium.PdfDocument(pdf)
    try:
        count = len(document)
        if not 1 <= page <= count:
            raise ValueError(f"Seite {page} gibt es nicht; das Schreiben hat {count} Seite{'n' if count != 1 else ''}.")
        sheet = document[page - 1]
        width, height = sheet.get_size()
        image = sheet.render(scale=side / max(width, height, 1)).to_pil().convert("RGB")
        out = io.BytesIO()
        image.save(out, "JPEG", quality=QUALITY)
        return out.getvalue(), count
    finally:
        document.close()
