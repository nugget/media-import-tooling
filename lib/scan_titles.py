"""What's on this disc? A title table from a `makemkvcon info` log, by runtime.

Usage:
    scan_titles.py LOG
"""
import re, sys, collections

if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
    print(__doc__.strip())
    raise SystemExit(0)
if len(sys.argv) != 2:
    raise SystemExit("usage: scan_titles.py LOG")
log = sys.argv[1]
titles = collections.defaultdict(dict)
streams = collections.defaultdict(lambda: collections.defaultdict(dict))
for line in open(log, encoding="utf-8", errors="replace"):
    m = re.match(r'TINFO:(\d+),(\d+),\d+,"(.*)"$', line.strip())
    if m:
        titles[int(m.group(1))][int(m.group(2))] = m.group(3); continue
    m = re.match(r'SINFO:(\d+),(\d+),(\d+),\d+,"(.*)"$', line.strip())
    if m:
        streams[int(m.group(1))][int(m.group(2))][int(m.group(3))] = m.group(4)
def hms(s):
    try:
        p = [int(x) for x in s.split(":")]
        return p[0]*3600 + p[1]*60 + p[2]
    except Exception:
        return 0
rows = [(t, titles[t].get(9,"?"), hms(titles[t].get(9,"")), titles[t].get(10,"?"),
         titles[t].get(27,"?"), titles[t].get(8,"?")) for t in sorted(titles)]
rows.sort(key=lambda r: -r[2])
print("%-4s %-10s %-9s %-6s %-30s %s" % ("t","duration","size","chaps","source","streams"))
for t, dur, secs, size, fn, ch in rows:
    v = a = s = 0
    for sid, sd in streams[t].items():
        ty = sd.get(1, "")
        v += ty == "Video"; a += ty == "Audio"; s += ty == "Subtitles"
    print("%-4d %-10s %-9s %-6s %-30s v%d a%d s%d" % (t, dur, size, ch, fn, v, a, s))
