"""Die Oberflaeche besteht aus einem Geruest und je Bereich einer Datei. Fehlt eine oder steht sie
nicht im Geruest, bleibt im Browser eine Ansicht leer, ohne dass ein anderer Test es merkt."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "brainmanager" / "web"
PAGE = (WEB / "index.html").read_text(encoding="utf-8")
SCRIPTS = re.findall(r'<script src="/web/([^"]+)"></script>', PAGE)
STYLES = re.findall(r'<link rel="stylesheet" href="/web/([^"]+)">', PAGE)


def test_page_names_every_file_and_every_file_exists():
    on_disk = sorted(p.name for p in WEB.iterdir() if p.suffix in (".js", ".css"))
    assert sorted(SCRIPTS + STYLES) == on_disk
    assert len(set(SCRIPTS)) == len(SCRIPTS)


def test_files_have_names_the_service_hands_out():
    # api.web_file liefert nur Namen aus Kleinbuchstaben mit .js oder .css
    assert all(re.fullmatch(r"[a-z]+\.(js|css)", name) for name in SCRIPTS + STYLES)


def test_order_basis_first_start_last_chat_styles_after_app():
    assert SCRIPTS[0] == "basis.js" and SCRIPTS[-1] == "start.js"
    assert STYLES[0] == "app.css"   # die Grundlage zuerst; chat.css und notizen.css setzen darauf auf


def test_page_is_only_the_frame():
    assert "<style" not in PAGE
    assert not re.search(r"<script(?![^>]*\bsrc=)", PAGE)


def test_chat_lives_in_its_own_files():
    chat = (WEB / "chat.js").read_text(encoding="utf-8")
    for name in ("function composer(", "function chatBox(", "function openChat(", "function chatMax(", "function showOrderResult("):
        assert name in chat
        assert not any(name in p.read_text(encoding="utf-8") for p in WEB.glob("*.js") if p.name != "chat.js")
    rest = (WEB / "app.css").read_text(encoding="utf-8")
    rest = re.sub(r"/\*.*?\*/", "", rest, flags=re.S)
    assert not re.search(r"#chat-|\.chat\b", rest)
