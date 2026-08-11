#!/usr/bin/env python3
"""Inspect a PGS subtitle track: count cues, and render some to read them.

Two questions come up on every disc:

  * is this English track full subtitles or a forced-narrative track?
    Cue count answers it. A full track for a feature runs roughly 800-1500
    displayed cues and spans the whole runtime; a forced track runs well under
    200 and starts late.

  * is the full track SDH?
    Only reading cues answers it. Look for bracketed sound descriptions
    ("[door opens]") or speaker labels ("GANDALF:"). Both are SDH conventions;
    plain subtitles carry neither.

Cue counting requires demuxing the whole file, which is slow on a large feature.
Rendering targets cues that land where the film's audio is quiet -- sound captions
appear precisely there, so this finds SDH markers far faster than sampling evenly.

Usage:
    subtitle_inspect.py FILE --list
    subtitle_inspect.py FILE --count 21
    subtitle_inspect.py FILE --render 21 --ordinal 1 --out /tmp/cues [--n 12]
"""
import argparse
import os
import re
import subprocess


def list_subs(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "s",
         "-show_entries", "stream=index:stream_tags=language,title:"
                          "stream_disposition=forced,hearing_impaired",
         "-of", "csv=p=0", path], capture_output=True, text=True).stdout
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
        capture_output=True, text=True).stdout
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


def audio_envelope(path):
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
         "-af", "pan=mono|c0=0.5*c0+0.5*c1+0.5*c2,aresample=8000,asetnsamples=8000,"
                "astats=metadata=1:reset=1,"
                "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
         "-f", "null", "-"], capture_output=True, text=True).stdout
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
             "-frames:v", "1", dst], capture_output=True)
        if os.path.exists(dst):
            made += 1
    if made:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", os.path.join(outdir, "cue_%02d.png"),
             "-filter_complex", "tile=2x%d:margin=4:padding=4" % -(-made // 2),
             os.path.join(outdir, "sheet.png")], capture_output=True)
    print("rendered %d cues -> %s/sheet.png" % (made, outdir))
    print("NOTE: render full frames, not a crop. Subtitles often sit in the")
    print("      letterbox bar on scope films and a crop will miss them.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--count", type=int, help="stream index to count cues for")
    ap.add_argument("--render", type=int, help="stream index to render")
    ap.add_argument("--ordinal", type=int, help="subtitle ordinal for [0:s:N] overlay")
    ap.add_argument("--out", default="/tmp/cues")
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()

    if a.list:
        list_subs(a.file)
    if a.count is not None:
        ts = cue_times(a.file, a.count)
        if ts:
            print("stream %d: %d cues, %.1fs -> %.1fs" % (a.count, len(ts), ts[0], ts[-1]))
            print("  %s" % ("looks like a full track" if len(ts) > 500
                            else "looks like a forced-narrative track"))
        else:
            print("stream %d: no cues" % a.count)
    if a.render is not None:
        if a.ordinal is None:
            raise SystemExit("--render also needs --ordinal (position among subtitle streams)")
        render(a.file, a.render, a.ordinal, a.out, a.n)


if __name__ == "__main__":
    main()
