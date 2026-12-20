"""Small behavioral red/green fixtures for the shared documentation pipeline."""
import copy
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
import io
import json
import random
import re
import string
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import spec_docs as s

FIXTURES = Path(__file__).parent / "fixtures" / "miniature"
ACCEPTANCE = "docs/example/acceptance.md"
SETTINGS = "docs/example/settings.md"


def miniature():
    paths = {"docs/" + name: (FIXTURES / name).read_bytes() for name in ("ENTITIES.json", "DOCUMENTS.json")}
    paths.update({"docs/example/" + name: (FIXTURES / name).read_bytes() for name in ("acceptance.md", "settings.md")})
    corpus = s.load_corpus(s.Snapshot.from_mapping(paths, fixture=True))
    paths.update(s.generate_navigation(corpus))
    return paths


def corpus(paths):
    return s.load_corpus(s.Snapshot.from_mapping(paths, fixture=True))


def edit(paths, path, before, after):
    assert before in paths[path].decode(), before
    paths[path] = paths[path].decode().replace(before, after).encode()


def metadata(paths, path, mutate):
    value = json.loads(paths[path])
    mutate(value)
    paths[path] = s.canonical(value)


def refresh(paths):
    paths.update(s.generate_navigation(corpus(paths)))
    return corpus(paths)


class CorpusFixture:
    """Shared setup and assertions for independent test classes."""

    @classmethod
    def setUpClass(cls):
        cls.clean = miniature()

    def setUp(self):
        self.paths = self.clean.copy()
        self.started = time.monotonic()

    def tearDown(self):
        # Standard test output records fixture trigger, outcome and duration.
        print(f"fixture {self.id()}: completed in {time.monotonic() - self.started:.3f}s")

    def codes(self, paths=None, base=None):
        return {d.code for d in s.check(corpus(self.paths if paths is None else paths), base).errors}

    def red_green(self, code, repair=None):
        self.assertIn(code, self.codes(), "invalid fixture must fail")
        fixed = repair() if repair else self.clean
        self.assertTrue((result := s.check(corpus(fixed))).ok, result.errors)

    def context(self, assignment=None, paths=None):
        return s.select_context(corpus(paths or self.paths), assignment or {"version": 1, "sections": ["example-demo#acceptance"]})

    def context_error(self, code, assignment):
        with self.assertRaises(s.SpecDocsError) as caught:
            self.context(assignment)
        self.assertIn(code, {d.code for d in caught.exception.diagnostics.errors})
        self.assertGreater(self.context().size_bytes, 0)

    def codes_for(self, code):
        return [d for d in s.check(corpus(self.paths)).errors if d.code == code]

    def implementation(self, value):
        self.paths[ACCEPTANCE] = self.paths[ACCEPTANCE].replace(b'**Method:** analysis.', b'**Method:** test.')
        self.paths[ACCEPTANCE] += ('\n**Implementation:** ' + value + '\n').encode()
























def scan_every_pattern(corpus, text):
    """Reference recognizer: every phrase and symbol pattern scans the whole text."""
    matches = []
    for identity, entity in corpus.entities.items():
        for phrase in set([entity["title"], *entity["forms"]]):
            matches.extend((m.start(), m.end(), identity, phrase, False) for m in s.phrase_pattern(phrase).finditer(text))
        for symbol in entity["symbols"]:
            matches.extend((m.start(), m.end(), identity, symbol, True) for m in s.phrase_pattern(symbol, True).finditer(text))
    matches.sort(key=lambda m: (m[0], -(m[1] - m[0]), m[2]))
    occupied, output = [], []
    for match in matches:
        if not any(a <= match[0] and match[1] <= b and (a, b) != match[:2] for a, b in occupied):
            output.append(match)
            occupied.append(match[:2])
    return output


def case_equivalents():
    """Return each (ASCII letter or digit, other code point) pair that re.IGNORECASE matches."""
    others = "".join(chr(c) for c in range(0x80, 0x110000) if not 0xD800 <= c < 0xE000)
    return sorted({(a, m.group()) for a in string.ascii_letters + string.digits
                   for m in re.finditer(re.escape(a), others, re.I)})


def bare_corpus(entities):
    """Return a corpus holding only the given entities: identity -> (title, forms, symbols)."""
    corpus = s.Corpus(None, {}, s.Diagnostics())
    for identity, (title, forms, symbols) in entities.items():
        corpus.entities[identity] = dict(id=identity, title=title, forms=forms, symbols=symbols, rejected_forms=[])
    return corpus


