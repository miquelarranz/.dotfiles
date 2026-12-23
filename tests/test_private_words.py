"""This repo is public. Fails when a test or eval file holds a word from your private list.

The list is yours and never committed: one word per line in ~/.config/dotfiles/private-words.txt (or the file named
by PRIVATE_WORDS). Without a list (CI, a new machine) the test is skipped.
"""
import os
import pathlib
import pwd
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
# The real home from the password database: other tests point HOME at a throwaway folder.
LIST = pathlib.Path(os.environ.get("PRIVATE_WORDS") or
                    pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config/dotfiles/private-words.txt")


class PrivateWords(unittest.TestCase):
    def test_no_private_word_in_tests_or_evals(self):
        if not LIST.is_file():
            self.skipTest(f"no private list at {LIST}")
        words = [w.strip().lower() for w in LIST.read_text().splitlines() if w.strip() and not w.startswith("#")]
        found = [f"{f.relative_to(ROOT)}:{n}" for folder in ("evals", "tests") for f in (ROOT / folder).rglob("*")
                 if f.is_file() and f.suffix in (".py", ".md", ".json", ".txt")
                 for n, line in enumerate(f.read_text().splitlines(), 1) if any(w in line.lower() for w in words)]
        self.assertEqual(found, [], "private words found (file:line)")
