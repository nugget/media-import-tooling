#!/usr/bin/env python3
"""Identify what an unnamed audio track actually is.

Discs expose commentaries, descriptive audio, dubs and lossy companion cores as
undifferentiated "Surround 5.1 / Stereo" entries. Two cheap measurements separate
them, and neither requires listening to the track:

  * envelope correlation against the main mix, in 1-second RMS bins
  * the track's level in the bins where the film itself is quiet

Read them together:

    track type            correlation   level in film's silent gaps
    ------------------    -----------   ---------------------------
    lossy companion core     0.99+          +0..2 dB (same mix; small lift in
                                            quiet passages is its noise floor)
    foreign dub            0.91-0.96        ~0 dB   (shared M&E bed, dialogue retimed)
    descriptive audio      0.60-0.75        +5..8 dB (film bed + added narration)
    commentary             0.25-0.45       +10..15 dB (talking regardless of the film)

A phase-inversion null is a useful confirmation for a companion core (it will
cancel to near silence) but proves nothing for descriptive audio, which is a
different mix of the same material and therefore cannot cancel. Do not read a
failed null as "unrelated content" -- that mistake cost an hour on Argo.

Always run known dubs as controls. Correlation alone does not separate a dub from
descriptive audio; the silent-gap lift does.

Usage:
    audio_identify.py FILE --main 0:a:0 --candidates 0:a:2 0:a:18 \
                      --controls 0:a:3 0:a:5 [--start 1800] [--dur 600]
"""
import argparse
import math
import re
import subprocess

DOWNMIX = "pan=mono|c0=0.5*c0+0.5*c1+0.5*c2"


def envelope(path, spec, start, dur):
    """1-second RMS envelope, in dB, for one audio stream."""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-ss", str(start), "-t", str(dur),
         "-i", path, "-map", spec,
         "-af", DOWNMIX + ",aresample=8000,asetnsamples=8000,"
                "astats=metadata=1:reset=1,"
                "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
         "-f", "null", "-"],
        capture_output=True, text=True).stdout
    return [(-90.0 if v == "-inf" else max(-90.0, float(v)))
            for v in re.findall(r"RMS_level=(-?[\d.]+|-inf)", out)]


def pearson(a, b):
    n = min(len(a), len(b))
    if n < 2:
        return float("nan")
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    if not va or not vb:
        return float("nan")
    return sum((a[i] - ma) * (b[i] - mb) for i in range(n)) / math.sqrt(va * vb)


def classify(r, lift):
    # Decide the companion core on correlation alone. In a near-silent passage a
    # lossy companion shows a small POSITIVE lift from its own quantisation noise
    # floor rather than from added content, so a tight lift threshold misfiles it
    # as a dub. Observed on the Fellowship extended cut: r=0.996 with +2.4 dB lift
    # in a window whose quiet quartile sat at -57 dB; the same track measured
    # +0.6 dB in a louder window. Correlation separated them cleanly throughout
    # (companion 0.996-0.998, dubs 0.908-0.952).
    if r >= 0.985:
        return "companion core (same mix)"
    if r >= 0.88 and lift < 3:
        return "foreign dub"
    if 0.5 <= r < 0.85 and lift >= 4:
        return "descriptive audio (film bed + narration)"
    if r < 0.55 and lift >= 8:
        return "commentary"
    return "UNCLEAR -- inspect manually"


def null_residual(path, main, other, start, dur):
    """Phase-inverted sum. Near-silence means the same encoded master."""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-ss", str(start), "-t", str(dur),
         "-i", path, "-filter_complex",
         "[%s]%s[a];[%s]%s,volume=-1[b];"
         "[a][b]amix=inputs=2:duration=shortest:normalize=0,volumedetect"
         % (main, DOWNMIX, other, DOWNMIX),
         "-f", "null", "-"],
        capture_output=True, text=True).stderr
    m = re.search(r"mean_volume:\s*(-?[\d.]+)", out)
    return float(m.group(1)) if m else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--main", default="0:a:0")
    ap.add_argument("--candidates", nargs="+", required=True)
    ap.add_argument("--controls", nargs="*", default=[])
    ap.add_argument("--start", type=int, default=1800)
    ap.add_argument("--dur", type=int, default=600)
    ap.add_argument("--null", action="store_true", help="also run phase-inversion nulls")
    a = ap.parse_args()

    main_env = envelope(a.file, a.main, a.start, a.dur)
    if not main_env:
        raise SystemExit("no envelope for main stream %s" % a.main)
    order = sorted(range(len(main_env)), key=lambda i: main_env[i])
    quiet = order[:len(order) // 4]
    qm = sum(main_env[i] for i in quiet) / len(quiet)
    print("main %s: mean %.1f dB | quiet-quartile %.1f dB\n" % (
        a.main, sum(main_env) / len(main_env), qm))

    rows = [(s, "candidate") for s in a.candidates] + [(s, "control") for s in a.controls]
    print("%-10s %-10s %8s %10s   %s" % ("stream", "role", "r", "gap lift", "reading"))
    for spec, role in rows:
        e = envelope(a.file, spec, a.start, a.dur)
        if not e:
            print("%-10s %-10s  (no data)" % (spec, role))
            continue
        q = [e[i] for i in quiet if i < len(e)]
        lift = sum(q) / len(q) - qm
        r = pearson(main_env, e)
        print("%-10s %-10s %8.3f %+9.1f dB   %s" % (
            spec, role, r, lift, classify(r, lift) if role == "candidate" else ""))
        if a.null:
            print("%-10s %-10s   null residual %.1f dB" % (
                "", "", null_residual(a.file, a.main, spec, a.start, min(a.dur, 120))))


if __name__ == "__main__":
    main()
