"""Вырезка куска снимка: python crop.py <png> <y0> <y1> <out> [x0 x1]"""
import sys
from PIL import Image
im = Image.open(sys.argv[1])
x0, x1 = (int(sys.argv[5]), int(sys.argv[6])) if len(sys.argv) > 6 else (0, im.width)
im.crop((x0, int(sys.argv[2]), x1, min(int(sys.argv[3]), im.height))).save(sys.argv[4])
