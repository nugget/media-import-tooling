import re, sys, collections
log, want = sys.argv[1], int(sys.argv[2])
st = collections.defaultdict(dict)
for line in open(log, encoding="utf-8", errors="replace"):
    m = re.match(r'SINFO:(\d+),(\d+),(\d+),\d+,"(.*)"$', line.strip())
    if m and int(m.group(1)) == want:
        st[int(m.group(2))][int(m.group(3))] = m.group(4)
# codes: 1=type 2=name 3=langcode 4=langname 5=codecid 6=codecshort 7=codeclong
# 13=bitrate 14=channels 19=resolution 30=descr 38=flags 39=? 42=?
print("%-4s %-10s %-22s %-14s %-8s %s" % ("s", "type", "codec", "lang", "ch/br", "flags/descr"))
for sid in sorted(st):
    d = st[sid]
    ty = d.get(1, "")
    if ty == "Subtitles":
        continue
    print("%-4d %-10s %-22s %-14s %-8s %s" % (
        sid, ty, d.get(6, "")[:22], d.get(4, "")[:14],
        (d.get(14, "") or "") + ("/" + d.get(13, "") if d.get(13) else ""),
        (d.get(30, "") or "") + " | " + (d.get(38, "") or "")))
print()
subs = [s for s in sorted(st) if st[s].get(1) == "Subtitles"]
forced = [s for s in subs if "forced" in (st[s].get(30, "") + st[s].get(38, "")).lower()]
print("subtitle entries: %d  (of which forced-only views: %d)  -> real streams: %d"
      % (len(subs), len(forced), len(subs) - len(forced)))
langs = collections.Counter(st[s].get(4, "?") for s in subs if s not in forced)
print("real subtitle langs:", dict(langs))
