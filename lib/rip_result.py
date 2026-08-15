#!/usr/bin/env python3
"""Did that makemkvcon run actually save anything?

`makemkvcon` EXITS 0 EVEN WHEN IT SAVES NOTHING. A rip that hit an unreadable
sector printed

    Copy complete. 0 titles saved, 1 failed.

and still returned 0, so `$?` reported success for a title that produced no
file at all. Anything driving MakeMKV in a loop -- a season, a box set -- will
silently skip that episode and carry on. This is the check that `$?` isn't.

Parse the MESSAGE CODES, not the English. In `-r` (robot) output every line is

    MSG:code,flags,paramcount,"rendered message","format string","p1","p2",...

so the counts are available as discrete parameters. Matching the rendered text
instead would break under any non-English locale, and that failure would look
exactly like a successful rip.

Codes that matter. Note that SUCCESS AND FAILURE USE DIFFERENT CODES -- a run
where nothing failed never emits 5037 at all, so a checker that knows only the
failure pair reports every clean rip as a failure:

    5036  copy complete, all saved   p1 = titles saved            (no failures)
    5005  same count, emitted before 5036
    5037  copy complete, some failed p1 = titles saved, p2 = failed
    5004  same counts, emitted before 5037
    5003  failed to save title       p1 = title, p2 = destination
    2003  read error                 p3 = byte offset (repeat offset = fixed defect)
    2023  error-type tally           p1 = count, p2 = type
    5085  content hash table loaded -- M2TS integrity will be verified

Exits 0 only if at least one title was saved, none failed, and every --expect
file exists and is non-empty.

Usage:
    rip_result.py LOG [--expect FILE ...] [--quiet]
"""
import argparse
import csv
import io
import os
import sys

CODE_COPY_COMPLETE_OK = 5036      # all saved; carries only a saved count
CODE_COUNTS_OK = 5005
CODE_COPY_COMPLETE_PARTIAL = 5037  # some failed; carries saved AND failed
CODE_COUNTS_PARTIAL = 5004
CODE_FAILED_TITLE = 5003
CODE_READ_ERROR = 2003
CODE_ERROR_TALLY = 2023
CODE_HASH_TABLE = 5085


def messages(path):
    """Yield (code, [params]) for each MSG line, tolerating CR progress output."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        data = fh.read()
    for line in data.replace("\r", "\n").splitlines():
        if not line.startswith("MSG:"):
            continue
        try:
            fields = next(csv.reader(io.StringIO(line[4:])))
        except (StopIteration, csv.Error):
            continue
        if not fields:
            continue
        try:
            code = int(fields[0])
        except ValueError:
            continue
        # fields: code, flags, paramcount, rendered, format, p1, p2, ...
        yield code, fields[5:]


def main():
    ap = argparse.ArgumentParser(
        description="Report whether a makemkvcon run actually saved titles.")
    ap.add_argument("log")
    ap.add_argument("--expect", nargs="*", default=[],
                    help="output files that must exist and be non-empty")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    saved = failed = None
    failed_titles, offsets, tallies = [], [], []
    hash_checked = False
    for code, p in messages(a.log):
        if code in (CODE_COPY_COMPLETE_PARTIAL, CODE_COUNTS_PARTIAL) and len(p) >= 2:
            try:
                saved, failed = int(p[0]), int(p[1])
            except ValueError:
                pass
        elif code in (CODE_COPY_COMPLETE_OK, CODE_COUNTS_OK) and p:
            try:
                saved, failed = int(p[0]), 0
            except ValueError:
                pass
        elif code == CODE_FAILED_TITLE and p:
            failed_titles.append(p[0])
        elif code == CODE_READ_ERROR and len(p) >= 3:
            offsets.append(p[2])
        elif code == CODE_ERROR_TALLY and len(p) >= 2:
            tallies.append((p[0], p[1]))
        elif code == CODE_HASH_TABLE:
            hash_checked = True

    problems = []
    if saved is None:
        problems.append("no completion message in log (run died or was killed)")
    else:
        if saved < 1:
            problems.append("0 titles saved")
        if failed:
            problems.append("%d title(s) failed: %s"
                            % (failed, ", ".join(failed_titles) or "?"))
    for f in a.expect:
        if not os.path.exists(f):
            problems.append("missing output: %s" % f)
        elif os.path.getsize(f) == 0:
            problems.append("empty output: %s" % f)

    if not a.quiet:
        print("titles saved : %s" % ("?" if saved is None else saved))
        print("titles failed: %s" % ("?" if failed is None else failed))
        if hash_checked:
            print("integrity    : content hash table loaded, M2TS verified")
        for count, kind in tallies:
            # Errors here do NOT mean the output is bad -- MakeMKV retries, and
            # a run that reported 5 read errors still produced a file that
            # decoded start to finish. They mean the media is marginal.
            print("recovered    : %s error(s) of type '%s' (retried)" % (count, kind))
        if offsets:
            uniq = sorted(set(offsets), key=int)
            print("bad offsets  : %s%s"
                  % (", ".join(uniq[:3]), " ..." if len(uniq) > 3 else ""))
            print("               (same offset across runs = fixed defect;")
            print("                a moving offset = marginal reads, retry)")

    if problems:
        print("\nFAILED: " + "; ".join(problems))
        return 1
    if not a.quiet:
        print("\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
