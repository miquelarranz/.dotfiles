#!/usr/bin/env python3
"""Turn design canvas screens into standalone HTML plus a PNG of each.

Usage: export.py <out-dir> <screen.html>...
Each input is written to <out-dir>/<same name>.html and .png (a .dc.html suffix becomes .html).
"""
import json
import pathlib
import re
import subprocess
import sys
import tempfile

RUNTIME = re.compile(r'<script[^>]*src="\./support\.js"[^>]*></script>|<script[^>]*type="text/x-dc"[^>]*>.*?</script>\n?', re.S)
NEEDS_RUNTIME = re.compile(r"\{\{|<sc-|<dc-import")


def size(html):
    """Canvas preview size, else the first fixed-size element, else desktop."""
    preview = re.search(r'"\$preview"\s*:\s*(\{[^}]*\})', html)
    if preview:
        value = json.loads(preview.group(1))
        return int(value["width"]), int(value["height"])
    fixed = re.search(r"width:(\d+)px;height:(\d+)px", html)
    return (int(fixed.group(1)), int(fixed.group(2))) if fixed else (1280, 820)


def main(out_dir, screens):
    out = pathlib.Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    failed = []
    for screen in map(pathlib.Path, screens):
        source = screen.read_text()
        width, height = size(source)
        html = RUNTIME.sub("", source)
        name = screen.name.removesuffix(".html").removesuffix(".dc")
        if NEEDS_RUNTIME.search(html):
            failed.append(f"{screen.name}: uses canvas templating, write it as static HTML first")
            continue
        target = out / f"{name}.html"
        target.write_text(html)
        png = out / f"{name}.png"
        png.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory() as profile:
            # Headless Chrome will not go narrower than 500 px, so frame the page at its real size.
            frame = pathlib.Path(profile) / "frame.html"
            frame.write_text(
                f'<body style="margin:0"><iframe src="{target.as_uri()}" '
                f'style="border:0;display:block;width:{width}px;height:{height}px"></iframe>'
            )
            subprocess.run(
                ["google-chrome" if sys.platform != "darwin" else "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "--headless=new", "--hide-scrollbars", f"--user-data-dir={profile}",
                 "--allow-file-access-from-files", "--virtual-time-budget=5000",
                 f"--window-size={max(width, 500)},{height}", f"--screenshot={png}", frame.as_uri()],
                check=True, capture_output=True, timeout=60,
            )
        if width < 500:
            crop(png, width, height)
        print(f"{name}: {width}x{height}")
    for line in failed:
        print(line, file=sys.stderr)
    return 1 if failed else 0


def crop(png, width, height):
    """Cut a PNG to its left `width` columns (8-bit RGB or RGBA, as Chrome writes them)."""
    import struct
    import zlib

    data = png.read_bytes()
    pos, idat, header = 8, b"", None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        header = chunk if kind == b"IHDR" else header
        idat += chunk if kind == b"IDAT" else b""
        pos += length + 12
    full, rows, depth, color = struct.unpack(">IIBB", header[:10])
    bpp = {2: 3, 6: 4}[color]
    raw, stride = zlib.decompress(idat), full * bpp
    # Every PNG row filter only looks left and up, so a left crop keeps the filtered bytes valid.
    cut = b"".join(raw[y * (stride + 1): y * (stride + 1) + 1 + width * bpp] for y in range(rows))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    png.write_bytes(data[:8] + chunk(b"IHDR", struct.pack(">II", width, rows) + header[8:])
                    + chunk(b"IDAT", zlib.compress(cut, 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2:]))
