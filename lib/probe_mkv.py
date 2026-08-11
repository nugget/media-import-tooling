import json, subprocess, sys
f = sys.argv[1]
j = json.loads(subprocess.run(["ffprobe","-v","error","-show_entries",
    "stream=index,codec_type,codec_name,profile,channels,width,height,bit_rate:"
    "stream_tags=title,language:"
    "stream_disposition=default,forced,comment,hearing_impaired,visual_impaired",
    "-of","json",f], capture_output=True, text=True).stdout)
for s in j["streams"]:
    t = s.get("tags", {}); d = s.get("disposition", {})
    fl = "".join(c for c, k in (("D","default"),("F","forced"),("C","comment"),
                                ("H","hear"),("V","vis")) if d.get(k))
    ct = s["codec_type"]
    if ct == "video":   ex = "%sx%s" % (s.get("width"), s.get("height"))
    elif ct == "audio":
        br = s.get("bit_rate"); br = "%dk" % (int(br)//1000) if br else "-"
        ex = "%sch %s" % (s.get("channels"), br)
    else:               ex = ""
    print("%3d %-8s %-10s %-14s %-12s %3s %-4s %s" % (
        s["index"], ct, s["codec_name"], (s.get("profile") or "")[:14], ex,
        t.get("language","und"), fl, t.get("title","")))
