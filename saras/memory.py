"""
Long-term memory: facts SARAS should never forget (saved in data/memory.json).
"""
import json

from . import config

MAX_FACTS = 300


class Memory:
    def __init__(self, path=config.MEMORY_FILE):
        self.path = path
        try:
            self.facts = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.facts = []

    def all(self):
        return list(self.facts)

    def about(self, name):
        """Facts that mention this person's name."""
        n = name.strip().lower()
        return [f for f in self.facts if n and n in f.lower()]

    def add(self, fact):
        fact = fact.strip().strip(".")
        if not fact:
            return
        if any(f.lower() == fact.lower() for f in self.facts):
            return
        self.facts.append(fact)
        self.facts = self.facts[-MAX_FACTS:]
        self._save()
        print(f"[memory] Remembered: {fact}")

    def clear(self):
        self.facts = []
        self._save()

    def forget(self, text):
        """Remove facts containing `text`. Returns how many were removed."""
        t = text.strip().lower()
        if not t:
            return 0
        keep = [f for f in self.facts if t not in f.lower()]
        removed = len(self.facts) - len(keep)
        if removed:
            self.facts = keep
            self._save()
            print(f"[memory] Forgot {removed} fact(s) about: {text}")
        return removed

    def _save(self):
        # Write to a temp file first, so a power cut can't wipe the memory
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.facts, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
