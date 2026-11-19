# -*- coding: utf-8 -*-
"""API key storage (one key per provider) protected with Windows DPAPI (no pywin32 needed)."""
import ctypes
import os
import tempfile
from ctypes import wintypes

# Extra secret mixed into DPAPI so other programs running as the same Windows
# user cannot decrypt the key with a plain CryptUnprotectData call.
_ENTROPY = b'NVDA-CAPTCHA-Assistant-key-v1'


class _DataBlob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_byte))]


def _dpapi(data, protect, entropy=None):
    crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    inputBuffer = ctypes.create_string_buffer(data)
    inputBlob = _DataBlob(len(data), ctypes.cast(inputBuffer, ctypes.POINTER(ctypes.c_byte)))
    entropyBuffer = ctypes.create_string_buffer(entropy) if entropy else None
    entropyBlob = _DataBlob(len(entropy), ctypes.cast(entropyBuffer, ctypes.POINTER(ctypes.c_byte))) if entropy else None
    outputBlob = _DataBlob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.restype = wintypes.BOOL
    function.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR if protect else ctypes.c_void_p,
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    CRYPTPROTECT_UI_FORBIDDEN = 0x1  # never show a prompt that could steal focus from NVDA
    ok = function(
        ctypes.byref(inputBlob), None,
        ctypes.byref(entropyBlob) if entropyBlob is not None else None,
        None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(outputBlob),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(outputBlob.pbData, outputBlob.cbData)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(ctypes.cast(outputBlob.pbData, ctypes.c_void_p))


def _fallbackBase():
    return os.path.join(os.environ.get('APPDATA', tempfile.gettempdir()), 'nvda')


def dataDir():
    """Folder for this add-on's private files (inside the NVDA user configuration)."""
    try:
        import globalVars
        base = globalVars.appArgs.configPath
    except Exception:
        base = None
    return os.path.join(base or _fallbackBase(), 'captchaAssistant')


def _keyFile(provider):
    return os.path.join(dataDir(), provider + '.key.dpapi')


def _candidates(provider):
    paths = [_keyFile(provider)]
    if provider == 'gemini':
        # Version 0.3.0 and older kept the Gemini key in the Roaming folder.
        legacy = os.path.join(_fallbackBase(), 'captchaAssistant', 'gemini.key.dpapi')
        if legacy not in paths:
            paths.append(legacy)
    return paths


def keyExists(provider):
    """True when a key file exists. Does not decrypt anything."""
    return any(os.path.isfile(p) for p in _candidates(provider))


def saveKey(provider, key):
    blob = _dpapi(key.encode('utf-8'), True, _ENTROPY)
    path = _keyFile(provider)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + '.tmp'
    try:
        with open(temporary, 'wb') as stream:
            stream.write(blob)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def loadKey(provider):
    """Return the stored key. Keys saved by older versions (without entropy) are
    still readable and are re-saved in the new format."""
    for path in _candidates(provider):
        if not os.path.isfile(path):
            continue
        with open(path, 'rb') as stream:
            raw = stream.read()
        try:
            return _dpapi(raw, False, _ENTROPY).decode('utf-8')
        except OSError:
            key = _dpapi(raw, False, None).decode('utf-8')
            try:
                saveKey(provider, key)
            except Exception:
                pass
            return key
    raise FileNotFoundError('No saved API key')


def deleteKey(provider):
    removed = False
    for path in _candidates(provider):
        try:
            os.remove(path)
            removed = True
        except FileNotFoundError:
            pass
    return removed
