"""Stapel-Scan direkt vom Geraet ueber eSCL (AirScan).

BrainManager holt den Scan selbst ab. Es braucht dafuer weder eine Netzwerkfreigabe
noch Zugangsdaten am Drucker: Stapel in den Einzug legen, Scan hier ausloesen.
"""

from __future__ import annotations

import io
import time
from pathlib import Path

import httpx
from PIL import Image
from pypdf import PdfReader, PdfWriter

# Kompakt in einer Zeile und genau in dieser Reihenfolge: Der MFC-L2750DW ignoriert
# eingerueckte bzw. erweiterte Anfragen stillschweigend und scannt dann das Flachbett.
SETTINGS_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<scan:ScanSettings xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm" '
    'xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03">'
    "<pwg:Version>2.63</pwg:Version>"
    "<pwg:ScanRegions><pwg:ScanRegion>"
    "<pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>"
    "<pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset>"
    "<pwg:Width>2480</pwg:Width><pwg:Height>3508</pwg:Height>"
    "</pwg:ScanRegion></pwg:ScanRegions>"
    "<pwg:InputSource>Feeder</pwg:InputSource>"
    "<scan:ColorMode>{color}</scan:ColorMode>"
    "<pwg:DocumentFormat>image/jpeg</pwg:DocumentFormat>"
    "<scan:XResolution>{dpi}</scan:XResolution><scan:YResolution>{dpi}</scan:YResolution>"
    "<scan:Duplex>{duplex}</scan:Duplex>"
    "</scan:ScanSettings>")


class ScannerError(RuntimeError):
    pass


def to_pdf_pages(data: bytes, dpi: int, expect_gray: bool = False) -> list:
    """Das Geraet liefert je Seite ein JPEG (manche Geraete auch PDF). Beides wird zu PDF-Seiten."""
    if data[:4] != b"%PDF":
        image = Image.open(io.BytesIO(data))
        if expect_gray and image.mode != "L":
            raise ScannerError("Der Scanner hat die Einstellungen ignoriert (Farbbild trotz "
                               "Graustufen). Vermutlich wurde das Flachbett gescannt.")
        buffer = io.BytesIO()
        image.save(buffer, "PDF", resolution=dpi, quality=90)
        data = buffer.getvalue()
    return list(PdfReader(io.BytesIO(data)).pages)


class EsclScanner:
    def __init__(self, host: str, timeout: float = 180.0):
        self.base = f"http://{host}/eSCL"
        self._http = httpx.Client(timeout=timeout)

    def available(self) -> bool:
        try:
            return self._http.get(f"{self.base}/ScannerStatus", timeout=5.0).status_code == 200
        except httpx.HTTPError:
            return False

    def status(self) -> str:
        try:
            return self._http.get(f"{self.base}/ScannerStatus", timeout=5.0).text
        except httpx.HTTPError as exc:
            raise ScannerError(f"Scanner nicht erreichbar: {exc}") from exc

    def scan_stack(self, target: Path, *, duplex: bool = True, dpi: int = 300,
                   color: str = "Grayscale8") -> int:
        """Scannt alles im Einzug in EIN PDF. Gibt die Seitenzahl zurueck."""
        # Der MFC-L2750DW liefert trotz PDF-Wunsch JPEG je Seite; daher gleich JPEG anfordern.
        if "ScannerAdfLoaded" not in self.status():
            raise ScannerError("Im Einzug liegt kein Papier.")
        body = SETTINGS_XML.format(duplex=str(duplex).lower(), color=color, dpi=dpi)
        try:
            job = self._http.post(f"{self.base}/ScanJobs", content=body,
                                  headers={"Content-Type": "text/xml"})
        except httpx.HTTPError as exc:
            raise ScannerError(f"Scanner nicht erreichbar: {exc}") from exc
        if job.status_code == 409:
            raise ScannerError("Einzug ist leer oder das Geraet ist belegt.")
        if job.status_code != 201 or "Location" not in job.headers:
            raise ScannerError(f"Scanauftrag abgelehnt (HTTP {job.status_code}).")
        location = job.headers["Location"].rstrip("/")
        if location.startswith("/"):
            location = self.base.rsplit("/eSCL", 1)[0] + location

        writer = PdfWriter()
        waited = 0
        while True:
            reply = self._http.get(f"{location}/NextDocument")
            if reply.status_code == 200 and reply.content:
                for page in to_pdf_pages(reply.content, dpi, color == "Grayscale8"):
                    writer.add_page(page)
                waited = 0
            elif reply.status_code == 503 and waited < 60:  # Geraet arbeitet noch
                time.sleep(2)
                waited += 2
            else:  # 404: keine weiteren Seiten
                break
        if not writer.pages:
            raise ScannerError("Der Scan lieferte keine Seiten. Liegt Papier im Einzug?")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as handle:
            writer.write(handle)
        return len(writer.pages)
