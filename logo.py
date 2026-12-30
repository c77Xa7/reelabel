"""Draws the Reelabel logo: a film reel with a label stuck across it. Makes logo.svg and reelabel.ico from the same numbers."""
import math; from PIL import Image, ImageDraw
INK, AMBER, PAPER = '#16181d', '#ffbe2e', '#fff8e6'
def shapes(small):
    r = 41; holes = [(50 + 23.5 * math.cos(math.radians(a)), 50 + 23.5 * math.sin(math.radians(a)), 9.6 if small else 8.8) for a in ((-90, 180 + 30 - 4, -30 + 4) if small else (-90, -162, -18))]
    return r, holes
def svg():
    r, h = shapes(False); c = ''.join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{q}" fill="{INK}"/>' for x, y, q in h)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" rx="21" fill="{INK}"/><circle cx="50" cy="50" r="{r}" fill="{AMBER}"/>{c}<circle cx="50" cy="50" r="3.6" fill="{INK}"/>'
            f'<g transform="rotate(-8 50 68)"><rect x="2" y="55" width="96" height="29" rx="5" fill="{INK}"/><rect x="6" y="59" width="88" height="21" rx="2.5" fill="{PAPER}"/><path d="M14 66.2h47M14 73.2h30" stroke="{INK}" stroke-width="3.6" stroke-linecap="round"/><circle cx="83" cy="69.5" r="3.6" fill="{INK}"/></g></svg>')
def png(size):
    k = 1600 / 100; im = Image.new('RGBA', (1600, 1600)); d = ImageDraw.Draw(im); small = size < 40; r, h = shapes(small)
    dot = lambda x, y, q, c, dd: dd.ellipse([(x - q) * k, (y - q) * k, (x + q) * k, (y + q) * k], fill=c)
    d.rounded_rectangle([0, 0, 1599, 1599], 21 * k, INK); dot(50, 50, 45 if small else r, AMBER, d)
    for x, y, q in h: dot(x, y, q, INK, d)
    if not small: dot(50, 50, 3.6, INK, d)
    lab = Image.new('RGBA', im.size); l = ImageDraw.Draw(lab); box = lambda a, b, c, e, q, f: l.rounded_rectangle([a * k, b * k, c * k, e * k], q * k, f)
    if small: box(-4, 52, 104, 88, 4, INK); box(2, 58, 98, 82, 3, PAPER); box(14, 66, 66, 74, 3, INK)
    else: box(2, 55, 98, 84, 5, INK); box(6, 59, 94, 80, 2.5, PAPER); box(12.2, 64.4, 62.8, 68, 1.8, INK); box(12.2, 71.4, 45.8, 75, 1.8, INK); dot(83, 69.5, 3.6, INK, l)
    im.alpha_composite(lab if small else lab.rotate(8, Image.Resampling.BICUBIC, center=(50 * k, 68 * k)))
    mask = Image.new('L', im.size); ImageDraw.Draw(mask).rounded_rectangle([0, 0, 1599, 1599], 21 * k, 255); out = Image.new('RGBA', im.size); out.paste(im, mask=mask)
    return out.resize((size, size), Image.Resampling.LANCZOS)
if __name__ == '__main__':
    open('src/web/logo.svg', 'w').write(svg()); sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]; ims = [png(s) for s in sizes]
    ims[-1].save('setup/logo.png'); ims[-1].save('src/reelabel.ico', sizes=[(s, s) for s in sizes], append_images=ims[:-1]); sheet = Image.new('RGB', (900, 300), '#e8e8ea'); ImageDraw.Draw(sheet).rectangle([450, 0, 900, 300], fill='#202227')
    for ox in (0, 450):
        x = 10 + ox
        for s in (256, 48, 32, 24, 16): sheet.paste(ims[sizes.index(s)], (x, 20), ims[sizes.index(s)]); x += s + 10
    sheet.save('logo-sheet.png')
