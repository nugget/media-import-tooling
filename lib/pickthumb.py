"""Pick a representative thumbnail frame for a video extra.

Strategy: skip the head (title cards/idents) and the tail (end credits), then let
ffmpeg's `thumbnail` filter choose the most representative frame in that window.
Reject frames that are near-black, blown out, or flat (a static card), and retry
in a later window if needed.

Usage:
    pickthumb.py SRC DST [WIDTH]
"""
import json, os, subprocess, sys

def duration(path):
    out = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                          "-of","json",path], capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    return float(json.loads(out)["format"]["duration"])

def stats(path):
    """mean luma, luma stddev, mean saturation for a single image."""
    out = subprocess.run(["ffmpeg","-hide_banner","-nostats","-i",path,
        "-vf","signalstats,metadata=print:file=-","-frames:v","1","-f","null","-"],
        capture_output=True, stdin=subprocess.DEVNULL, text=True).stdout
    g = {}
    for line in out.splitlines():
        line = line.strip()
        for k in ("YAVG","YLOW","YHIGH","SATAVG"):
            if line.startswith("lavfi.signalstats.%s=" % k):
                g[k] = float(line.split("=")[1])
    spread = g.get("YHIGH",0.0) - g.get("YLOW",0.0)
    return g.get("YAVG",0.0), spread, g.get("SATAVG",0.0)

def grab(src, dst, start, window, nframes=240, width=None):
    vf = "thumbnail=n=%d" % nframes
    if width: vf += ",scale=%d:-1" % width
    subprocess.run(["ffmpeg","-y","-v","error","-ss","%.2f"%start,"-t","%.2f"%window,
                    "-i",src,"-vf",vf,"-frames:v","1",dst], capture_output=True, stdin=subprocess.DEVNULL)
    return os.path.exists(dst)

def pick(src, dst, width=None):
    d = duration(src)
    # candidate windows, in order of preference: mid-early, mid, later, early
    spans = [(0.15,0.35),(0.35,0.55),(0.55,0.75),(0.08,0.15)]
    best = None
    for lo, hi in spans:
        start, window = d*lo, d*(hi-lo)
        if window < 2: continue
        if not grab(src, dst, start, window, width=width): continue
        y, dev, sat = stats(dst)
        ok = 28 <= y <= 210 and dev >= 60        # not black/blown, not a flat card
        # weight colour: a high-contrast B&W still otherwise beats live colour footage
        score = dev + sat*4.0 + (40 if ok else 0)
        if best is None or score > best[0]:
            best = (score, lo, hi, y, dev, sat, ok)
            keep = dst + ".keep"
            subprocess.run(["cp", dst, keep], capture_output=True, stdin=subprocess.DEVNULL)
    keep = dst + ".keep"
    if os.path.exists(keep):
        subprocess.run(["mv", keep, dst], capture_output=True, stdin=subprocess.DEVNULL)
    return best

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        raise SystemExit(0)
    if not 3 <= len(sys.argv) <= 4:
        raise SystemExit("usage: pickthumb.py SRC DST [WIDTH]")
    src, dst = sys.argv[1], sys.argv[2]
    w = int(sys.argv[3]) if len(sys.argv) > 3 else None
    r = pick(src, dst, w)
    print("%-52s window %.0f-%.0f%%  Y=%.0f dev=%.0f sat=%.0f  %s" % (
        os.path.basename(src)[:52], r[1]*100, r[2]*100, r[3], r[4], r[5],
        "ok" if r[6] else "BEST-EFFORT"))
