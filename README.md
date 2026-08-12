# media-import-tooling

Helpers for turning MakeMKV rips into a well-formed media library: identifying
what every title on a disc actually is, naming and flagging audio and subtitle
tracks, and generating thumbnails for extras.

These are small, single-purpose scripts meant to be run by hand while working a
disc. Nothing here is a pipeline — the judgement calls stay with the operator.

## Which media server?

Built and used against **Jellyfin**, and the library-layout advice here reflects
that. But most of what these scripts do happens *below* the media server: they
read discs, and they write names and flags into Matroska headers with
`mkvpropedit`. A track labelled `Commentary by Ben Affleck and Chris Terrio` and
flagged `flag-commentary` reads correctly in Jellyfin, Plex, Emby, Kodi, VLC and
anything else that understands Matroska, because the metadata lives in the file
rather than in a server's database.

So if you are running something else, the identification and tagging tools should
work unchanged. What differs is the layout around the files:

| | Jellyfin / Emby | Plex |
|---|---|---|
| Extras | `extras/`, plus typed folders (`interviews/`, `featurettes/`, …) | typed folders (`Featurettes/`, `Interviews/`, …) or `-behindthescenes` filename suffixes |
| Trailers | `trailers/` | `Trailers/` or `-trailer` suffix |
| Alternate cuts | labelled files in one folder | `Movie (Year) {edition-Extended}.mkv` |
| Extra thumbnails | `<basename>.jpg` beside the video | handled by the server; sidecars are ignored |

Patches that make the layout side configurable for other servers are welcome. The
per-file work needs no such accommodation — it is already portable.

## Requirements

`ffmpeg` / `ffprobe`, `mkvtoolnix` (`mkvpropedit`, `mkvmerge`), Python 3. No
third-party Python packages; `numpy` is deliberately not used so the scripts run
anywhere.

## The scripts

| Script | What it answers |
|---|---|
| `lib/scan_titles.py` | What's on this disc? Parses a `makemkvcon info` log into a title table sorted by runtime. |
| `lib/scan_streams.py` | What's in one title? Per-stream detail from the same log, with the subtitle forced-only count subtracted. |
| `lib/probe_mkv.py` | What's in the finished file? Stream list with names, languages and flags. |
| `lib/audio_identify.py` | Is this unnamed track a commentary, descriptive audio, a dub, or a lossy companion core? |
| `lib/subtitle_inspect.py` | Is this subtitle track full or forced, and is it SDH? |
| `lib/pickthumb.py` | Pick a representative thumbnail frame for an extra. |

Typical run against a disc:

```bash
makemkvcon -r --cache=512 --minlength=15 info disc:0 > scan.log
python3 lib/scan_titles.py scan.log            # pick the feature, spot duplicates
python3 lib/scan_streams.py scan.log 4         # inspect the feature's streams
# ...rip...
python3 lib/probe_mkv.py feature.mkv
python3 lib/audio_identify.py feature.mkv --main 0:a:0 \
        --candidates 0:a:2 0:a:18 --controls 0:a:3 0:a:5
python3 lib/subtitle_inspect.py feature.mkv --list
```

## Things that have burned us

Recorded because each one cost real time or produced a wrong answer.

**MakeMKV subtitle scan counts are not stream counts.** The scan adds a derived
`(forced only)` entry for streams containing forced segments, so scan totals
exceed real counts — but not by a clean factor. Guardians Vol. 3: 14 → 7 (all
paired). The Untouchables 4K: 52 → 34 (only 18 paired). Argo 4K: 64 → 40. Compare
against the *finished file*, never arithmetic on the scan. Never re-rip on a raw
count mismatch.

**Discs expose the feature twice.** Usually a playlist (with chapters) and a bare
`.m2ts` (without). Rip the playlist. But check the streams before assuming: on the
Argo Blu-ray the second copy carried a **DTS Express** track, which is the
secondary-audio codec — that copy was the picture-in-picture playlist, not a bare
duplicate.

**A failed phase-inversion null does not mean unrelated content.** Descriptive
audio is a *different mix* of the same film, so it cannot cancel even though it
contains the film. Use envelope correlation plus the silent-gap lift, and always
run known dubs as controls. See the table in `audio_identify.py`.

**Envelope correlation measures timing, not content.** A foreign dub correlates
*highly* with the original because dubbed dialogue lands where the original
dialogue was. It is the lift in the film's silent gaps that separates dub from
descriptive audio.

**Lossy cores are exposed as separate selectable tracks.** DTS-HD MA carries a DTS
core, TrueHD carries an AC-3 core. Name the core identically to its parent so the
player doesn't offer a mix that isn't distinct. When channel counts differ (7.1
TrueHD with a 5.1 AC-3 companion), say "companion" explicitly rather than
mislabelling the channel count.

**PGS emits two packets per subtitle.** A display segment carrying the bitmap,
then a small "clear screen" segment ending it. Counting every packet roughly
doubles the apparent cue count, and picking timestamps without filtering lands on
clear segments, which render nothing at all. Filter to packets over ~1 KB.

**Subtitles sit in the letterbox bar.** On scope films a crop of the lower third
misses them entirely. Render full frames.

**Extras open on black.** Nearly every disc extra begins with black or an ident,
so a player generating its own thumbnail gets nothing useful. `pickthumb.py`
skips the head and tail and scores candidates; write the result as a `.jpg`
sidecar beside the video.

**`signalstats` has no `YDEV`.** It emits `YLOW`/`YHIGH`/`YDIF`. Asking for a
metric that doesn't exist silently yields zero and any gate built on it passes
nothing.

**Bracketed paths break shell globbing.** `[tmdbid-120]` is a character class, so
Python's `glob.glob`, and `sed`/parameter expansion in shell, all silently return
nothing. Use `os.listdir` and pass paths as arguments.

## Jellyfin notes

These are Jellyfin-specific; skip them if you run something else.

Extras cannot own NFO metadata (upstream closed as not-planned), so descriptions
have to be pushed through the API and written as sidecars separately. Images *are*
picked up from `<basename>.jpg` beside the video via the local image provider.

**Jellyfin 12.0** disables legacy API authorization. Only the `Authorization`
header with the `MediaBrowser` scheme and the **`ApiKey`** query parameter (capital
A, capital K) survive; the lowercase `api_key` parameter and the `X-Emby-*`
headers are rejected. Also: auto-resolved alternate versions are dropped on
upgrade and a **full library scan is required** afterwards to rebuild them.

## License

MIT — see [LICENSE](LICENSE).
