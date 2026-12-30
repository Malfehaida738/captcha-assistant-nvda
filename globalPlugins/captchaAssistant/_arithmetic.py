# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Alfehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""Answer the simple arithmetic questions that some CAPTCHAs ask.

The calculation is done here, on the user's computer, and never with eval."""
import re

_PLUS = '+\uff0b'
_MINUS = '-\u2212\u2013\u2014'
_TIMES = '*xX\u00d7\u2217\u00b7'
_DIVIDE = '/\u00f7\u2215'
_OPERATORS = re.escape(_PLUS + _MINUS + _TIMES + _DIVIDE)
# \d also matches Arabic digits, and int() understands them.
_QUESTION = re.compile(
    r'(\d{1,4}(?:\s*[%s]\s*\d{1,4}){1,3})\s*(=?)\s*([?\u061f_]*)\s*' % _OPERATORS)
_TOKEN = re.compile(r'\d+|[%s]' % _OPERATORS)


def solve(text):
    """Return the result as text, or None when the text is not a clear question.
    An ordinary code such as 7x4 or 12-34 is not a question."""
    match = _QUESTION.fullmatch((text or '').strip())
    if not match:
        return None
    question, equals, mark = match.groups()
    tokens = _TOKEN.findall(question)
    # A plus sign is not used in ordinary codes; the other signs can be.
    if not equals and not mark and not all(sign in _PLUS for sign in tokens[1::2]):
        return None
    terms = [int(tokens[0])]
    for sign, digits in zip(tokens[1::2], tokens[2::2]):
        number = int(digits)
        if sign in _PLUS:
            terms.append(number)
        elif sign in _MINUS:
            terms.append(-number)
        elif sign in _TIMES:
            terms[-1] *= number
        else:
            if not number or terms[-1] % number:
                return None  # no whole number: leave it to the user
            # Exact, so this is right for negative terms too.
            terms[-1] //= number
    return str(sum(terms))
