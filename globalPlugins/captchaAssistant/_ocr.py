# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Al-Fehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""NVDA's built-in Windows OCR, wrapped so the add-on can read the plain text result."""
import importlib
import pkgutil

# Module and class names have changed between NVDA releases.
_MODULES = ('contentRecog.windowsOcr', 'contentRecog.uwpOcr', 'contentRecog.windows10Ocr')
_CLASSES = ('WindowsOcr', 'UwpOcr', 'Windows10Ocr')


def _moduleNames(record):
    names = list(_MODULES)
    try:
        import contentRecog
        for info in pkgutil.iter_modules(contentRecog.__path__):
            full = 'contentRecog.' + info.name
            if 'ocr' in info.name.lower() and full not in names:
                names.append(full)
    except Exception as error:
        record('OCR module discovery failed', type(error).__name__)
    return names


def findRecognizerClass(record):
    failures = []
    for moduleName in _moduleNames(record):
        try:
            module = importlib.import_module(moduleName)
        except Exception as error:
            failures.append(moduleName + ': ' + type(error).__name__)
            continue
        for className in _CLASSES:
            found = getattr(module, className, None)
            if found is not None:
                record('OCR recognizer class: %s.%s' % (moduleName, className))
                return found
        failures.append(moduleName + ': no known recognizer class')
    record('OCR candidate failures: ' + '; '.join(failures))
    raise RuntimeError('No compatible built-in Windows OCR recognizer found')


def createRecognizer(onText, record):
    """Return an NVDA recognizer that also reports the recognized plain text to onText.

    It subclasses NVDA's recognizer instead of patching an instance, and always
    forwards the result to NVDA so the normal result window still appears."""
    base = findRecognizerClass(record)

    def wrap(callback):
        def monitored(*args, **kwargs):
            try:
                result = args[0] if args else kwargs.get('result')
                text = getattr(result, 'text', None)
                if isinstance(text, str):
                    onText(text)
                else:
                    record('OCR result has no plain text attribute')
            except Exception as error:
                record('OCR callback monitor failed', type(error).__name__)
            return callback(*args, **kwargs)
        return monitored

    class MonitoredRecognizer(base):
        def recognize(self, *args, **kwargs):
            if args and callable(args[-1]):
                args = args[:-1] + (wrap(args[-1]),)
            elif callable(kwargs.get('onResult')):
                kwargs['onResult'] = wrap(kwargs['onResult'])
            else:
                record('OCR callback signature not recognized')
            return super().recognize(*args, **kwargs)

    return MonitoredRecognizer()
