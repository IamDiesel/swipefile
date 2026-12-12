import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("dienst")
import os, json
import uvicorn
from brainmanager import api
api.app.dependency_overrides[api.login] = lambda: "test"; api._prepare_all = lambda: None; api._mail_due = lambda: False
api.api_sicherung._backup_due = lambda: False
uvicorn.run(api.app, host="127.0.0.1", port=umgebung.PORT, log_level="warning")
