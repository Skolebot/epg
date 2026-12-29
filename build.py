#!/usr/bin/env python3
"""Build one small daily TV guide whose channel ids match the IPTV-org playlists."""
import gzip, os, re, shutil, sys, tempfile, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

OUT = sys.argv[1] if len(sys.argv) > 1 else "guide.xml.gz"
PREVIOUS = os.environ.get("PREVIOUS_GUIDE", "")
LOCAL = os.environ.get("LOCAL_SOURCES", "")  # folder with test copies
MJH = "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/"
ORG = "https://raw.githubusercontent.com/iptv-org/iptv/gh-pages/countries/"
EPGSHARE = "https://epgshare01.online/epgshare01/"
PLAYLISTS = {"dk": ORG + "dk.m3u", "us": ORG + "us.m3u"}
GUIDES = [  # (name, url, countries it may match by name)
    ("PlutoTV_dk", MJH + "PlutoTV/dk.xml.gz", {"dk"}),
    ("PlutoTV_us", MJH + "PlutoTV/us.xml.gz", {"us"}),
    ("SamsungTVPlus_us", MJH + "SamsungTVPlus/us.xml.gz", {"us"}),
    ("Plex_us", MJH + "Plex/us.xml.gz", {"us"}),
    ("Roku_all", MJH + "Roku/all.xml.gz", {"us"}),
    ("PBS_all", MJH + "PBS/all.xml.gz", {"us"}),
    ("acid_us", "https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/guide.xml.gz", {"us"}),
    ("US2", EPGSHARE + "epg_ripper_US2.xml.gz", {"us"}),
    ("US_LOCALS1", EPGSHARE + "epg_ripper_US_LOCALS1.xml.gz", {"us"}),
    ("DK1", EPGSHARE + "epg_ripper_DK1.xml.gz", {"dk"}),
]
# Danish guide id -> playlist id. All other Danish guide channels keep their own id.
DANISH = {
    "dr1.dk": "dr1.dk@sd", "dr2.dk": "dr2.dk@sd", "dr.ramasjang.dk": "drramasjang.dk@sd",
    "drtv.dk": "drtv.dk@sd", "tv.2/bornholm.dk": "tv2bornholm.dk@sd", "tv.2/fyn.dk": "tv2fyn.dk@sd",
    "folketinget.dk": "tvfromthedanishparliament.dk@sd",
    "kanal.hovedstaden/tegnsprog.dk": "kanalhovedstaden.dk@sd",
}
NOW = datetime.now(timezone.utc)
START, END = NOW - timedelta(hours=4), NOW + timedelta(hours=44)
FILLER = re.compile(r"^(no data|no game today|no event today|to be announced)$|[-–] next: ", re.I)


def fetch(name, url):
    """Return an open file, so the 55 MB station guide never sits in memory."""
    if LOCAL:
        return open(os.path.join(LOCAL, name), "rb")
    req = urllib.request.Request(url, headers={"User-Agent": "personal-epg/1.0"})
    tmp = tempfile.TemporaryFile()
    with urllib.request.urlopen(req, timeout=180) as r:
        shutil.copyfileobj(r, tmp)
    tmp.seek(0)
    return tmp


def when(value):
    m = re.match(r"(\d{14})\s*([+-]\d{4})?", value or "")
    if not m:
        return None
    return datetime.strptime(m[1] + (m[2] or "+0000"), "%Y%m%d%H%M%S%z")


def norm(name):
    name = re.sub(r"\s*[\[(][^\])]*[\])]", "", name).replace("&", "and")
    name = re.sub(r"\b(DK|US|HD|East|TV|Channel)\b", "", name, flags=re.I)
    return re.sub(r"[^a-z0-9]", "", name.lower())


def callsign(text):
    m = re.match(r"([KW][A-Z]{2,3})(?:TV|DT|CD|LD|LP|HD|D)?\d?$", re.sub(r"[-. ]", "", text))
    return m[1] if m else None


def read_guide(file, wanted=None):
    channels, programmes = {}, {}
    events = ET.iterparse(gzip.open(file), events=("start", "end"))
    _, root = next(events)
    for event, e in events:
        if event != "end" or e.tag not in ("channel", "programme"):
            continue
        if e.tag == "channel":
            labels = [d.text for d in e.findall("display-name") if d.text]
            if wanted is None or wanted & station_codes([e.get("id").split(".")[0], *labels]):
                icon = e.find("icon")
                channels[e.get("id")] = (labels, icon.get("src") if icon is not None else None)
        elif e.get("channel") in channels:
            a, b = when(e.get("start")), when(e.get("stop"))
            title = (e.findtext("title") or "").strip()
            if a and b and a < b and b > START and a < END and title and not FILLER.search(title):
                extra = [(t, (e.findtext(t) or "").strip()[:n]) for t, n in
                         (("sub-title", 120), ("desc", 240), ("category", 40))]
                programmes.setdefault(e.get("channel"), []).append((a, b, title, extra))
        root.clear()
    return channels, programmes


def station_codes(texts):
    return {c for t in texts for c in map(callsign, [t, *t.split()]) if c}


def read_playlist(text):
    seen, meta = {}, None
    for line in map(str.strip, text.splitlines()):
        if line.startswith("#EXTINF"):
            meta = line
        elif line and not line.startswith("#") and meta:
            name = meta.rsplit('",', 1)[-1]
            attr = lambda k: (re.search(k + r'="([^"]*)"', meta) or [None, ""])[1]
            seen.setdefault((attr("tvg-id") or name).strip().lower(),
                            (attr("tvg-id"), name, attr("tvg-logo"), line))
            meta = None
    return seen


def main():
    lists = {c: read_playlist(fetch(c + ".m3u", u).read().decode("utf-8")) for c, u in PLAYLISTS.items()}
    # "Fox.us@KTTV" names the station after the @, "KCAT.us@SD" before the dot.
    station = {}
    for key, (tvg, *_rest) in lists["us"].items():
        base, _, feed = tvg.partition("@")
        station[key] = callsign(feed) or callsign(base.split(".")[0])
    guides = []
    for name, url, countries in GUIDES:
        try:
            wanted = {c for c in station.values() if c} if name == "US_LOCALS1" else None
            guides.append((name, countries, *read_guide(fetch(name + ".xml.gz", url), wanted)))
            print(name, len(guides[-1][3]), "channels with programmes")
        except Exception as e:
            print(f"WARNING {name} skipped: {e!r}")
    result, stats = {}, {}
    for country, entries in lists.items():
        names, calls = {}, {}
        for g, (gname, countries, chans, progs) in enumerate(guides):
            if country not in countries:
                continue
            for cid, (labels, _) in chans.items():
                if cid not in progs:
                    continue
                if gname == "US_LOCALS1":
                    for code in station_codes([cid.split(".")[0], *labels]):
                        # Prefer the main channel (KAAL-DT) over subchannels (KAAL-DT2).
                        if code not in calls or not re.search(r"\d", cid.split(".")[0]):
                            calls[code] = (g, cid)
                    continue
                for label in labels:
                    short = 1 if gname == "US2" else 3
                    if len(norm(label)) > short and "pacific" not in label.lower() \
                            and not re.match(r"(UK|CA|MX) - ", labels[0]):
                        names.setdefault(norm(label), (g, cid))
        hit = 0
        for key, (tvg, name, logo, link) in entries.items():
            found = None
            direct = re.search(r"jmp2\.uk/[a-z]+-([^./?]+)", link)
            if direct:
                found = next(((g, direct[1]) for g, x in enumerate(guides) if direct[1] in x[3]), None)
            if not found and country == "us" and station[key]:
                found = calls.get(station[key])
            elif not found:
                found = names.get(norm(name))
            if found:
                g, cid = found
                label = re.sub(r"\s*[\[(](\d+p|Geo-blocked|Not 24/7)[\])]", "", name).strip()
                result[key] = (label, logo, guides[g][3][cid])
                hit += 1
        stats[country] = (hit, len(entries))
    for gname, _, chans, progs in guides:
        if gname == "DK1":
            for cid, items in progs.items():
                labels, icon = chans[cid]
                key = DANISH.get(cid.lower(), cid.lower())
                if key not in result and "test" not in key:
                    result[key] = ((labels or [cid])[0], icon, items)
    for c, (hit, _) in list(stats.items()):
        stats[c] = (sum(k in result for k in lists[c]), len(lists[c]))
    old = 0
    if PREVIOUS and os.path.exists(PREVIOUS):
        chans, progs = read_guide(PREVIOUS)
        for cid, items in progs.items():
            if cid not in result:
                result[cid] = (chans[cid][0][0], chans[cid][1], items)
                old += 1

    tv = ET.Element("tv", {"generator-info-name": "personal-epg"})
    for cid, (label, icon, _) in result.items():
        c = ET.SubElement(tv, "channel", id=cid)
        ET.SubElement(c, "display-name").text = label
        if icon:
            ET.SubElement(c, "icon", src=icon)
    total = 0
    for cid, (_, _, items) in result.items():
        last = None
        for a, b, title, extra in sorted(items, key=lambda x: x[0]):
            if last and a < last:
                continue
            last = b
            total += 1
            fmt = lambda t: t.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S +0000")
            e = ET.SubElement(tv, "programme", start=fmt(a), stop=fmt(b), channel=cid)
            ET.SubElement(e, "title").text = title
            for tag, value in extra:
                if value:
                    ET.SubElement(e, tag).text = value
    if len(result) < 100:
        sys.exit("Too few channels, keeping the previous guide")
    xml = ET.tostring(tv, encoding="utf-8", xml_declaration=True)
    with gzip.open(OUT, "wb") as f:
        f.write(xml)
    print("matched", stats, "| channels", len(result), "| kept from before", old,
          "| programmes", total, "| MB", round(len(xml) / 1e6, 1), "zipped", round(os.path.getsize(OUT) / 1e6, 2))


main()
