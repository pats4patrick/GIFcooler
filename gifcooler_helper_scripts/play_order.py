"""Shuffled play order: every GIF gets a turn before any repeats."""
import json
import logging
import random

from gifcooler_helper_scripts.paths import STATE_FILE

log = logging.getLogger("screen")


class PlayOrder:
    def __init__(self):
        self.bag = []
        self.known = set()
        self.last = None

    def load(self):
        try:
            data = json.loads(STATE_FILE.read_text())
            # the file is shared between accounts, so only keep plain names
            self.bag = [name for name in data.get("bag", []) if isinstance(name, str)]
            self.known = {name for name in data.get("known", []) if isinstance(name, str)}
            last = data.get("last")
            self.last = last if isinstance(last, str) else None
        except Exception:
            pass

    def save(self):
        try:
            STATE_FILE.write_text(json.dumps({"bag": self.bag, "known": sorted(self.known), "last": self.last}))
        except Exception as error:
            log.info("could not save order: %s", error)

    def played(self, name):
        if name in self.bag:
            self.bag.remove(name)
        # a new file shown right away must not be queued again by next()
        self.known.add(name)
        self.last = name

    def next(self, files):
        current = set(files)
        self.bag = [name for name in self.bag if name in current]
        if not self.bag:
            self.bag = random.sample(sorted(current), len(current))
            if len(self.bag) > 1 and self.bag[0] == self.last:
                self.bag.append(self.bag.pop(0))
        else:
            for name in current - self.known:
                self.bag.insert(random.randint(0, len(self.bag)), name)
        self.known = current
        if not self.bag:
            return None
        self.last = self.bag.pop(0)
        return self.last
