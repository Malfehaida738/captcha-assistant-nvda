# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Alfehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""Type a recognized text into the answer field the user goes to.

The add-on never looks for a field by itself. It waits until the user is in an
empty edit field of the same window, and it never presses Enter."""
import api
import controlTypes
import textInfos

from . import _capture

# Longer texts are not codes; the copy command is there for them.
MAX_LENGTH = 40

READY = 'ready'
FILLED = 'filled'
NOT_A_FIELD = 'notAField'


def prepare(text):
    """The text on one line, or '' when it is too long to be a code.
    A line break must never be typed: it could submit the form."""
    text = ' '.join((text or '').split())
    return text if len(text) <= MAX_LENGTH and text.isprintable() else ''


def _isEditField(obj):
    states = obj.states
    State, Role = controlTypes.State, controlTypes.Role
    if State.READONLY in states or State.PROTECTED in states or State.UNAVAILABLE in states:
        return False
    return obj.role == Role.EDITABLETEXT or (obj.role == Role.COMBOBOX and State.EDITABLE in states)


def fieldState(window):
    """Whether the focus is in an edit field of the given window that can be typed in."""
    try:
        if _capture.foregroundWindow() != window:
            return NOT_A_FIELD
        obj = api.getFocusObject()
        if not obj or not _isEditField(obj):
            return NOT_A_FIELD
        document = obj.treeInterceptor
        if document is not None and not getattr(document, 'passThrough', True):
            return NOT_A_FIELD  # browse mode: the user is reading, not in the field
        content = obj.makeTextInfo(textInfos.POSITION_ALL).text or ''
        return FILLED if content.strip() or (obj.value or '').strip() else READY
    except Exception:
        return NOT_A_FIELD  # when in doubt, type nothing


def typeText(text):
    """Type as Unicode characters, so the keyboard layout (Arabic, English) does not matter."""
    try:
        from braille import input as brailleInput  # NVDA 2026.3 and later
    except ImportError:
        import brailleInput
    brailleInput.handler.sendChars(text)
