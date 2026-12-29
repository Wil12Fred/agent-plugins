"""What of an answer is read aloud, in which language, in what parts, and how its sound is kept."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from sessions_api import speech

FAKE = Path(__file__).resolve().parent / "fake_agent_sessions.py"
VOICE = (sys.executable, str(FAKE), "speak")


class WordsCase(unittest.TestCase):
    def test_code_links_and_marks_are_not_read_and_the_words_are(self) -> None:
        """Rule: a reader hears the words of an answer: code is not read, a link is read by its
        words, an address and the marks of its formatting not at all."""
        said = speech.paragraphs(
            "## Done\n\n**Fixed** the [link](https://x.test/a) in `plan.md`:\n\n"
            "```python\nprint('no')\n```\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
            "See https://x.test/b now."
        )
        self.assertEqual(
            said,
            ["Done.", "Fixed the link in plan.md:", "one.", "two.", "a, b.", "1, 2.", "See now."],
        )

    def test_a_formula_is_read_in_words_and_code_as_written(self) -> None:
        """Rule: a formula is heard in words, in a code span or in the prose, in the part's own
        language; a code span that is not wholly one formula (a call, a path, a flag, a commit)
        is heard as written, and ``|x|`` is not a table. Before, ``O(n)`` was read letter by
        letter and ``|x|`` cut the sentence as a table's row."""
        self.assertEqual(
            speech.parts("The lookup is `O(n log n)` and the loop `x^2 + 1`.", "en"),
            [("The lookup is big O of n log n and the loop x squared plus 1.", "en")],
        )
        self.assertEqual(
            speech.parts("La suma es `a_1 + a_2` y el costo O(1).", "es"),
            [("La suma es a subíndice 1 más a subíndice 2 y el costo O grande de 1.", "es")],
        )
        self.assertEqual(
            speech.parts("Use `|x|` here, y = mx + b otherwise.", "en"),
            [("Use the absolute value of x here, y equals mx plus b otherwise.", "en")],
        )
        written = "Call send(pid, keys=True) in forms.py, see apps/x/src and --dry-run at 9e2b519."
        self.assertEqual(
            speech.parts(
                "Call `send(pid, keys=True)` in `forms.py`, see `apps/x/src` and `--dry-run` "
                "at `9e2b519`.",
                "en",
            ),
            [(written, "en")],
        )

    def test_the_language_is_each_paragraphs_own(self) -> None:
        """Rule: an answer in Spanish with a sentence in English is read by both voices; a part
        with no sign of either takes the answer's."""
        self.assertEqual(
            speech.language("El cambio ya está en main y las pruebas pasan", "en"), "es"
        )
        self.assertEqual(speech.language("The change is in main and the tests pass", "es"), "en")
        self.assertEqual(speech.language("make check", "es"), "es")
        parts = speech.parts("Ya está en la rama.\n\nThe tests pass, and it is merged.")
        self.assertEqual([lang for _, lang in parts], ["es", "en"])
        self.assertEqual([lang for _, lang in speech.parts("make check", "es")], ["es"])

    def test_short_paragraphs_go_together_and_a_long_one_is_cut_at_its_sentences(self) -> None:
        """Rule: a part is about half a minute heard, so that the first is heard soon: a list of
        short lines is one part, and a long paragraph ends a part at a sentence's end."""
        short = speech.parts("- uno de los dos\n- dos de los tres\n- tres de los cuatro")
        self.assertEqual(len(short), 1)
        sentence = "Esta es una frase de la respuesta que se lee en voz alta para probar. "
        long = speech.parts(sentence * 30)
        self.assertGreater(len(long), 3)
        self.assertTrue(all(len(text) <= speech.PART for text, _ in long))
        self.assertTrue(all(text.endswith(".") for text, _ in long))
        self.assertEqual(" ".join(text for text, _ in long), (sentence * 30).strip())


class VoiceCase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name) / "speech"

    def test_one_part_is_made_at_a_time(self) -> None:
        """Rule: a voice fills the machine, so two parts asked at once are made one after the
        other. Measured with a voice that marks when it runs."""
        marks = self.folder.parent / "marks"
        slow = (
            sys.executable,
            "-c",
            "import sys,time,os; m=os.environ['MARKS']; open(m,'a').write('in ');"
            "time.sleep(0.3); open(sys.argv[sys.argv.index('--out')+1],'wb').write(b'x');"
            "open(m,'a').write('out ')",
        )
        os.environ["MARKS"] = str(marks)
        self.addCleanup(os.environ.pop, "MARKS")
        voice = speech.Voice(slow, self.folder)
        first, second = voice.split("Uno es aquí.\n\n" + "Dos. " * 200)[:2]
        threads = [threading.Thread(target=voice.sound, args=(one.id,)) for one in (first, second)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(marks.read_text().split(), ["in", "out", "in", "out"])

    def test_the_oldest_sound_goes_first_when_too_much_is_kept(self) -> None:
        """Rule: what is kept has a bound; the sound heard last stays."""
        voice = speech.Voice(VOICE, self.folder, keep=6000)  # two of these, not three
        made = []
        for text in (
            "Primera parte de la respuesta.",
            "Segunda parte de la respuesta.",
            "Tercera.",
        ):
            (part,) = voice.split(text)
            made.append(voice.sound(part.id))
            time.sleep(0.02)
        self.assertEqual([one.exists() for one in made if one], [False, True, True])

    def test_an_id_depends_on_the_words_the_language_and_the_voice(self) -> None:
        """Rule: another voice, or the same words in another language, is not the kept sound."""
        (one,) = speech.Voice(VOICE, self.folder).split("hello", "en")
        (same,) = speech.Voice(VOICE, self.folder).split("hello", "en")
        (spanish,) = speech.Voice(VOICE, self.folder).split("hello", "es")
        (other,) = speech.Voice((*VOICE, "--voice", "b"), self.folder).split("hello", "en")
        self.assertEqual(one.id, same.id)
        self.assertEqual(len({one.id, spanish.id, other.id}), 3)


if __name__ == "__main__":
    unittest.main()
