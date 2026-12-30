# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Alfehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""Capture the navigator object's screen rectangle as an in-memory PNG."""
import struct
import zlib

MAX_SIDE = 2500
# Part of the object that must lie inside its window, to allow for borders.
MIN_VISIBLE = 0.95


# An element lower than this that holds no picture is taken for a line of text.
MIN_PICTURE_HEIGHT = 40
_MAX_SEARCH = 40
# Smaller than this on both sides is probably an icon or a label, not a photo.
SMALL_SIDE = 150


def _area(obj):
    try:
        x, y, width, height = obj.location
        return max(width, 0) * max(height, 0)
    except Exception:
        return 0


def findPicture(obj):
    """Return (object to capture, whether it is a picture).

    In a web page the navigator is often on the link around a picture, and the
    rectangle of such a link is only one line of text high. So look for the
    largest picture inside it, in a limited number of objects."""
    import controlTypes
    picture = controlTypes.Role.GRAPHIC
    if obj.role == picture:
        return obj, True
    best = None
    pending = [obj.firstChild]
    for _count in range(_MAX_SEARCH):
        if not pending:
            break
        current = pending.pop()
        if current is None:
            continue
        if current.role == picture and _area(current) > (_area(best) if best is not None else 0):
            best = current
        pending.append(current.next)
        pending.append(current.firstChild)
    return (best, True) if best is not None else (obj, False)


def tooSmallForPicture(location):
    x, y, width, height = location
    return height < MIN_PICTURE_HEIGHT or max(width, height) < SMALL_SIDE


class NotVisible(ValueError):
    """The object is scrolled out of its window, so a capture would show something else."""


def screenCurtainActive():
    """With NVDA's Screen Curtain on, a screenshot is only a black image."""
    try:
        from screenCurtain import screenCurtain
    except ImportError:
        return False
    return screenCurtain is not None and bool(screenCurtain.enabled)


def ocrHandlesScreenCurtain():
    """Newer NVDA versions can run Windows OCR behind the Screen Curtain, or
    explain by themselves why they cannot."""
    from contentRecog import recogUi
    return hasattr(recogUi, '_shouldUseWgcCapture')


def topWindow(obj):
    """Handle of the top-level window that holds an NVDA object."""
    import winUser
    return winUser.getAncestor(obj.windowHandle, winUser.GA_ROOT)


def foregroundWindow():
    import winUser
    return winUser.getForegroundWindow()


def _windowRect(hwnd):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    return rect.left, rect.top, rect.right, rect.bottom


def visibleShare(rect, window):
    """Share (0 to 1) of (x, y, width, height) that lies inside (left, top, right, bottom)."""
    x, y, width, height = rect
    left, top, right, bottom = window
    across = min(x + width, right) - max(x, left)
    down = min(y + height, bottom) - max(y, top)
    if across <= 0 or down <= 0:
        return 0.0
    return (across * down) / (width * height)


def currentRect(obj, hwnd):
    """Where the object is now. Raises NotVisible when it is not on screen, or
    ValueError when it has no usable size."""
    rect = validateRect(obj.location)
    if visibleShare(rect, _windowRect(hwnd)) < MIN_VISIBLE:
        raise NotVisible('Object is outside its window')
    return rect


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


def validateRect(rect):
    """Return (x, y, width, height) or raise ValueError. Sends and captures nothing,
    so it can run before the consent dialog."""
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


# Small text is enlarged up to this height before it is sent.
_TEXT_HEIGHT = 420
_MAX_SCALE = 3


def stretchContrast(rgb):
    """Make faint text clearer: spread the tones that are really used over the
    whole range. An image that already has good contrast is returned unchanged."""
    green = bytes(rgb[1::3])  # close enough to brightness, and cheap
    if not green:
        return rgb
    counts = [green.count(value) for value in range(256)]
    limit = len(green) // 50  # ignore the darkest and lightest two percent
    low = high = seen = 0
    for low in range(256):
        seen += counts[low]
        if seen > limit:
            break
    seen = 0
    for high in range(255, -1, -1):
        seen += counts[high]
        if seen > limit:
            break
    if not 20 <= high - low <= 170:
        return rgb
    table = bytes(min(255, max(0, (value - low) * 255 // (high - low))) for value in range(256))
    return bytes(rgb).translate(table)


def textScale(width, height):
    return max(1, min(_MAX_SCALE, _TEXT_HEIGHT // height, MAX_SIDE // width))


def prepareText(rgb, width, height):
    """Return (rgb, width, height) prepared for reading small text such as a CAPTCHA."""
    rgb = stretchContrast(rgb)
    scale = textScale(width, height)
    if scale == 1:
        return rgb, width, height
    import wx
    image = wx.Image(width, height, bytes(rgb)).Scale(width * scale, height * scale, wx.IMAGE_QUALITY_BICUBIC)
    return bytes(image.GetData()), width * scale, height * scale


def capturePng(rect, forText=False):
    """Return (png_bytes, (width, height)) for a screen rectangle (left, top, width, height).
    The size is the size on the screen, also when forText enlarged the image."""
    x, y, width, height = validateRect(rect)
    try:
        rgb = _viaScreenBitmap(x, y, width, height)
    except Exception:
        rgb = _viaWx(x, y, width, height)
    if forText:
        try:
            return encodePng(*_pngOrder(prepareText(rgb, width, height))), (width, height)
        except Exception:
            pass  # the plain image is still good enough to try
    return encodePng(width, height, rgb), (width, height)


def _pngOrder(prepared):
    rgb, width, height = prepared
    return width, height, rgb
