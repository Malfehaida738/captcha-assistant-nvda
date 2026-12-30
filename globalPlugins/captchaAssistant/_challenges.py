# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Alfehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""Find human verification challenges in web pages.

Everything here runs on this computer and only reads what the browser already
gives to screen readers. Nothing is clicked, answered or sent: the user does the
verification, and the server of the protection service decides."""
import re
import weakref
from urllib.parse import urlsplit

CLOUDFLARE = 'cloudflare'  # Turnstile in a page
MANAGED = 'managed'  # the full Cloudflare page shown before a site
BLOCKED = 'blocked'  # Cloudflare refused the visit: there is nothing to solve
RECAPTCHA = 'recaptcha'
HCAPTCHA = 'hcaptcha'

WIDGET = 'widget'  # the box with the check box or the status
PUZZLE = 'puzzle'  # the picture, audio or text challenge that can open after it

ACTION = 'action'
WORKING = 'working'
SUCCESS = 'success'
FAILED = 'failed'
EXPIRED = 'expired'
UNKNOWN = 'unknown'

BROWSERS = frozenset(('chrome', 'msedge', 'firefox', 'brave', 'vivaldi', 'opera'))

HCAPTCHA_SIGNUP = 'https://dashboard.hcaptcha.com/signup?type=accessibility'

# An hCaptcha drawn as one picture has only its menu, language, reload, logo and
# skip buttons. With tiles there is a button for every tile.
_PICTURE_BUTTONS = 6

_MAX_FRAMES = 40
_MAX_CONTROLS = 40
_MAX_PAGE_LENGTH = 4000  # a Cloudflare page is short; do not read long pages
_MAX_URL_TRIES = 5


def _hostIs(host, domain):
    return host == domain or host.endswith('.' + domain)


def classifyFrame(url, title=''):
    """(kind, part) for the address or the title of a frame, or None."""
    try:
        parts = urlsplit(url or '')
        host = (parts.hostname or '').lower()
    except ValueError:
        parts, host = None, ''
    if host:
        path = parts.path.lower()
        details = (parts.query + '&' + parts.fragment).lower()
        if _hostIs(host, 'challenges.cloudflare.com'):
            return CLOUDFLARE, WIDGET
        if (host == 'www.google.com' or _hostIs(host, 'recaptcha.net')) and path.startswith('/recaptcha/'):
            if path.endswith('/bframe'):
                return RECAPTCHA, PUZZLE
            if path.endswith('/anchor') and 'size=invisible' not in details:
                return RECAPTCHA, WIDGET
            return None  # the badge of the invisible version needs nothing from the user
        if _hostIs(host, 'hcaptcha.com'):
            if 'frame=challenge' in details:
                return HCAPTCHA, PUZZLE
            if 'frame=checkbox-invisible' in details:
                return None
            if 'frame=checkbox' in details:
                return HCAPTCHA, WIDGET
            return None
        return None  # a known address decides; a title could be anything
    title = (title or '').lower()
    if 'hcaptcha' in title:
        return HCAPTCHA, WIDGET if 'checkbox' in title else PUZZLE
    if 'recaptcha' in title:
        return RECAPTCHA, PUZZLE if 'challenge' in title else WIDGET
    if 'cloudflare' in title and 'challenge' in title:
        return CLOUDFLARE, WIDGET
    return None


_MANAGED_TITLE = re.compile(r'^\s*(just a moment|\u0644\u062d\u0638\u0629)', re.I)
_MANAGED_TEXT = re.compile(
    r'verif(?:y|ying) (?:that )?you are (?:a )?human|security of your connection|checking your browser|'
    r'performing security verification', re.I)
_BLOCKED_TEXT = re.compile(r'you have been blocked|error code:? 10\d\d|access denied', re.I)


def classifyPage(title, text, hasWidget=False, url=''):
    """MANAGED, BLOCKED or None for a whole page. text: '' when the page is long."""
    lower = text.lower()
    if 'cloudflare' not in lower or 'ray id' not in lower:
        return None
    if _BLOCKED_TEXT.search(text):
        return BLOCKED
    if hasWidget or _MANAGED_TITLE.search(title or '') or _MANAGED_TEXT.search(text) or '__cf_chl_' in (url or ''):
        return MANAGED
    return None


# English and Arabic. For other languages the check box still tells the state.
_STATES = (
    (EXPIRED, re.compile(r'\bexpired\b|timed out|\u0627\u0646\u062a\u0647\u062a \u0635\u0644\u0627\u062d\u064a\u0629|\u0645\u0646\u062a\u0647\u064a\u0629 \u0627\u0644\u0635\u0644\u0627\u062d\u064a\u0629', re.I)),
    (FAILED, re.compile(
        r'verification failed|unable to connect|incorrect device time|browser is out of date|'
        r'please try again|\u0641\u0634\u0644|\u062a\u0639\u0630\u0651?\u0631', re.I)),
    (SUCCESS, re.compile(
        r'\bsuccess!|verification successful|you are verified|'
        r'(?<!\u064a)\u062a\u0645 \u0627\u0644\u062a\u062d\u0642\u0642|\u0646\u062c\u0627\u062d', re.I)),
    (WORKING, re.compile(
        r'\bverifying\b|opening verification|checking your browser|performing security|'
        r'\u062c\u0627\u0631\u064d?\u064a? \u0627\u0644\u062a\u062d\u0642\u0642|\u064a\u062a\u0645 \u0627\u0644\u062a\u062d\u0642\u0642', re.I)),
)


def stateOf(text, checked=None):
    """State of a widget. checked: None when there is no check box."""
    if checked:
        return SUCCESS
    for state, pattern in _STATES:
        if pattern.search(text or ''):
            if state == WORKING and checked is False:
                break  # the check box is back: the user can act
            return state
    return ACTION if checked is False else UNKNOWN


_ALTERNATIVE = re.compile(
    r'audio|accessib|text challenge|\u0635\u0648\u062a|\u0625\u0645\u0643\u0627\u0646\u064a\u0629 \u0627\u0644\u0648\u0635\u0648\u0644|\u0646\u0635\u064a', re.I)


def isAlternative(label):
    """Whether a button leads to another kind of check, such as audio."""
    return bool(_ALTERNATIVE.search(label or ''))


class Control:
    """A check box, button, link or edit field inside a challenge."""

    def __init__(self, item, role, label, checked=None):
        self.item = item
        self.role = role  # quick navigation type
        self.label = label
        self.checked = checked
        self.alternative = role in ('button', 'link', 'menuItem') and isAlternative(label)


class Challenge:
    def __init__(self, kind, part, key, item=None, state=UNKNOWN, checkBox=None):
        self.kind = kind
        self.part = part
        self.key = key  # tells one challenge from another on the same page
        self.item = item
        self.state = state
        self.checkBox = checkBox
        self.controls = []  # known elements, when the frame around them is hidden


class Page:
    def __init__(self, document, host, challenges):
        self.document = document
        self.host = host  # kept in memory only, never in the report
        self.challenges = challenges


def browserDocument(focus):
    """The web document that holds the focus, or None."""
    try:
        name = (focus.appModule.appName or '').lower()
        if name not in BROWSERS or focus.appModule.sleepMode:
            return None
        document = focus.treeInterceptor
        if document is None or not document.isReady or not hasattr(document, '_iterNodesByType'):
            return None
        return document
    except Exception:
        return None


def _address(obj):
    """The address of a document, as the browser gives it to screen readers."""
    try:
        return obj.IAccessibleObject.accValue(obj.IAccessibleChildID) or ''
    except Exception:
        return ''


def _frameAddress(obj, pageAddress=''):
    """The address of the page inside a frame. A browser can give the address of the
    outer page for a frame from the same site; that says nothing about the frame."""
    for candidate in (obj, getattr(obj, 'firstChild', None)):
        address = _address(candidate) if candidate else ''
        if address and address != pageAddress:
            return address
    return ''


def _inside(item, frame):
    info = item.textInfo
    return (info.compareEndPoints(frame.textInfo, 'startToStart') >= 0
            and info.compareEndPoints(frame.textInfo, 'endToEnd') <= 0)


def _search(document, kind, direction, position):
    if kind in ('menuItem', 'document'):  # NVDA has no quick navigation for these
        import oleacc
        role = oleacc.ROLE_SYSTEM_MENUITEM if kind == 'menuItem' else oleacc.ROLE_SYSTEM_DOCUMENT
        return document._iterNodesByAttribs({'IAccessible::role': [role]}, direction, position, kind)
    return document._iterNodesByType(kind, direction, position)


def _items(document, kind, frame=None, limit=_MAX_CONTROLS):
    """Quick navigation items, in a frame or in the whole page."""
    position = None
    if frame is not None:
        position = frame.textInfo.copy()
        position.collapse()
    found = []
    if position is not None:
        # The search starts after the given place, so look at the place itself too.
        for item in _search(document, kind, 'up', position):
            if _inside(item, frame):
                found.append(item)
            break
    for item in _search(document, kind, 'next', position):
        if frame is not None and not _inside(item, frame):
            break
        if not any(_sameItem(item, other) for other in found):
            found.append(item)
        if len(found) >= limit:
            break
    return found


def _identity(item):
    return getattr(item, 'vbufFieldIdentifier', None)


def _sameItem(one, two):
    identity = _identity(one)
    return identity is not None and identity == _identity(two)


def _checkBox(document, frame):
    import controlTypes
    for item in _items(document, 'checkBox', frame, 1):
        obj = item.obj
        if obj is None:
            continue
        return Control(item, 'checkBox', obj.name or '', controlTypes.State.CHECKED in obj.states)
    return None


_ROBOT = re.compile(r"i'm not a robot|\u0644\u0633\u062a (?:\u0628\u0631\u0646\u0627\u0645\u062c )?\u0631\u0648\u0628\u0648\u062a", re.I)


# Elements of an open reCAPTCHA challenge, by the names Google gives them in the page.
_PUZZLE_IDS = frozenset((
    'recaptcha-audio-button', 'recaptcha-image-button', 'recaptcha-reload-button',
    'recaptcha-verify-button', 'recaptcha-help-button', 'audio-response'))


def _elementId(obj):
    try:
        return obj.IA2Attributes.get('id') or ''
    except Exception:
        return ''


def isRecaptchaBox(obj):
    """Whether a check box is the one of reCAPTCHA, in any language."""
    if _elementId(obj) == 'recaptcha-anchor':
        return True
    return bool(_ROBOT.search((obj.name or '').replace('\u2019', "'")))


class Scanner:
    """Looks at one page at a time and remembers which frames are not challenges,
    so that a repeated look at the same page costs very little."""

    def __init__(self):
        self._document = None
        self._frames = {}  # identifier: (kind, part) or None
        self._tries = {}
        self._puzzleParts = {}  # the same for parts of an open reCAPTCHA challenge
        self._boxes = {}  # identifier of a check box: whether it is the reCAPTCHA one
        self.frames = self.documents = self.boxes = 0  # on the last page, for the report

    def reset(self):
        self._document = None
        self._frames = {}
        self._tries = {}
        self._boxes = {}
        self._puzzleParts = {}

    def _kindOf(self, item, pageAddress=''):
        identity = _identity(item)
        if identity in self._frames:
            return self._frames[identity]
        obj = item.obj
        if obj is None:
            return None
        address = _frameAddress(obj, pageAddress)
        found = classifyFrame(address, getattr(obj, 'name', '') or '')
        if found is None and not address.startswith('http'):
            # A new frame has no address for a moment: look again, but not forever.
            self._tries[identity] = self._tries.get(identity, 0) + 1
            if self._tries[identity] < _MAX_URL_TRIES:
                return None
        if identity is not None:
            self._frames[identity] = found
        return found

    def _pagesInside(self, document):
        """Frames, and inner documents whose frame is hidden from screen readers:
        reCAPTCHA marks its frame as having no meaning, so only its document shows."""
        frames = _items(document, 'frame', limit=_MAX_FRAMES)
        self.frames = len(frames)
        root = (getattr(document, 'rootDocHandle', None), getattr(document, 'rootID', None))
        inner = []
        try:
            for item in _items(document, 'document', limit=_MAX_FRAMES):
                if _identity(item) == root:
                    continue
                self.documents += 1
                if not any(_inside(item, frame) for frame in frames):
                    inner.append(item)
        except NotImplementedError:
            pass
        return frames + inner

    def _loosePuzzle(self, document):
        """An open reCAPTCHA challenge whose frame is hidden from screen readers."""
        found = []
        for role in ('edit', 'button'):
            for item in _items(document, role):
                identity = _identity(item)
                if self._puzzleParts.get(identity) is False:
                    continue
                obj = item.obj
                if obj is None:
                    continue
                known = self._puzzleParts[identity] = _elementId(obj) in _PUZZLE_IDS
                label = (obj.name or item.textInfo.text or '').strip()
                if known and label:
                    control = Control(item, role, label[:150])
                    # Its name can be in any language.
                    control.alternative = _elementId(obj) == 'recaptcha-audio-button'
                    found.append(control)
        if not found:
            return []
        puzzle = Challenge(RECAPTCHA, PUZZLE, (RECAPTCHA, PUZZLE), None, ACTION)
        puzzle.controls = found
        return [puzzle]

    def _looseRecaptcha(self, document):
        """The reCAPTCHA check box itself, when nothing around it could be recognized."""
        import controlTypes
        for item in _items(document, 'checkBox', limit=_MAX_FRAMES):
            self.boxes += 1
            identity = _identity(item)
            if self._boxes.get(identity) is False:
                continue
            obj = item.obj
            if obj is None:
                continue
            known = self._boxes[identity] = isRecaptchaBox(obj)
            if known:
                box = Control(item, 'checkBox', obj.name or '', controlTypes.State.CHECKED in obj.states)
                return [Challenge(RECAPTCHA, WIDGET, (RECAPTCHA, WIDGET, identity), item,
                                  stateOf('', box.checked), box)]
        return []

    def scan(self, document):
        import textInfos
        if document is not self._document:
            self.reset()
            self._document = document
        challenges = []
        pageAddress = _address(document.rootNVDAObject)
        self.frames = self.documents = self.boxes = 0
        for item in self._pagesInside(document):
            found = self._kindOf(item, pageAddress)
            if found is None:
                continue
            kind, part = found
            checkBox = _checkBox(document, item)
            if kind == RECAPTCHA and part == WIDGET and checkBox is None:
                continue  # the badge of the invisible version, or still loading
            state = ACTION if part == PUZZLE else stateOf(
                item.textInfo.text, None if checkBox is None else checkBox.checked)
            challenges.append(Challenge(kind, part, (kind, part, _identity(item)), item, state, checkBox))
        if not any(c.kind == RECAPTCHA and c.part == WIDGET for c in challenges):
            challenges.extend(self._looseRecaptcha(document))
        if any(c.kind == RECAPTCHA for c in challenges) and not any(
                c.kind == RECAPTCHA and c.part == PUZZLE for c in challenges):
            challenges.extend(self._loosePuzzle(document))
        address = pageAddress
        info = document.makeTextInfo(textInfos.POSITION_ALL)
        length = getattr(info, '_endOffset', None)
        if length is not None and length <= _MAX_PAGE_LENGTH:
            text = info.text
            widget = next((c for c in challenges if c.kind == CLOUDFLARE), None)
            kind = classifyPage(document.rootNVDAObject.name, text, widget is not None, address)
            if kind == BLOCKED:
                challenges = [Challenge(BLOCKED, WIDGET, (BLOCKED,), None, FAILED)]
            elif kind == MANAGED:
                if widget is None:
                    state = stateOf(text)
                    challenges.append(Challenge(MANAGED, WIDGET, (MANAGED,), None,
                                                WORKING if state == UNKNOWN else state))
                else:
                    widget.kind = MANAGED
                    widget.key = (MANAGED,)
                    if widget.state == UNKNOWN:
                        widget.state = WORKING
        try:
            host = (urlsplit(address).hostname or '').lower()
        except ValueError:
            host = ''
        return Page(document, host, challenges)


def controls(page):
    """Everything the user can use inside the challenges of a page. Other kinds of
    check (audio, accessibility) come first, links to policies last. While a puzzle
    is open only its own elements count: the check box behind it would start again."""
    found = []
    puzzles = [c for c in page.challenges if c.part == PUZZLE]
    for challenge in puzzles or page.challenges:
        found.extend(challenge.controls)
        if challenge.item is None:
            continue
        for role in ('menuItem', 'checkBox', 'edit', 'button', 'link'):
            for item in _items(page.document, role, challenge.item):
                if any(_sameItem(item, other.item) for other in found):
                    continue
                obj = item.obj
                if obj is None:
                    continue
                label = (obj.name or item.textInfo.text or '').strip()
                if label:
                    found.append(Control(item, role, label[:150]))
    found.sort(key=lambda control: (not control.alternative, control.role == 'link'))
    return found


def focusInside(page, focus):
    """Whether the focus is on an element inside an open puzzle, not on the page itself."""
    import controlTypes
    if any(c.part == PUZZLE and c.item is None for c in page.challenges):
        # No frame to compare with: anything but the page itself will do.
        return focus.role != controlTypes.Role.DOCUMENT
    try:
        info = page.document.makeTextInfo(focus)
    except Exception:
        return False  # the focus is on something that is not part of the page text
    return any(info.compareEndPoints(c.item.textInfo, 'startToStart') >= 0
               and info.compareEndPoints(c.item.textInfo, 'endToEnd') <= 0
               and info.compareEndPoints(c.item.textInfo, 'startToStart')
               - info.compareEndPoints(c.item.textInfo, 'endToEnd') > 0
               for c in page.challenges if c.part == PUZZLE and c.item is not None)


def isOnePicture(challenge, found):
    """Whether an open hCaptcha seems to be a single picture, whose parts are not
    elements that the keyboard can reach."""
    if challenge.kind != HCAPTCHA or challenge.part != PUZZLE:
        return False
    roles = [control.role for control in found]
    return ('checkBox' not in roles and 'edit' not in roles
            and 0 < roles.count('button') <= _PICTURE_BUTTONS)


def identities(found):
    """What tells the elements of two looks apart."""
    return {(control.role, control.label, _identity(control.item)) for control in found}


def activate(control):
    """Press a button, link or menu item that the user chose from the list, like
    the Activate button of NVDA's own Elements List. Check boxes and answers are
    not pressed here: those are the check itself."""
    import controlTypes
    obj = control.item.obj
    if obj is None:
        raise LookupError
    if controlTypes.State.FOCUSABLE in obj.states:
        obj.setFocus()
    obj.doAction()


def moveTo(page, control):
    """Put the focus on a control, in focus mode, so the user's own Space or Enter
    key goes to the browser. Returns False when only the reading position moved."""
    import browseMode
    import controlTypes
    obj = control.item.obj
    document = page.document
    if obj is None:
        return False
    if controlTypes.State.FOCUSABLE not in obj.states:
        control.item.moveTo()
        return False
    if not document.passThrough:
        document.passThrough = True
        # As when the user presses NVDA+space: stay in focus mode.
        document.disableAutoPassThrough = True
        browseMode.reportPassThrough(document)
    obj.setFocus()
    return True


class Tracker:
    """Turns repeated looks at pages into events that are worth speaking."""

    REPEAT_COUNT = 3
    REPEAT_SECONDS = 300
    SLOW_SECONDS = 20
    SETTLE_SECONDS = 4  # a new widget is empty for a moment
    STUCK_SECONDS = 60

    def __init__(self):
        self._document = None
        self._host = ''
        self._settling = weakref.WeakKeyDictionary()  # document: {key: first seen}
        self._managed = False  # the last page was a Cloudflare check
        self._pages = weakref.WeakKeyDictionary()  # document: {key: [kind, state, since, slow, stuck]}
        self._history = {}  # (host, kind): times of new or failed checks
        self._toldRepeat = {}

    def reset(self):
        self._document = None
        self._pages = weakref.WeakKeyDictionary()
        self._settling = weakref.WeakKeyDictionary()

    def _count(self, host, kind, now):
        """Remember a new or failed check. True when it keeps coming back."""
        key = (host, kind)
        times = [t for t in self._history.get(key, ()) if now - t < self.REPEAT_SECONDS] + [now]
        self._history = {k: v for k, v in self._history.items() if now - v[-1] < self.REPEAT_SECONDS}
        self._history[key] = times
        if len(times) >= self.REPEAT_COUNT and now - self._toldRepeat.get(key, -1e9) >= self.REPEAT_SECONDS:
            self._toldRepeat[key] = now
            return True
        return False

    def update(self, page, now):
        """List of (event, challenge kind, part, state). Events: found, state, slow,
        stuck, repeat, passed."""
        events = []
        last = self._document() if self._document is not None else None
        if page.document is not last:
            closed = last is None or not getattr(last, 'isAlive', True)
            if self._managed and closed and page.host == self._host and not any(
                    c.kind in (MANAGED, BLOCKED) for c in page.challenges):
                events.append(('passed', MANAGED, WIDGET, SUCCESS))
        # The user may only have come back from another tab.
        previous = self._pages.get(page.document, {})
        self._document, self._host = weakref.ref(page.document), page.host
        self._managed = any(c.kind == MANAGED for c in page.challenges)
        known = {}
        for challenge in page.challenges:
            kind, part, state = challenge.kind, challenge.part, challenge.state
            old = previous.get(challenge.key)
            if old is not None and old[0] == kind:
                since, slow, stuck = old[2:]
                if state != old[1]:
                    if state != UNKNOWN:
                        events.append(('state', kind, part, state))
                    since, slow, stuck = now, False, False
                    if state in (FAILED, EXPIRED) and self._count(page.host, kind, now):
                        events.append(('repeat', kind, part, state))
                elif state == WORKING:
                    if not stuck and now - since >= self.STUCK_SECONDS:
                        stuck = True
                        events.append(('stuck', kind, part, state))
                    elif not slow and now - since >= self.SLOW_SECONDS:
                        slow = True
                        events.append(('slow', kind, part, state))
                known[challenge.key] = [kind, state, since, slow, stuck]
                continue
            if state == UNKNOWN:
                settling = self._settling.setdefault(page.document, {})
                if now - settling.setdefault(challenge.key, now) < self.SETTLE_SECONDS:
                    continue  # say it once, when its state is known
            events.append(('found', kind, part, state))
            # A page that comes back is a loop. A widget in a form is new on every
            # visit, so for widgets only failures count.
            if kind == MANAGED and old is None and self._count(page.host, kind, now):
                events.append(('repeat', kind, part, state))
            known[challenge.key] = [kind, state, now, False, False]
        self._pages[page.document] = known
        return events
