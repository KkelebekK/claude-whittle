"""state.json (written atomically) and log.md."""
import json
import os
import threading
import time
from pathlib import Path

_lock = threading.RLock()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with _lock:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Record:
    def __init__(self, run_dir, settings):
        self.root = Path(run_dir)
        self.path = self.root / "state.json"
        self.journal_path = self.root / "log.md"
        self.state = read_json(self.path) or {
            "name": self.root.name, "phase": "started", "stop_reason": None, "checkpoint": 0,
            "best": None, "losses_in_a_row": 0, "issues": [],
            "builder": {"session": None, "session_no": 0, "last_summary": ""},
            "judges": {}, "checkpoints": [],
        }
        self.state["settings"] = settings

    def save(self):
        with _lock:
            self.state["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
            write_json(self.path, self.state)

    def journal(self, message):
        with _lock:
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.journal_path, "a", encoding="utf-8") as f:
                f.write(f"- {time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
