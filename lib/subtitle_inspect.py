#!/usr/bin/env python3
"""Inspect a PGS subtitle track: count cues, and render some to read them.

Two questions come up on every disc:

  * is this track full subtitles or a forced-narrative track?
    Cue count answers it, but only RELATIVE TO THE SAME FILE. An absolute
    threshold is calibrated to whatever you last worked on: a 2 hour feature
    runs 800-1500 cues while a 60 minute episode runs 380-650, so a fixed
    "over 500 is full" rule quietly reclassifies half a TV disc. Use --survey,
    which reads every subtitle stream in one pass and compares each track
    against the file's own median.

    Track SPAN is not a substitute. A forced track can carry four cues spread
    from 8 minutes to 61 minutes -- nearly the whole runtime -- because the
    foreign-language scenes it exists for are themselves spread out.

  * is the full track SDH?
    Only reading cues answers it. Look for sound descriptions and speaker
    labels, but do not assume one studio's punctuation: "[door opens]" on some
    discs, "(Horses neighing)" on others, "GANDALF:" for speakers. Plain
    translation subtitles carry none of these.

    Cheaper than fishing: diff the candidate's cue TIMES against a plain
    translation track in the same file. Cues with no counterpart within ~1.5s
    are the SDH residue, and rendering those lands on sound captions directly.
    On a Game of Thrones episode this isolated 92 of 645 English cues, and the
    excess matched the 94-cue gap between English and French exactly.

Cue counting requires demuxing the whole file, which is slow on a large feature.
Rendering targets cues that land where the film's audio is quiet -- sound captions
appear precisely there, so this finds SDH markers far faster than sampling evenly.

Usage:
    subtitle_inspect.py FILE --list
    subtitle_inspect.py FILE --survey
    subtitle_inspect.py FILE --count 21
    subtitle_inspect.py FILE --render 21 --ordinal 1 --out /tmp/cues [--n 12]
"""
import argparse
import json
import os
import re
import subprocess


def list_subs(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "s",
         "-show_entries", "stream=index:stream_tags=language,title:"
                          "stream_disposition=forced,hearing_impaired",
         "-of", "csv=p=0", path], capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    for line in out.splitlines():
        if line.strip():
            print("  " + line)


# A PGS stream emits two packets per displayed subtitle: the display segment
# carrying the bitmap, and a small "clear screen" segment ending it. Counting
# every packet therefore roughly DOUBLES the apparent cue count, and picking
# timestamps without filtering will land on clear segments, which render nothing.
# Display segments are kilobytes; clear segments are a few dozen bytes.
CLEAR_SEGMENT_MAX_BYTES = 1000


def cue_times(path, index, displayed_only=True):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", str(index),
         "-show_entries", "packet=pts_time,size", "-of", "csv=p=0", path],
        capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    ts = []
    for line in out.splitlines():
        parts = line.split(",")
        if len(parts) < 2 or not parts[0].strip():
            continue
        try:
            t, size = float(parts[0]), int(parts[1])
        except ValueError:
            continue
        if displayed_only and size <= CLEAR_SEGMENT_MAX_BYTES:
            continue
        ts.append(t)
    return ts


# A forced track and a full track differ by roughly two orders of magnitude
# (1-25 cues against 380-1500), so any cut inside that gap separates them. The
# cut is taken from the file's own median rather than a constant, which is what
# makes it survive the move from a feature to a TV episode.
FORCED_MEDIAN_FRACTION = 0.2


def survey(path):
    """Cue counts for every subtitle stream in one demux pass, classified."""
    meta = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
         "stream=index:stream_tags=language", "-of", "json", path],
        capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    lang = {s["index"]: s.get("tags", {}).get("language", "?")
            for s in json.loads(meta)["streams"]}
    if not lang:
        raise SystemExit("no subtitle streams in %s" % path)

    # ffprobe emits packet fields in its OWN order (stream_index,pts_time,size),
    # not the order requested. Parse positionally against that, not against the
    # -show_entries list, or every row silently becomes a zero.
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
         "packet=stream_index,size,pts_time", "-of", "csv=p=0", path],
        capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    cue, first, last = {}, {}, {}
    for line in out.splitlines():
        parts = line.split(",")
        if len(parts) < 3:
            continue
        try:
            idx, pts, size = int(parts[0]), float(parts[1]), int(parts[2])
        except ValueError:
            continue
        if size <= CLEAR_SEGMENT_MAX_BYTES:
            continue
        cue[idx] = cue.get(idx, 0) + 1
        first.setdefault(idx, pts)
        last[idx] = pts

    counts = sorted(cue.get(i, 0) for i in lang)
    median = counts[len(counts) // 2] or 1
    cut = FORCED_MEDIAN_FRACTION * median
    print("%-6s %-6s %8s  %-16s %s" % ("idx", "lang", "cues", "span", "reading"))
    for idx in sorted(lang):
        n = cue.get(idx, 0)
        span = ("%.0f-%.0fs" % (first[idx], last[idx])) if n else "-"
        reading = "EMPTY" if not n else ("forced-narrative" if n < cut else "full")
        print("%-6d %-6s %8d  %-16s %s" % (idx, lang[idx], n, span, reading))
    print("\nmedian %d cues; forced cut at %.0f (%.0f%% of median)"
          % (median, cut, FORCED_MEDIAN_FRACTION * 100))


def audio_envelope(path):
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
         "-af", "pan=mono|c0=0.5*c0+0.5*c1+0.5*c2,aresample=8000,asetnsamples=8000,"
                "astats=metadata=1:reset=1,"
                "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
         "-f", "null", "-"], capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    return [(-90.0 if v == "-inf" else float(v))
            for v in re.findall(r"RMS_level=(-?[\d.]+|-inf)", out)]


def render(path, index, ordinal, outdir, n=12):
    """Render cues that fall in the film's quietest sixth -- likeliest sound captions."""
    os.makedirs(outdir, exist_ok=True)
    ts = cue_times(path, index)
    if not ts:
        raise SystemExit("stream %s has no cues" % index)
    env = audio_envelope(path)
    thr = sorted(env)[len(env) // 6] if env else 0
    quiet = {i for i, v in enumerate(env) if v <= thr}
    cand = [(min(ts[i] - ts[i - 1], ts[i + 1] - ts[i]), ts[i])
            for i in range(1, len(ts) - 1) if int(ts[i]) in quiet]
    cand.sort(reverse=True)              # most isolated first
    picks = [t for _, t in cand[:n]] or ts[::max(1, len(ts) // n)][:n]

    made = 0
    for t in picks:
        dst = os.path.join(outdir, "cue_%02d.png" % made)
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", "%.3f" % (t - 2.0), "-copyts",
             "-i", path, "-filter_complex",
             "[0:v][0:s:%d]overlay,select='gte(t\\,%.3f)',scale=700:-1" % (ordinal, t),
             "-frames:v", "1", dst], capture_output=True, stdin=subprocess.DEVNULL)
        if os.path.exists(dst):
            made += 1
    if made:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", os.path.join(outdir, "cue_%02d.png"),
             "-filter_complex", "tile=2x%d:margin=4:padding=4" % -(-made // 2),
             os.path.join(outdir, "sheet.png")], capture_output=True, stdin=subprocess.DEVNULL)
    print("rendered %d cues -> %s/sheet.png" % (made, outdir))
    print("NOTE: render full frames, not a crop. Subtitles often sit in the")
    print("      letterbox bar on scope films and a crop will miss them.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--survey", action="store_true",
                    help="cue counts for every subtitle stream, classified "
                         "against this file's own median")
    ap.add_argument("--count", type=int, help="stream index to count cues for")
    ap.add_argument("--render", type=int, help="stream index to render")
    ap.add_argument("--ordinal", type=int, help="subtitle ordinal for [0:s:N] overlay")
    ap.add_argument("--out", default="/tmp/cues")
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()

    if a.list:
        list_subs(a.file)
    if a.survey:
        survey(a.file)
    if a.count is not None:
        ts = cue_times(a.file, a.count)
        if ts:
            print("stream %d: %d cues, %.1fs -> %.1fs" % (a.count, len(ts), ts[0], ts[-1]))
            # Deliberately no verdict here. One track in isolation cannot be
            # classified: 450 cues is a forced track on a feature and a full
            # track on a TV episode. Use --survey, which has the other streams
            # to compare against.
            print("  (run --survey to classify this against the other streams)")
        else:
            print("stream %d: no cues" % a.count)
    if a.render is not None:
        if a.ordinal is None:
            raise SystemExit("--render also needs --ordinal (position among subtitle streams)")
        render(a.file, a.render, a.ordinal, a.out, a.n)


if __name__ == "__main__":
    main()
