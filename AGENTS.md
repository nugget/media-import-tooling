# AGENTS.md

Guidance for coding agents working in this repository. This file follows the
`AGENTS.md` convention and is deliberately tool-agnostic — nothing here depends
on which assistant or editor you are running under.

## What this repository is

Hand-run helpers for turning optical-disc rips into a well-formed media library.
Each script answers one question about a disc or a file. They are *instruments*,
not a pipeline: they report evidence, and a human decides what it means.

That framing matters when changing things here. Do not add a "just do it all"
driver that hides the intermediate readings. The value is in seeing the numbers.

## Layout

```
lib/     one script per question; no shared package, no imports between them
docs/    longer-form notes
README.md  usage, plus the failure modes that produced wrong answers
```

## Conventions

- **Standard library only.** No third-party Python packages — not even `numpy`.
  These run on machines that have `ffmpeg` and nothing else set up. Statistics
  are implemented by hand for that reason; keep it that way.
- **External tools are the dependency**: `ffmpeg`, `ffprobe`, `mkvpropedit`,
  `mkvmerge`. Assume they exist; fail loudly if they don't.
- Scripts take a file path and flags, print a table, and exit. No config files,
  no state, no network calls.
- Keep functions short enough that they don't need a paragraph explaining them.
- Handle errors explicitly. Never swallow a failure and return a plausible
  default — a wrong confident answer is the main hazard in this domain.
- Match the surrounding style: these files use plain `argparse`, `subprocess.run`
  with argument lists (never `shell=True`), and docstrings that explain *why* a
  technique works rather than restating what the code does.

## Verifying changes

There is no unit-test suite, because every meaningful behaviour needs real media.
Before committing:

```bash
python3 -c "import ast,sys;[ast.parse(open(f).read()) for f in sys.argv[1:]]" lib/*.py
for f in lib/*.py; do python3 "$f" --help >/dev/null || echo "FAILED $f"; done
```

Then run at least one script against an actual file and confirm the output is
sane. If you cannot, say so plainly rather than claiming it works.

## Domain hazards

The README has a "Things that have burned us" section. Read it before touching
`audio_identify.py` or `subtitle_inspect.py` — several of the entries describe
measurements that look decisive and are not. In particular:

- A failed phase-inversion null does **not** mean two tracks are unrelated.
- High envelope correlation does **not** mean two tracks are the same content.
- Counts reported by a disc scan are **not** counts of what will be extracted.

If you add a new heuristic, add the counter-example that would fool it.

## Working with media files

- **Never delete source rips.** Move rejects to a staging directory with a label
  describing what they were. Deletion is the user's decision, not the tool's.
- Prefer in-place header edits (`mkvpropedit`) over remuxing. Remuxing rewrites
  a multi-gigabyte file to change a string, and can silently drop attachments.
- Paths routinely contain brackets, colons and apostrophes. Use `os.listdir` and
  pass paths as arguments; `glob.glob` treats `[tmdbid-120]` as a character class
  and silently matches nothing.
- Operations on a feature file can take minutes. Prefer sampling a window over
  scanning a whole file when the question allows it.

## Commits

- Conventional commit prefixes: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`,
  `chore:`.
- Work on a branch and open a pull request; do not push directly to `main`.
- Keep a pull request to one logical change.
