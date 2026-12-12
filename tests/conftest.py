"""Die Unit-Tests sehen nichts von der Umgebung des echten Dienstes.

Im Container des Dienstes stehen dessen Einstellungen in der Umgebung (gesperrte Kategorien, Pfade, Schluessel). Ein Test,
der davon etwas erbt, faellt dort anders aus als auf einem leeren Rechner. Darum gilt fuer alle Tests dieselbe
Testumgebung wie fuer die Ablauftests (tests/hilfen/umgebung.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.hilfen import umgebung  # noqa: E402

umgebung.einrichten("unit")
