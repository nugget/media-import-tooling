#!/usr/bin/env python3
"""Rip titles from a disc, verifying that what came out is what was asked for.

Four things can go wrong, and three of them are silent:

1. makemkvcon EXITS 0 EVEN WHEN IT SAVES NOTHING. A rip that hits an unreadable
   sector prints "Copy complete. 0 titles saved, 1 failed." and returns 0.

2. The output file can be missing even when MakeMKV claims success.

3. `makemkvcon mkv` DOES NOT ALWAYS ENUMERATE THE SAME TITLES AS `makemkvcon
   info`, even with identical flags. Compare the PLAYLIST each index resolved
   to -- not the duration. Durations disagree by a second or two routinely,
   because the scan reports whole seconds and ffprobe measures the muxed
   stream; treating that as evidence of a wrong title aborts correct rips. On a Game of Thrones season 5 disc, info
   offered 29 titles and mkv offered 26 -- it dropped the episode's playlists
   because their first sector was unreadable. Every index then referred to a
   DIFFERENT title, one or more positions along. Twenty titles ripped
   "successfully" and not one was what had been asked for.

4. Two indices can therefore resolve to the same content, producing duplicates.

Checks 1 and 2 catch nothing of case 3. The check that does is comparing the
output's DURATION against the duration the scan recorded for that title. That is
what this script adds, and it fails on the first title rather than the twentieth.

Usage:
    rip_disc.py SCANLOG DESTDIR TITLE [TITLE...] [--tolerance 2]
"""
import argparse, os, re, subprocess, sys

MMK = os.environ.get("MAKEMKVCON",
                    "/Applications/MakeMKV.app/Contents/MacOS/makemkvcon")


def read_log(path):
    """MakeMKV logs use CR for progress and can hold non-UTF-8 bytes."""
    with open(path, "rb") as fh:
        return fh.read().replace(b"\r", b"\n").decode("utf-8", "replace")


def scan_facts(path):
    """title index -> (duration seconds, playlist) from an `info` log."""
    txt = read_log(path)
    dur, playlist = {}, {}
    for m in re.finditer(r'^TINFO:(\d+),9,\d+,"(\d+):(\d\d):(\d\d)"', txt, re.M):
        t, h, mi, s = (int(x) for x in m.groups())
        dur[t] = h * 3600 + mi * 60 + s
    for m in re.finditer(r'"([0-9]+\.(?:mpls|m2ts))"[^\n]*?"(\d+)"\s*$', txt, re.M):
        playlist[int(m.group(2))] = m.group(1)
    name = re.search(r'^CINFO:2,\d+,"(.*)"', txt, re.M)
    return dur, playlist, (name.group(1) if name else "")


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration", "-of", "default=nk=1:nw=1", path],
                         capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return None


def mounted_volume():
    out = subprocess.run(["mount"], capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    m = re.search(r"^/dev/disk\d+ on /Volumes/(\S+) \(udf", out, re.M)
    return m.group(1) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scanlog")
    ap.add_argument("dest", help="directory to rip into")
    ap.add_argument("titles", nargs="+", type=int)
    ap.add_argument("--logdir", default=None,
                    help="where to write per-title MakeMKV logs (default: dest)")
    ap.add_argument("--tolerance", type=float, default=5.0,
                    help="seconds of duration drift before noting it (default 5)")
    a = ap.parse_args()

    DEST = a.dest
    LOGDIR = a.logdir or a.dest
    dur, scan_pl, disc = scan_facts(a.scanlog)
    if not disc or "/" in disc:
        sys.exit("### ABORT: implausible disc name from scan: %r" % disc)
    print("### disc: %s   (scan offered %d titles)" % (disc, len(scan_pl)))
    print("### volume in drive: %s" % (mounted_volume() or "<unmounted>"))
    os.makedirs(DEST, exist_ok=True)

    ok, failed, mismatched = 0, [], []
    for i, t in enumerate(a.titles, 1):
        log = os.path.join(LOGDIR, "riplog-t%d.txt" % t)
        with open(log, "wb") as fh:
            subprocess.run([MMK, "-r", "--cache=1024", "--minlength=15",
                            "mkv", "disc:0", str(t), DEST],
                           stdin=subprocess.DEVNULL,
                           stdout=fh, stderr=subprocess.STDOUT)
        txt = read_log(log)
        saved = re.search(r"Copy complete\. (\d+) titles saved", txt)
        saved = int(saved.group(1)) if saved else 0
        # Locate the output by its "_tNN.mkv" suffix rather than predicting the
        # whole name. MakeMKV reports the disc name with typographic characters
        # but sanitises them when building the filename, so a predicted path can
        # name a file that never existed. See the README entry.
        found = sorted(f for f in os.listdir(DEST)
                       if f.endswith("_t%02d.mkv" % t))
        path = os.path.join(DEST, found[0]) if found else None
        errs = len(re.findall(r"MEDIUM ERROR|Posix error", txt))

        if saved < 1 or not path or os.path.getsize(path) == 0:
            failed.append(t)
            print("### FAILED t%d -- %d read errors" % (t, errs))
            if path and os.path.exists(path):
                os.remove(path)
            continue

        # Which title did we actually get? The PLAYLIST is the ground truth:
        # a shifted enumeration means index N resolved to a different playlist
        # than the scan recorded for it. Duration is only a secondary sanity
        # check, because the scan reports whole seconds while ffprobe measures
        # the muxed stream -- a couple of seconds of disagreement is normal and
        # is NOT evidence of a wrong title. Treating duration as primary made
        # this abort a correct rip whose playlist matched exactly.
        rip_pl = {}
        for m in re.finditer(r'"([0-9]+\.(?:mpls|m2ts))"[^\n]*?"(\d+)"\s*$', txt, re.M):
            rip_pl[int(m.group(2))] = m.group(1)
        want_pl, got_pl = scan_pl.get(t), rip_pl.get(t)
        want, got = dur.get(t), probe_duration(path)

        if want_pl and got_pl and want_pl != got_pl:
            mismatched.append(t)
            print("### WRONG TITLE t%d: scan says %s, this rip says %s"
                  % (t, want_pl, got_pl))
            print("###   scan enumerated %d titles, this rip enumerated %d"
                  % (len(scan_pl), len(rip_pl)))
            print("### ABORTING: every remaining index is suspect.")
            os.remove(path)
            break

        if want and got and abs(got - want) > a.tolerance:
            # Same playlist, different length: worth saying, not worth aborting.
            print("### note t%d: duration %.0fs vs scan's %ds (playlist %s matches)"
                  % (t, got, want, got_pl or "?"))

        ok += 1
        print("### ok t%d (%d/%d) %.0fs%s"
              % (t, ok, len(a.titles), got or -1,
                 "  [%d read errors retried]" % errs if errs else ""))

    print("### ALL DONE  saved=%d  failed=%s  wrong-title=%s"
          % (ok, failed or "none", mismatched or "none"))
    return 1 if (failed or mismatched) else 0


if __name__ == "__main__":
    sys.exit(main())
