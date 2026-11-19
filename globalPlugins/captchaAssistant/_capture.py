# -*- coding: utf-8 -*-
"""Capture the navigator object's screen rectangle as an in-memory PNG."""
import struct
import zlib

MAX_SIDE = 2500


def encodePng(width, height, rgb):
    """Encode raw 8-bit RGB bytes as a PNG without touching the disk."""
    rowLength = width * 3
    if len(rgb) != rowLength * height:
        raise ValueError('Pixel buffer has the wrong size')
    raw = b''.join(b'\x00' + bytes(rgb[i * rowLength:(i + 1) * rowLength]) for i in range(height))

    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF))

    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 6))
            + chunk(b'IEND', b''))


def bgraToRgb(bgra, width, height):
    count = width * height
    if len(bgra) != count * 4:
        raise ValueError('Unexpected BGRA buffer size')
    rgb = bytearray(count * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    return bytes(rgb)


def _validate(rect):
    if not rect or len(rect) != 4:
        raise ValueError('Navigator object has no screen rectangle')
    x, y, width, height = (int(v) for v in rect)
    if width <= 0 or height <= 0 or width > MAX_SIDE or height > MAX_SIDE:
        raise ValueError('Invalid or oversized navigator object rectangle')
    return x, y, width, height


def _viaScreenBitmap(x, y, width, height):
    # NVDA's own capture helper works in physical pixels, so it is correct on
    # high-DPI and multi-monitor setups (the same path NVDA's OCR uses).
    from screenBitmap import ScreenBitmap
    pixels = ScreenBitmap(width, height).captureImage(x, y, width, height)
    return bgraToRgb(bytes(pixels), width, height)


def _viaWx(x, y, width, height):
    import wx
    screen = wx.ScreenDC()
    bitmap = wx.Bitmap(width, height)
    memory = wx.MemoryDC()
    memory.SelectObject(bitmap)
    try:
        if not memory.Blit(0, 0, width, height, screen, x, y):
            raise RuntimeError('Screen capture failed')
    finally:
        memory.SelectObject(wx.NullBitmap)
    return bytes(bitmap.ConvertToImage().GetData())


def capturePng(rect):
    """Return (png_bytes, (width, height)) for a screen rectangle (left, top, width, height)."""
    x, y, width, height = _validate(rect)
    try:
        rgb = _viaScreenBitmap(x, y, width, height)
    except Exception:
        rgb = _viaWx(x, y, width, height)
    return encodePng(width, height, rgb), (width, height)
