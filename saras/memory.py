"""
Long-term memory: facts SARAS should never forget (saved in data/memory.json).
"""
import json

from . import config

MAX_FACTS = 50


class Memory:
    def __init__(self, path=config.MEMORY_FILE):
        self.path = path
        try:
            self.facts = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.facts = []

    def all(self):
        return list(self.facts)

    def add(self, fact):
        fact = fact.strip()
        if not fact or fact in self.facts:
            return
        self.facts.append(fact)
        self.facts = self.facts[-MAX_FACTS:]
        self._save()
        print(f"[memory] Remembered: {fact}")

    def clear(self):
        self.facts = []
        self._save()

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.facts, ensure_ascii=False, indent=2), encoding="utf-8")
