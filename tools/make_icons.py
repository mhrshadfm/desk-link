"""Generates the Desk Link icon for the PC app, the web client and Android."""
import os
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 1024


def gradient(size, c1, c2):
    import numpy as np
    yy, xx = np.mgrid[0:size, 0:size]
    t = ((xx + yy) / (2 * (size - 1)))[..., None]
    arr = np.array(c1)[None, None, :] + (np.array(c2) - np.array(c1))[None, None, :] * t
    return Image.fromarray(arr.astype("uint8"), "RGB")


def glyph(size, color=(255, 255, 255, 255)):
    """Monitor with a phone in front of it."""
    k = size / 1024
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = int(46 * k)
    # monitor
    d.rounded_rectangle([170 * k, 230 * k, 780 * k, 630 * k], radius=int(48 * k), outline=color, width=w)
    d.rectangle([430 * k, 630 * k, 520 * k, 720 * k], fill=color)
    d.rounded_rectangle([330 * k, 705 * k, 620 * k, 760 * k], radius=int(26 * k), fill=color)
    # phone (cut-out ring so it reads on top of the monitor)
    ring = [610 * k, 420 * k, 860 * k, 840 * k]
    d.rounded_rectangle([ring[0] - 30 * k, ring[1] - 30 * k, ring[2] + 30 * k, ring[3] + 30 * k],
                        radius=int(70 * k), fill=(0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([ring[0] - 30 * k, ring[1] - 30 * k, ring[2] + 30 * k, ring[3] + 30 * k],
                         radius=int(70 * k), fill=255)
    im.putalpha(Image.composite(Image.new("L", (size, size), 0), im.getchannel("A"), mask))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(ring, radius=int(50 * k), fill=color)
    d.rounded_rectangle([ring[0] + 26 * k, ring[1] + 50 * k, ring[2] - 26 * k, ring[3] - 70 * k],
                        radius=int(16 * k), fill=(70, 90, 230, 255))
    d.ellipse([725 * k, 790 * k, 745 * k, 810 * k], fill=(70, 90, 230, 255))
    return im


def app_icon(size=S, rounded=True):
    bg = gradient(size, (76, 110, 255), (150, 84, 255)).convert("RGBA")
    if rounded:
        m = Image.new("L", (size, size), 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255)
        bg.putalpha(m)
    g = glyph(size)
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow.putalpha(g.getchannel("A").point(lambda v: v * 0.35))
    shadow = shadow.filter(ImageFilter.GaussianBlur(size / 60))
    out = Image.alpha_composite(bg, shadow.transform((size, size), Image.AFFINE, (1, 0, 0, 0, 1, -size // 80)))
    return Image.alpha_composite(out, g)


def main():
    big = app_icon()
    assets = os.path.join(ROOT, "pc", "assets")
    os.makedirs(assets, exist_ok=True)
    big.resize((256, 256), Image.LANCZOS).save(os.path.join(assets, "desklink.png"))
    big.save(os.path.join(assets, "desklink.ico"),
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    web = os.path.join(ROOT, "web")
    os.makedirs(web, exist_ok=True)
    big.resize((192, 192), Image.LANCZOS).save(os.path.join(web, "icon-192.png"))
    big.resize((512, 512), Image.LANCZOS).save(os.path.join(web, "icon-512.png"))

    res = os.path.join(ROOT, "android", "res")
    dens = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}
    square = gradient(1024, (76, 110, 255), (150, 84, 255)).convert("RGBA")
    rounded = app_icon(rounded=True)
    for name, f in dens.items():
        d = os.path.join(res, "mipmap-" + name)
        os.makedirs(d, exist_ok=True)
        n = int(48 * f)
        # legacy launcher icon (rounded) and adaptive foreground (108dp canvas, glyph in safe zone)
        rounded.resize((n, n), Image.LANCZOS).save(os.path.join(d, "ic_launcher.png"))
        fg_size = int(108 * f)
        fg = Image.new("RGBA", (fg_size, fg_size), (0, 0, 0, 0))
        gl = glyph(1024).resize((int(fg_size * 0.62), int(fg_size * 0.62)), Image.LANCZOS)
        off = (fg_size - gl.width) // 2
        fg.alpha_composite(gl, (off, off))
        fg.save(os.path.join(d, "ic_launcher_foreground.png"))
        square.resize((fg_size, fg_size), Image.LANCZOS).save(os.path.join(d, "ic_launcher_background.png"))
    print("icons written")


if __name__ == "__main__":
    main()
