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
    alternate mix,          0.95-0.98       +1..3 dB (SAME language: a legacy mix
      same language                          beside a remaster's new remix)
    foreign dub            0.91-0.96        ~0 dB   (shared M&E bed, dialogue retimed)
    descriptive audio      0.60-0.75        +5..8 dB (film bed + added narration)
    commentary             0.25-0.45       +10..15 dB (talking regardless of the film)

The alternate-mix band overlaps the dub band, and nothing measured here tells
them apart -- only the language does, so the language tags are read from the
file and compared automatically. A Game of Thrones UHD carries the 2011
broadcast DD 5.1 beside the 2018 Atmos remaster:
against the Atmos it reads r=0.974/+3.1 dB, and against the Atmos's own AC-3
core r=0.982/+1.5 dB. Without the language that is reported as a foreign dub.
It is English.

A phase-inversion null is a useful confirmation for a companion core (it will
cancel to near silence) but proves nothing for descriptive audio, which is a
different mix of the same material and therefore cannot cancel. Do not read a
failed null as "unrelated content" -- that mistake cost an hour on Argo.

The null does separate a companion core from a same-language alternate mix,
where correlation is nearly useless: the core is an encode of the same master
and cancels deeply, while a genuine remix leaves a loud residual. The track
above nulled at -32.9 dB, where a same-encode null lands near -60.

Where a `makemkvcon` scan log exists, READ THE FLAGS FIRST -- they are decisive
and these measurements are not. The 0.985 companion cut is a real boundary with
real traffic near it: the TrueHD/DD pair on the Conquest and Rebellion Blu-ray
measured r=0.983 and was reported here as an alternate mix, while the scan said
plainly that the TrueHD had HasCoreAudio and the DD had CoreAudio|DerivedStream.
The null did not rescue it either -- the core and two known dubs all landed
within 0.2 dB of each other, so on that disc it separated nothing. Use
scan_streams.py when you have the log, and treat this tool as what you fall back
to when you do not.

Always run known dubs as controls. Correlation alone does not separate a dub from
descriptive audio; the silent-gap lift does.

Usage:
    audio_identify.py FILE --main 0:a:0 --candidates 0:a:2 0:a:18 \
                      --controls 0:a:3 0:a:5 [--start 1800] [--dur 600]
"""
import argparse
import json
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
        capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    return [(-90.0 if v == "-inf" else max(-90.0, float(v)))
            for v in re.findall(r"RMS_level=(-?[\d.]+|-inf)", out)]


def audio_languages(path):
    """{audio stream ordinal: language tag} for resolving the 0.95-0.98 band."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream_tags=language", "-of", "json", path],
        capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    try:
        streams = json.loads(out)["streams"]
    except (ValueError, KeyError):
        return {}
    return {i: s.get("tags", {}).get("language") for i, s in enumerate(streams)}


def spec_ordinal(spec):
    """'0:a:13' -> 13. None for any other form, which leaves language unknown."""
    m = re.fullmatch(r"\d+:a:(\d+)", spec)
    return int(m.group(1)) if m else None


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


def classify(r, lift, same_language=None):
    """Read a correlation/lift pair. same_language=True|False when known.

    The 0.95-0.98 band is genuinely ambiguous on measurement alone: a foreign dub
    and a same-language alternate mix both land there. Only the language tag
    resolves it, so when it is unknown this returns the ambiguity rather than
    guessing -- picking either one silently is how an English legacy mix ends up
    labelled as a dub.
    """
    # Decide the companion core on correlation alone. In a near-silent passage a
    # lossy companion shows a small POSITIVE lift from its own quantisation noise
    # floor rather than from added content, so a tight lift threshold misfiles it
    # as a dub. Observed on the Fellowship extended cut: r=0.996 with +2.4 dB lift
    # in a window whose quiet quartile sat at -57 dB; the same track measured
    # +0.6 dB in a louder window. Correlation separated them cleanly throughout
    # (companion 0.996-0.998, dubs 0.908-0.952).
    if r >= 0.985:
        return "companion core (same mix)"
    # Lift ceiling is 6, not the ~0 dB the table suggests for dubs. The gap lift
    # is measured against the chosen window's quiet quartile, so it rises as that
    # floor falls -- the same sensitivity already noted above for companion cores.
    # Known French and German dubs on a Game of Thrones episode measured +3.9 and
    # +4.6 dB against a -53 dB floor; at a ceiling of 3 or 4 the German control
    # read UNCLEAR. Nothing else reaches r >= 0.88: descriptive audio tops out
    # around 0.81 (Project Hail Mary) against a documented 0.60-0.75 band.
    if r >= 0.88 and lift < 6:
        if same_language is True:
            return "alternate mix, same language (run --null to confirm)"
        if same_language is False:
            return "foreign dub"
        return "foreign dub OR same-language alternate mix -- check the language"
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
        capture_output=True, stdin=subprocess.DEVNULL, text=True).stderr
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
    langs = audio_languages(a.file)
    main_lang = langs.get(spec_ordinal(a.main))
    print("main %s (%s): mean %.1f dB | quiet-quartile %.1f dB\n" % (
        a.main, main_lang or "lang?", sum(main_env) / len(main_env), qm))

    rows = [(s, "candidate") for s in a.candidates] + [(s, "control") for s in a.controls]
    print("%-10s %-6s %-10s %8s %10s   %s"
          % ("stream", "lang", "role", "r", "gap lift", "reading"))
    for spec, role in rows:
        e = envelope(a.file, spec, a.start, a.dur)
        if not e:
            print("%-10s %-6s %-10s  (no data)" % (spec, "", role))
            continue
        q = [e[i] for i in quiet if i < len(e)]
        lift = sum(q) / len(q) - qm
        r = pearson(main_env, e)
        lang = langs.get(spec_ordinal(spec))
        same = None if (lang is None or main_lang is None) else (lang == main_lang)
        print("%-10s %-6s %-10s %8.3f %+9.1f dB   %s" % (
            spec, lang or "?", role, r, lift,
            classify(r, lift, same) if role == "candidate" else ""))
        if a.null:
            print("%-10s %-10s   null residual %.1f dB" % (
                "", "", null_residual(a.file, a.main, spec, a.start, min(a.dur, 120))))


if __name__ == "__main__":
    main()
