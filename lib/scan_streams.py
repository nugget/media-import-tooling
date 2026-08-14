#!/usr/bin/env python3
"""What's in one title? Per-stream detail from a `makemkvcon info` log.

MakeMKV records a per-stream bitfield that answers questions otherwise reached
only by measurement. It is attribute 22 in the SINFO rows, and it states which
lossless track carries an embedded lossy core, which track *is* that core, and
which subtitle entries are the derived "forced only" views rather than real
streams. On a Game of Thrones UHD the TrueHD track reports HasCoreAudio and the
AC-3 beside it reports CoreAudio|DerivedStream, settling which of two identical
looking DD 5.1 640 kb/s English tracks is the Atmos companion -- a distinction
the published disc specs do not make, because they never list cores separately.

The flags are worth trusting when set and worth nothing when absent. The same
discs carry commentary tracks with a flag value of 0: nothing marks them, and
only measurement finds them (see audio_identify.py). Read a set bit as evidence;
read a clear bit as no information at all.

Usage:
    scan_streams.py LOG TITLE
"""
import collections
import re
import sys

# MakeMKV apdefs.h, AP_AVStreamFlag_*
STREAM_FLAGS = [
    (1, "DirectorsComments"),
    (2, "AltDirectorsComments"),
    (4, "ForVisuallyImpaired"),
    (256, "CoreAudio"),
    (512, "SecondaryAudio"),
    (1024, "HasCoreAudio"),
    (2048, "DerivedStream"),
    (4096, "ForcedSubtitles"),
    (8192, "ProfileSecondaryStream"),
]

# SINFO attribute ids: 1=type 2=name 3=langcode 4=langname 5=codecid 6=codecshort
# 7=codeclong 13=bitrate 14=channels 19=resolution 22=streamflags 30=descr 38=mkvflags
ATTR_FLAGS = 22


def decode_flags(value):
    return [name for bit, name in STREAM_FLAGS if value & bit]


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())          # stdout and exit 0: sys.exit(str) does
        return                          # neither, and fails the AGENTS.md check
    if len(sys.argv) != 3:
        sys.exit("usage: scan_streams.py LOG TITLE")
    log, want = sys.argv[1], int(sys.argv[2])

    st = collections.defaultdict(dict)
    for line in open(log, encoding="utf-8", errors="replace"):
        m = re.match(r'SINFO:(\d+),(\d+),(\d+),\d+,"(.*)"$', line.strip())
        if m and int(m.group(1)) == want:
            st[int(m.group(2))][int(m.group(3))] = m.group(4)
    if not st:
        sys.exit("no streams for title %d in %s" % (want, log))

    print("%-4s %-10s %-22s %-14s %-8s %s"
          % ("s", "type", "codec", "lang", "ch/br", "flags/descr"))
    for sid in sorted(st):
        d = st[sid]
        if d.get(1) == "Subtitles":
            continue
        flags = decode_flags(int(d.get(ATTR_FLAGS, "0") or 0))
        print("%-4d %-10s %-22s %-14s %-8s %s" % (
            sid, d.get(1, ""), d.get(6, "")[:22], d.get(4, "")[:14],
            (d.get(14, "") or "") + ("/" + d.get(13, "") if d.get(13) else ""),
            (d.get(30, "") or "") + (" | " + ",".join(flags) if flags else "")))

    print()
    subs = [s for s in sorted(st) if st[s].get(1) == "Subtitles"]
    derived = [s for s in subs
               if int(st[s].get(ATTR_FLAGS, "0") or 0) & 4096]
    print("subtitle entries: %d  (of which forced-only views: %d)"
          % (len(subs), len(derived)))
    langs = collections.Counter(st[s].get(4, "?") for s in subs if s not in derived)
    print("non-derived subtitle langs:", dict(langs))
    print()
    print("NOTE: this is what the SCAN describes, not what will be extracted.")
    print("      MakeMKV emits some derived forced views as real output tracks, so")
    print("      the finished file can hold MORE subtitle streams than the count")
    print("      above -- 26 here became 32 on a Game of Thrones episode. Count the")
    print("      finished file; never re-rip on a scan/output mismatch.")


if __name__ == "__main__":
    main()
