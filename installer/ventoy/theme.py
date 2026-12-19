#!/usr/bin/env python3
"""Draws the pictures of the HeapOS theme for the Ventoy menu (the look of lib/grub-theme.nix).
Usage: theme.py OUTPUT_DIR LOGO_PNG. Fonts are made separately with grub-mkfont, see README."""
import os
import sys

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
out, logo = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)

wall = Image.open(os.path.join(HERE, "../../assets/wallpapers/grand-canyon-evening.jpg")).convert("RGB")
scale = max(1920 / wall.width, 1080 / wall.height)
wall = wall.resize((round(wall.width * scale), round(wall.height * scale)))
left, top = (wall.width - 1920) // 2, (wall.height - 1080) // 2
wall = wall.crop((left, top, left + 1920, top + 1080)).filter(ImageFilter.GaussianBlur(9))
ImageEnhance.Brightness(wall).enhance(0.45).save(os.path.join(out, "background.png"))

Image.open(logo).convert("RGBA").resize((132, 132)).save(os.path.join(out, "logo.png"))

for name, colour in (("item", (255, 255, 255, 38)), ("select", (10, 132, 255, 238))):
    big = Image.new("RGBA", (192, 192))
    ImageDraw.Draw(big).rounded_rectangle((0, 0, 191, 191), 60, fill=colour)
    card = big.resize((48, 48), Image.LANCZOS)
    parts = ("nw", "n", "ne", "w", "c", "e", "sw", "s", "se")
    for index, part in enumerate(parts):
        x, y = index % 3 * 16, index // 3 * 16
        card.crop((x, y, x + 16, y + 16)).save(os.path.join(out, "%s_%s.png" % (name, part)))
