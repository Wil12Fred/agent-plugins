# mathspeech

A formula said in words, in English or Spanish, deterministically: `O(n log n)` is "big O of
n log n", `x^2` "x squared", `n → ∞` "n tends to infinity", never "O parenthesis n". It is
what a text-to-speech voice is given in place of the symbols it would misread. Standard
library only, so anything that speaks can depend on it: `bookkit`'s audiobooks, and an app
reading an answer aloud.

```python
from mathspeech import say, say_prose

say("O(n log n)", "en").text  # 'big O of n log n'
said, readings = say_prose("Each step costs O(1), so n steps cost O(n).", "es")
# said: the prose with each formula in words; readings: (formula, Said) for each one
```

- `say(formula, lang)` reads one formula. `Said.confident` is false when something in it
  (a parse it does not finish, a symbol it does not know, a file name) was read as best it
  could: the reading is still given, so a caller may speak it or ask for better words.
- `say_prose(prose, lang, words=None)` reads each formula found in a run of prose and leaves
  the words around them as they are. `words` maps exact text to its words, and wins over the
  rules wherever that text stands (a book's spoken map).
- `broken_by_ipa(prose, words=None)` lists the places where leaving a transcription between
  slashes unread takes a word its sentence needs.
- `formulas(prose)` gives the spans `say_prose` would read.
- `LANGS` is `("en", "es")`. Any other language reads every formula as not said.

The rules, and what each written form becomes in each language, are in
[bookkit's README](../bookkit/README.md) (*Spoken text*), where books use them.

## Tests

`make check` runs them: each form of the table in both languages, prose around formulas,
and what is read without confidence.
