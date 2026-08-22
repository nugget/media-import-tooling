#!/usr/bin/env python3
"""Name and flag the tracks of one TV episode ripped from disc.

The operator supplies the judgement calls -- episode title, who is on each
commentary. Everything mechanical is MEASURED from the file: which track is a
lossy companion core, which subtitle track is forced, how many commentaries
there are. Nothing is inferred from track position.

Accumulated hard-won rules, all of which cost a wrong answer once:

* Subtitle cache key includes the FULL disc-qualified filename. Title numbers
  restart at t00 on every disc, so keying on "t05" made disc 2's episode read
  disc 1's packet data -- plausible-looking and silently wrong.
* Forced subtitles are found against the file's OWN median cue count, never an
  absolute threshold. Full tracks run 380-1500 depending on runtime, and a
  forced track can span nearly the whole episode (4 cues, 518s-3694s).
* Commentaries are the RUN of trailing English tracks, not just the last one.
  Episodes with none end on Russian; some carry two.
* Companion cores are found structurally (previous track lossless, same
  language), not at a fixed position -- some discs carry a Russian DTS-HD MA
  pair as well as the English Atmos one.
* Every flag is written explicitly as 0 or 1. mkvpropedit changes only what it
  is told, so a re-run leaves stale flags under corrected names.
"""
import argparse, collections, csv, hashlib, json, os, re, subprocess, sys, tempfile

CLEAR_SEGMENT_MAX_BYTES = 1000     # PGS clear-screen segment, not a displayed cue
FORCED_MEDIAN_FRACTION = 0.2       # forced tracks sit two orders below the median


# Cue counts are cached OUTSIDE the media tree, in a per-user cache directory,
# under a name derived from a hash of the file's absolute path.
#
# Two constraints pull against each other. The key must be unique per file --
# title numbers restart at t00 on every disc, so anything coarser collides
# across discs of one set and silently serves another disc's packet data. But
# the cache must not live beside the media either: doing that drops a directory
# into every season folder of the library, which is the user's data, not ours.
# Hashing the absolute path into a cache dir satisfies both.
def cache_path(path):
    d = os.path.join(tempfile.gettempdir(), "media-import-tooling", "subcues")
    os.makedirs(d, exist_ok=True)
    key = hashlib.sha1(os.path.abspath(path).encode("utf-8")).hexdigest()[:16]
    return os.path.join(d, "%s.csv" % key)


def sub_cues(path):
    cache = cache_path(path)
    if not os.path.exists(cache) or os.path.getsize(cache) == 0:
        with open(cache, "w") as fh:
            subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s",
                "-show_entries", "packet=stream_index,size,pts_time",
                "-of", "csv=p=0", path],
                stdin=subprocess.DEVNULL, stdout=fh)
    cue = collections.Counter()
    for row in csv.reader(open(cache)):
        if len(row) < 3:
            continue
        try:                       # ffprobe's own field order: index,pts,size
            idx, _pts, size = int(row[0]), float(row[1]), int(row[2])
        except ValueError:
            continue
        if size > CLEAR_SEGMENT_MAX_BYTES:
            cue[idx] += 1
    return cue


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--series", required=True, help='e.g. "Game of Thrones"')
    ap.add_argument("--season", type=int, default=1)
    ap.add_argument("--ep", type=int, required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--commentary", action="append", default=[])
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    st = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
        "stream=index,codec_type,codec_name,channels,profile:stream_tags=language",
        "-of", "json", a.file], capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout)["streams"]
    aud = [s for s in st if s["codec_type"] == "audio"]
    sub = [s for s in st if s["codec_type"] == "subtitle"]
    cue = sub_cues(a.file)

    cmd = ["mkvpropedit", a.file, "--edit", "info", "--set",
           "title=%s S%02dE%02d - %s" % (a.series, a.season, a.ep, a.title)]
    plan = []

    comm = []
    for n in range(len(aud), 3, -1):
        if aud[n - 1].get("tags", {}).get("language") == "eng":
            comm.append(n)
        else:
            break
    comm.reverse()
    if len(a.commentary) != len(comm):
        sys.exit("file has %d trailing English track(s) %s but %d --commentary given"
                 % (len(comm), ["a%d" % n for n in comm], len(a.commentary)))
    labels = dict(zip(comm, a.commentary))

    def lossless(s):
        p = s.get("profile") or ""
        return s.get("codec_name") in ("truehd", "mlp") or "MA" in p or "DTS-HD" in p
    CODEC_LABEL = {"ac3": "Dolby Digital", "eac3": "Dolby Digital Plus", "dts": "DTS"}

    for n, s in enumerate(aud, 1):
        lang = s.get("tags", {}).get("language", "und")
        ch = s.get("channels", 0)
        base = "Stereo" if ch == 2 else "Surround %s" % ("5.1" if ch == 6 else
                                                         "7.1" if ch == 8 else ch)
        prev = aud[n - 2] if n >= 2 else None
        is_core = (prev is not None and lossless(prev)
                   and prev.get("tags", {}).get("language") == lang)
        if n in labels:
            nm = "Commentary by " + labels[n]
        elif lossless(s):
            nm = ("Surround 7.1 (Dolby Atmos)" if ch == 8 and lang == "eng"
                  else "%s (%s)" % (base, "DTS-HD MA" if "dts" in
                                    (s.get("codec_name") or "") else "lossless"))
        elif is_core:
            nm = "%s - %s companion" % (base, CODEC_LABEL.get(s.get("codec_name"), ""))
        elif n == 1 and lang == "eng":
            nm = "Surround 5.1 - Dolby Digital"
        else:
            nm = base
        cmd += ["--edit", "track:a%d" % n, "--set", "name=%s" % nm,
                "--set", "flag-commentary=%d" % (1 if n in labels else 0)]
        plan.append(("a%d" % n, lang, "%dch" % ch, nm,
                     "flag-commentary" if n in labels else ""))

    SDH = {"eng": "English SDH", "ita": "Italian SDH"}
    LANG = {"eng": "English", "fra": "French", "spa": "Spanish", "deu": "German",
            "ita": "Italian", "por": "Portuguese", "ces": "Czech", "hun": "Hungarian",
            "pol": "Polish", "rus": "Russian", "nld": "Dutch", "dan": "Danish",
            "fin": "Finnish", "nor": "Norwegian", "swe": "Swedish", "hrv": "Croatian",
            "ell": "Greek", "heb": "Hebrew", "ron": "Romanian", "slv": "Slovenian",
            "tur": "Turkish", "zho": "Chinese", "kor": "Korean", "tha": "Thai"}
    counts = sorted(cue.get(s["index"], 0) for s in sub)
    median = counts[len(counts) // 2] or 1
    seen = collections.Counter()
    for n, s in enumerate(sub, 1):
        lang = s.get("tags", {}).get("language", "und")
        c = cue.get(s["index"], 0)
        forced = c < FORCED_MEDIAN_FRACTION * median
        seen[lang] += 1
        base = LANG.get(lang, lang)
        if forced:
            nm, note = base + " (forced)", "flag-forced"
            extra = ["--set", "flag-forced=1", "--set", "flag-hearing-impaired=0"]
        elif lang in SDH and seen[lang] == 1:
            nm, note = SDH[lang], "flag-hearing-impaired"
            extra = ["--set", "flag-forced=0", "--set", "flag-hearing-impaired=1"]
        else:
            nm, note = base, ""
            extra = ["--set", "flag-forced=0", "--set", "flag-hearing-impaired=0"]
        cmd += ["--edit", "track:s%d" % n, "--set", "name=%s" % nm] + extra
        plan.append(("s%d" % n, lang, "%d cues" % c, nm, note))

    w = max(len(p[3]) for p in plan)
    for sel, lang, meta, nm, note in plan:
        print("  %-4s %-4s %-9s %-*s %s" % (sel, lang, meta, w, nm, note))
    print("\n%d audio, %d subtitle tracks" % (len(aud), len(sub)))
    if a.apply:
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, text=True)
        print(r.stdout.strip().splitlines()[-1] if r.stdout else r.stderr.strip())
        sys.exit(r.returncode)
    print("(dry run)")


if __name__ == "__main__":
    main()
