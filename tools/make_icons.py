"""Render the project's three-bar tile from geometry alone, using stdlib PNG."""
from pathlib import Path
import struct
import zlib


def tile(n):
    def pixel(x, y):
        x, y = (x + .5) / n, (y + .5) / n
        if max(.17-x, x-.83, 0)**2 + max(.17-y, y-.83, 0)**2 > .14**2:
            return bytes((0, 0, 0, 0))
        for left, top in ((.21, .58), (.43, .41), (.65, .24)):
            if left <= x < left+.14 and top <= y < .76:
                return bytes((114, 227, 198, 255))
        return bytes((29, 47, 68, 255))
    def chunk(tag, b):
        return struct.pack('>I', len(b)) + tag + b + struct.pack('>I', zlib.crc32(tag+b))
    scan = b''.join(b'\0' + b''.join(pixel(x,y) for x in range(n)) for y in range(n))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR',struct.pack('>IIBBBBB',n,n,8,6,0,0,0))
            + chunk(b'IDAT',zlib.compress(scan,9)) + chunk(b'IEND',b''))


if __name__ == '__main__':
    dest = Path(__file__).resolve().parents[1] / 'src/tradecore/browser_assets/webtrade/assets'
    for filename, size in [('apple-touch-icon.png',180),('favicon-16x16.png',16),
                           ('favicon-32x32.png',32),('webtrade-icon-512.png',512)]:
        (dest/filename).write_bytes(tile(size))
