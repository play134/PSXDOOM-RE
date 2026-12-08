#!/usr/bin/env python3
"""
extract_disc.py - extract the PSX Doom disc (bin/cue, MODE2/2352 + audio tracks) into the
layout PSXDOOM/GAME/PSXDOOMCD.xml expects (GAME/CD/...).

  python extract_disc.py "Z:/Arcade/PS1 Roms/Doom (USA)/Doom (USA).cue" ../PSXDOOM/GAME/CD

Data files come from the ISO9660 filesystem of track 1. Files whose extent lies in an audio
track (PSXDOOM/CDAUDIO/*.RAW) are written as raw 2352-byte CD-DA sectors starting at that
track's INDEX 01, which is what mkpsxiso's type="da" wants. XA/STR files (Form 2) are
written as 2336-byte sectors (subheader + data). Existing files are not overwritten.
"""
import os
import re
import struct
import sys

RAW = 2352


def parse_cue(path):
    base = os.path.dirname(path)
    tracks, cur_file = [], None
    for line in open(path, encoding="latin-1"):
        line = line.strip()
        m = re.match(r'FILE "(.+)" BINARY', line)
        if m:
            cur_file = os.path.join(base, m.group(1))
            continue
        m = re.match(r"TRACK (\d+) (\S+)", line)
        if m:
            tracks.append(dict(num=int(m.group(1)), mode=m.group(2), file=cur_file, index={}))
            continue
        m = re.match(r"INDEX (\d+) (\d+):(\d+):(\d+)", line)
        if m:
            mm, ss, ff = int(m.group(2)), int(m.group(3)), int(m.group(4))
            tracks[-1]["index"][int(m.group(1))] = (mm * 60 + ss) * 75 + ff
    lba = 0
    for t in tracks:
        t["sectors"] = os.path.getsize(t["file"]) // RAW
        t["start"] = lba                                  # disc LBA of the file's first sector
        t["data_start"] = lba + t["index"].get(1, 0)      # INDEX 01
        lba += t["sectors"]
    return tracks


class Disc:
    def __init__(self, tracks):
        self.t1 = tracks[0]
        self.f = open(self.t1["file"], "rb")

    def raw(self, lba):
        self.f.seek(lba * RAW)
        return self.f.read(RAW)

    def form1(self, lba):
        return self.raw(lba)[24:24 + 2048]


def walk(disc, lba, size, path, out):
    data = b"".join(disc.form1(lba + i) for i in range((size + 2047) // 2048))
    pos = 0
    while pos < len(data):
        ln = data[pos]
        if ln == 0:
            pos = (pos // 2048 + 1) * 2048   # rest of this sector is padding
            continue
        rec = data[pos:pos + ln]
        ext = struct.unpack_from("<I", rec, 2)[0]
        sz = struct.unpack_from("<I", rec, 10)[0]
        flags = rec[25]
        nlen = rec[32]
        name = rec[33:33 + nlen]
        pos += ln
        if name in (b"\x00", b"\x01"):
            continue
        name = name.decode("ascii").split(";")[0]
        # CD-XA system use area: attribute bits tell Form 2 / CD-DA files apart
        su = rec[33 + nlen + (1 - nlen % 2):]
        xa_attr = struct.unpack_from(">H", su, 4)[0] if len(su) >= 14 and su[6:8] == b"XA" else 0
        full = path + "/" + name if path else name
        if flags & 2:
            walk(disc, ext, sz, full, out)
        else:
            out.append(dict(path=full, lba=ext, size=sz, xa=xa_attr))


def main():
    cue, dest = sys.argv[1], sys.argv[2]
    tracks = parse_cue(cue)
    disc = Disc(tracks)
    pvd = disc.form1(16)
    assert pvd[1:6] == b"CD001", "no ISO9660 volume descriptor"
    root = pvd[156:156 + 34]
    files = []
    walk(disc, struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0], "", files)

    audio = [t for t in tracks if t["mode"] == "AUDIO"]
    written = skipped = 0
    for fi in files:
        out = os.path.join(dest, *fi["path"].split("/"))
        if os.path.exists(out):
            skipped += 1
            continue
        os.makedirs(os.path.dirname(out), exist_ok=True)
        lba = fi["lba"]
        trk = next((t for t in audio if t["start"] <= lba < t["start"] + t["sectors"]), None)
        if trk or fi["xa"] & 0x4000:
            # CD-DA: the whole track from INDEX 01 on, as raw sectors
            trk = trk or next(t for t in audio if t["start"] <= lba < t["start"] + t["sectors"])
            with open(trk["file"], "rb") as src, open(out, "wb") as dst:
                src.seek(trk["index"].get(1, 0) * RAW)
                dst.write(src.read())
            kind = "audio track %d" % trk["num"]
        elif fi["xa"] & 0x1000:
            # Form 2 (STR/XA): 2336 bytes per sector (subheader + data + EDC)
            n = (fi["size"] + 2047) // 2048
            with open(out, "wb") as dst:
                for i in range(n):
                    dst.write(disc.raw(lba + i)[16:16 + 2336])
            kind = "form2"
        else:
            with open(out, "wb") as dst:
                left = fi["size"]
                i = 0
                while left > 0:
                    chunk = disc.form1(lba + i)[:min(2048, left)]
                    dst.write(chunk)
                    left -= len(chunk)
                    i += 1
            kind = "data"
        written += 1
        print("%-34s %9d  %s" % (fi["path"], os.path.getsize(out), kind))
    print("written %d, already present %d" % (written, skipped))


if __name__ == "__main__":
    main()
