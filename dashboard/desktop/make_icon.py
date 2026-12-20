"""The app icon: the logo (mcpb/icon.png) on a dark rounded square, 1024 px.

python make_icon.py <out.png>   (needs Pillow; PyInstaller turns the PNG into
the .icns of the Mac app / the .ico of Windows)
"""

import os
import sys

from PIL import Image, ImageDraw

SIZE, PAD, RADIUS = 1024, 100, 185          # Apple's grid: 824 px tile, ~22 % corner radius
BG = (23, 28, 34, 255)                      # --card of the dark theme

logo = Image.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mcpb", "icon.png")).convert("RGBA")
img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
ImageDraw.Draw(img).rounded_rectangle((PAD, PAD, SIZE - PAD, SIZE - PAD), RADIUS, fill=BG)
s = SIZE - 2 * PAD - 60
logo = logo.resize((s, s), Image.LANCZOS)
img.alpha_composite(logo, ((SIZE - s) // 2, (SIZE - s) // 2))
img.save(sys.argv[1])
