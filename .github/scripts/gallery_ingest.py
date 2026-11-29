"""NoJI 디지털 에셋 갤러리 — 드라이브에서 들어온 파일을 전시 항목으로 만든다.

Apps Script(드라이브 감시)가 gallery/inbox/ 에 올린 것:
  <driveId>.json  메타 {drive_id, name, mime, size, created, room?, too_big?}
  <driveId>.bin   파일 본문 (힉스필드 생성물이 아니고 25MB 이하일 때만)

힉스필드 생성물(hf_YYYYMMDD_HHMMSS_<uuid>.ext)은 본문 없이 메타만 오고,
원본은 힉스필드 CDN에서 받는다. 처리한 inbox 파일은 지운다.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "gallery")
INBOX = ROOT / "inbox"
MANIFEST = ROOT / "manifest.json"
HF_BASE = "https://d8j0ntlcm91z4.cloudfront.net/user_3L600wnrbnMa65bVXmQ9QzlYP3R/"
PAGES = "https://juno99zz-arkt.github.io/agent-hub/gallery/"
HF_RE = re.compile(r"^hf_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})\d{2}_[0-9a-f-]{36}\.(mp4|mov|webm|png|jpe?g|webp)$", re.I)
VIDEO = {"mp4", "mov", "webm", "m4v"}
IMAGE = {"png", "jpg", "jpeg", "webp", "gif"}
ROOM = {"video": 8, "image": 9, "html": 10}
ID_SAFE = re.compile(r"^[A-Za-z0-9_-]{10,80}$")


def run(*cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout.strip().split("\n")[0]
    w, h = out.split(",")[:2]
    return int(w), int(h)


def ratio(w, h):
    r = w / h
    for name, v in [("16:9", 16 / 9), ("9:16", 9 / 16), ("1:1", 1), ("3:2", 1.5), ("2:3", 2 / 3), ("4:3", 4 / 3), ("3:4", 0.75), ("21:9", 21 / 9)]:
        if abs(r - v) < 0.04:
            return name
    return f"{w}x{h}"


def html_poster(src, dst):
    js = (
        "const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();"
        "const p=await b.newPage({viewport:{width:1312,height:816}});"
        f"await p.goto('file://{src.resolve()}');await p.waitForTimeout(2500);"
        "const s=await p.$('#stage');"
        f"if(s)await s.screenshot({{path:'{dst}'}});else await p.screenshot({{path:'{dst}'}});"
        "await b.close();})();"
    )
    subprocess.run(["node", "-e", js], check=True)


def main():
    m = json.loads(MANIFEST.read_text())
    handled = set(m["handled"])
    metas = sorted(INBOX.glob("*.json"))
    if not metas:
        print("inbox 비어 있음")
        return
    for d in ("posters", "previews", "html", "files"):
        (ROOT / d).mkdir(exist_ok=True)
    tmp = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "gal"
    tmp.mkdir(parents=True, exist_ok=True)
    added = skipped = 0

    for meta_path in metas:
        meta = json.loads(meta_path.read_text())
        did = str(meta.get("drive_id", ""))
        name = str(meta.get("name", ""))
        body = INBOX / f"{did}.bin"
        try:
            if not ID_SAFE.match(did):
                raise ValueError("drive_id 형식 오류")
            if did in handled:
                raise ValueError("이미 처리됨")
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            hf = HF_RE.match(name)
            kind = "video" if ext in VIDEO else "image" if ext in IMAGE else "html" if ext in ("html", "htm") else None
            if kind is None:
                raise ValueError(f"지원하지 않는 형식 .{ext}")
            if meta.get("too_big"):
                raise ValueError("25MB 초과 (힉스필드 생성물이 아님)")

            i = int(m["next_id"])
            src = tmp / f"{i}.{ext}"
            if hf:
                urllib.request.urlretrieve(HF_BASE + name, src)
                url = HF_BASE + name
            elif body.exists():
                src.write_bytes(body.read_bytes())
                url = None
            else:
                raise ValueError("파일 본문 없음")

            poster = ROOT / "posters" / f"{i}.webp"
            item = {"i": i, "h": ROOM[kind], "k": kind, "d": did, "added": meta.get("created") or ""}
            if kind == "video":
                w, h = probe(src)
                png = tmp / f"{i}.png"
                run("ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", "1", "-i", str(src), "-frames:v", "1",
                    "-vf", "scale='if(gt(iw,ih),960,-2)':'if(gt(iw,ih),-2,960)'", str(png))
                run("convert", str(png), "-quality", "78", str(poster))
                run("ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src), "-t", "10", "-an",
                    "-vf", "scale='if(gt(iw,ih),-2,480)':'if(gt(iw,ih),480,-2)'", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "30", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(ROOT / "previews" / f"{i}.mp4"))
                item["preview"] = f"previews/{i}.mp4"
                item["ar"] = ratio(w, h)
            elif kind == "image":
                run("convert", f"{src}[0]", "-resize", "1280x1280>", "-quality", "80", str(poster))
                w, h = probe(poster)
                item["ar"] = ratio(w, h)
            else:
                (ROOT / "html" / f"{i}.html").write_bytes(src.read_bytes())
                png = tmp / f"{i}.png"
                html_poster(ROOT / "html" / f"{i}.html", png)
                run("convert", str(png), "-resize", "960x", "-quality", "80", str(poster))
                item["ar"] = "16:9"
            item["poster"] = f"posters/{i}.webp"

            if hf:
                y, mo, dd, hh, mi = hf.group(1, 2, 3, 4, 5)
                item["n"] = f"{int(mo)}/{int(dd)} {hh}:{mi} " + ("생성 영상" if kind == "video" else "생성 이미지")
                item["m"] = "Seedance (Higgsfield)" if kind == "video" else "Higgsfield 이미지"
                item["u"] = url
            else:
                stem = name.rsplit(".", 1)[0]
                item["n"] = re.sub(r"[_]+", " ", stem).strip()[:60] or f"에셋 {i}"
                item["m"] = "HTML 모션그래픽" if kind == "html" else "드라이브 업로드"
                if kind == "html":
                    item["u"] = f"html/{i}.html"
                else:
                    keep = ROOT / "files" / f"{i}.{ext}"
                    keep.write_bytes(src.read_bytes())
                    item["u"] = PAGES + f"files/{i}.{ext}"

            m["items"].append(item)
            m["next_id"] = i + 1
            added += 1
            print(f"추가 {i} {kind} {name}")
        except Exception as e:  # 한 파일 실패가 나머지를 막지 않게
            skipped += 1
            print(f"건너뜀 {did} {name}: {e}")
        handled.add(did)
        m["handled"] = sorted(handled)
        meta_path.unlink(missing_ok=True)
        body.unlink(missing_ok=True)

    MANIFEST.write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n")
    print(f"완료: 추가 {added} · 건너뜀 {skipped}")


if __name__ == "__main__":
    main()
