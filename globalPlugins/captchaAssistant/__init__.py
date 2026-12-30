# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Alfehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""NVDA CAPTCHA Assistant.

Local recognition uses NVDA's built-in Windows OCR. Cloud recognition (Google
Gemini, OpenAI, Anthropic Claude or an OpenAI-compatible service) only ever runs
when the user presses its command. The text command sends the image at once; the
describe command asks first, because a picture or a window can be private."""
import hashlib
import os
import datetime
import sys
import threading
import time

import addonHandler
import api
import globalPluginHandler
import ui
import wx
from logHandler import log
from scriptHandler import getLastScriptRepeatCount, script

addonHandler.initTranslation()

from . import _arithmetic, _capture, _challenges, _dialogs, _keystore, _ocr  # noqa: E402
from . import _providers, _settings, _typing  # noqa: E402


def _errorMessage(kind, service):
    messages = {
        # Translators: Cloud service error messages. {service} is the name of the service.
        'auth': _('{service} rejected the API key. Set a valid key in the add-on settings.'),
        'refused': _('{service} refused the connection before checking the API key. Your key may still be valid. Try again later or use another service.'),
        'quota': _('The {service} request limit was reached, or the account has no credit left.'),
        'model': _('The model name or the address was not found by {service}. Check them in the add-on settings.'),
        'novision': _('The selected model of {service} may not accept images. Choose a model that supports images in the add-on settings.'),
        'toolarge': _('The image is too large for {service}. Move the navigator to the image itself.'),
        'truncated': _('The answer of {service} was cut off, so it was not read. Try again.'),
        'certificate': _('The security certificate of {service} could not be verified. Check the date and time of this computer and its internet connection.'),
        'network': _('Could not reach {service}. Check the internet connection.'),
        'timeout': _('{service} took too long to respond.'),
        'server': _('The {service} service reported an error. Try again later.'),
        'blocked': _('{service} declined to process this image.'),
        'url': _('The service address is not valid. Use an https address, or http only for a service on this computer.'),
        'unreadable': _('{service} could not read any text in this image.'),
    }
    template = messages.get(kind, _('The {service} request failed. Details are in the diagnostic report.'))
    return template.format(service=service)


def _shortcut(scriptName):
    """The shortcut the user really has for one of the add-on's commands."""
    try:
        import inputCore
        for commands in inputCore.manager.getAllGestureMappings().values():
            for info in commands.values():
                if info.cls is not GlobalPlugin or info.scriptName != scriptName:
                    continue
                for identifier in info.gestures:
                    if identifier.startswith('kb'):
                        return inputCore.getDisplayTextForGestureIdentifier(identifier)[1]
    except Exception:
        log.debugWarning('CAPTCHA Assistant: shortcut lookup failed', exc_info=True)
    # Translators: Used in place of a shortcut when the user removed it.
    return _('a shortcut you assign in Input Gestures')


def _addonVersion():
    try:
        return str(addonHandler.getCodeAddon().version)
    except Exception:
        return 'unknown'


def _disableInSecureMode(cls):
    """Stay inactive on secure screens (sign-in, User Account Control)."""
    try:
        import globalVars
        if globalVars.appArgs.secure:
            return globalPluginHandler.GlobalPlugin
    except Exception:
        pass
    return cls


@_disableInSecureMode
class GlobalPlugin(globalPluginHandler.GlobalPlugin):
    # Translators: Input gestures category of the add-on.
    scriptCategory = _('CAPTCHA Assistant')

    def __init__(self):
        super().__init__()
        self.events = []
        self.lastText = None
        self._ocrToken = 0
        self._ocrAnnounced = True
        self._requestId = 0
        self._captureTimer = None
        self._waitTimer = None
        self._typeTimer = None
        self._lastImage = None  # fingerprint of the last image that was read
        self._pendingSince = None  # when the running cloud request was sent
        self._terminated = False
        _settings.register()
        _settings.addPanel()
        self._record('Add-on loaded')
        self._watchTimer = None
        self._goTimer = None
        self._scanner = _challenges.Scanner()
        self._tracker = _challenges.Tracker()
        self._slowestScan = 0.0
        self._watchError = None
        self._scheduleWatch(self._WATCH_MS)
        try:
            slot = _providers.keySlot(_providers.COMPATIBLE, _settings.get('baseUrl'))
            if _keystore.adoptUnboundKey(_providers.COMPATIBLE, slot):
                self._record('Custom service key tied to its server')
        except _providers.CloudError:
            pass  # no valid address yet
        except OSError as error:
            self._record('Key update failed', type(error).__name__)

    def terminate(self):
        self._terminated = True
        self._requestId += 1  # ignore any answer that is still on its way
        if self._captureTimer is not None:
            # A capture is planned but has not started: do not upload
            # from an add-on that is being disabled or reloaded.
            try:
                self._captureTimer.Stop()
            except Exception:
                pass
            self._captureTimer = None
        self._stopTyping()
        for timer in (self._watchTimer, self._goTimer):
            if timer is not None:
                try:
                    timer.Stop()
                except Exception:
                    pass
        self._watchTimer = self._goTimer = None
        self._requestEnded()
        _settings.removePanel()
        _dialogs.closeAll()
        super().terminate()

    # ---- diagnostics -------------------------------------------------

    def _record(self, event, detail=None):
        stamp = datetime.datetime.now().isoformat(timespec='seconds')
        self.events.append({'time': stamp, 'event': event, 'detail': detail})
        self.events = self.events[-100:]
        if detail:
            # A failed request is not a bug in NVDA, so no error sound.
            log.warning('CAPTCHA Assistant: %s: %s' % (event, detail))
        else:
            log.info('CAPTCHA Assistant: %s' % event)

    def _makeReport(self):
        try:
            import buildVersion
            nvdaVersion = getattr(buildVersion, 'version', 'unknown')
        except Exception:
            nvdaVersion = 'unknown'
        lines = [
            'NVDA CAPTCHA Assistant diagnostic (no screenshots, page text, URLs or passwords)',
            'Add-on: ' + _addonVersion(),
            'NVDA: ' + str(nvdaVersion),
            'Python: ' + sys.version.split()[0],
            'Platform: ' + sys.platform,
            'Cloud service: ' + _providers.describeEndpoint(_settings.provider(), _settings.get('baseUrl')),
            'Model: ' + _settings.modelFor(_settings.provider()),
            'Cloud upload: OPTIONAL, only on command; descriptions ask first',
            'Automatic challenge detection: %s; slowest look: %d ms' % (
                'on' if _settings.get('detectChallenges') else 'off', self._slowestScan * 1000),
            '',
        ]
        for event in self.events:
            suffix = (' | ' + event['detail']) if event['detail'] else ''
            lines.append('%s | %s%s' % (event['time'], event['event'], suffix))
        return '\n'.join(lines) + '\n'

    # ---- delivering a result ----------------------------------------

    def _deliver(self, text, source, window=None):
        """Speak (and optionally spell and copy) a recognized text."""
        self._ocrToken += 1  # an open OCR result window must not replace this text
        self._record('%s result length: %d' % (source, len(text)))
        answer = _arithmetic.solve(text)
        spoken = text
        if answer is not None:
            self._record('Arithmetic question; answer calculated on this computer')
            # Translators: Spoken for a CAPTCHA that asks a simple arithmetic question.
            # {question} is the question that was read, {answer} is its result.
            spoken = _('{question} The answer is {answer}.').format(question=text, answer=answer)
            text = answer  # the answer is what the user has to type or paste
        self.lastText = text
        if _settings.get('speakResult'):
            ui.message(spoken)
            if _settings.get('spellResult') and answer is None:
                try:
                    import speech
                    speech.speakSpelling(text)
                except Exception as error:
                    self._record('Spelling failed', type(error).__name__)
        else:
            # Never finish silently.
            self._announceRecognized()
        if _settings.get('copyToClipboard'):
            api.copyToClip(text)
        if window is not None and _settings.get('typeResult'):
            self._startTyping(text, window)

    # ---- typing the answer (off by default) --------------------------

    _TYPE_CHECK_MS = 400
    _TYPE_LIMIT_SECONDS = 60

    def _startTyping(self, text, window):
        """Type the answer now, or as soon as the user is in the answer field."""
        self._stopTyping()
        text = _typing.prepare(text)
        if not text:
            self._record('Answer not typed; too long for a code')
            return
        if _typing.fieldState(window) != _typing.READY:
            # Translators: Spoken when the answer will be typed as soon as the user enters the answer field.
            ui.message(_('Go to the answer field and the text will be typed.'))
        self._typeStep(text, window, time.monotonic() + self._TYPE_LIMIT_SECONDS)

    def _typeStep(self, text, window, deadline):
        self._typeTimer = None
        if self._terminated:
            return
        state = _typing.fieldState(window)
        if state == _typing.READY:
            try:
                _typing.typeText(text)
            except Exception as error:
                self._record('Typing the answer failed', type(error).__name__)
                # Translators: Spoken when the answer could not be typed. {shortcut} is the copy command.
                ui.message(_('Could not type the text. Copy it with {shortcut}.').format(
                    shortcut=_shortcut('copyRecognized')))
                return
            self._record('Answer typed in the focused edit field')
            # Translators: Spoken after the answer was typed in the edit field. {text} is what was typed.
            ui.message(_('Typed: {text}').format(text=text))
            return
        if state == _typing.FILLED:
            # The user may have typed or pasted the answer already. Waiting on
            # could type this answer in the field of the next image.
            self._record('Answer not typed; the field already has text')
            # Translators: Spoken when the edit field already has text, so the answer is not typed in it.
            ui.message(_('This field is not empty, so nothing was typed.'))
            return
        if time.monotonic() >= deadline:
            self._record('Answer not typed; no empty edit field was entered in time')
            return
        self._typeTimer = wx.CallLater(self._TYPE_CHECK_MS, self._typeStep, text, window, deadline)

    def _stopTyping(self):
        if self._typeTimer is not None:
            try:
                self._typeTimer.Stop()
            except Exception:
                pass
            self._typeTimer = None

    def _announceRecognized(self):
        ui.message(_('Text recognized. Copy it with {shortcut}.').format(shortcut=_shortcut('copyRecognized')))

    def _showDescription(self, text, service):
        """Show a picture description in a window that is read with the arrow keys."""
        self._ocrToken += 1  # an open OCR result window must not replace this text
        self.lastText = text
        self._record('%s description length: %d' % (service, len(text)))
        if _settings.get('copyToClipboard'):
            api.copyToClip(text)
        try:
            # Translators: Title of the window that shows the description of an image.
            ui.browseableMessage(text, _('Image description'), closeButton=True, copyButton=True)
        except Exception as error:
            self._record('Description window failed', type(error).__name__)
            ui.message(text)

    # ---- verification challenges in web pages -------------------------

    _WATCH_MS = 1500
    _WATCH_MAX_MS = 10000

    def _scheduleWatch(self, delay):
        self._watchTimer = wx.CallLater(int(delay), self._watch)

    def _lookAtPage(self):
        """The challenges on the web page in focus, or None outside a web page."""
        document = _challenges.browserDocument(api.getFocusObject())
        if document is None:
            return None
        try:
            return self._scanner.scan(document)
        except NotImplementedError:
            return None  # not a web page, or one that NVDA cannot search

    def _watch(self):
        """Look for challenges now and then. All of it is local."""
        self._watchTimer = None
        if self._terminated:
            return
        delay = self._WATCH_MS
        if _settings.get('detectChallenges'):
            started = time.perf_counter()
            try:
                page = self._lookAtPage()
                if page is not None:
                    for event in self._tracker.update(page, time.monotonic()):
                        self._announceChallenge(*event)
                self._watchError = None
            except Exception as error:
                # For example, the page closed while it was read.
                self._scanner.reset()
                if self._watchError != type(error).__name__:
                    self._watchError = type(error).__name__
                    self._record('Challenge detection stopped for this look', self._watchError)
            spent = time.perf_counter() - started
            self._slowestScan = max(self._slowestScan, spent)
            # On a slow page look less often: at most about 5% of the time.
            delay = min(self._WATCH_MAX_MS, max(delay, spent * 20000))
        self._scheduleWatch(delay)

    @staticmethod
    def _challengeName(kind):
        return {
            _challenges.CLOUDFLARE: 'Cloudflare Turnstile',
            # Translators: The full page that Cloudflare shows before a web site opens.
            _challenges.MANAGED: _('Cloudflare security page'),
            _challenges.BLOCKED: 'Cloudflare',
            _challenges.RECAPTCHA: 'Google reCAPTCHA',
            _challenges.HCAPTCHA: 'hCaptcha',
        }[kind]

    def _challengeStatus(self, kind, part, state):
        """What the user should know about a challenge now."""
        if kind == _challenges.BLOCKED:
            # Translators: Cloudflare refused the visit, so there is no check to complete.
            return _('Cloudflare blocked this visit. There is no check to complete. '
                     'Contact the site and give it the Ray ID shown on the page.')
        if part == _challenges.PUZZLE:
            # Translators: A picture, audio or text challenge is open. {name} is the verification service.
            text = _('{name} opened a challenge.')
        else:
            text = {
                # Translators: States of a verification challenge. {name} is the verification service.
                _challenges.ACTION: _('{name}: verification needed.'),
                _challenges.WORKING: _('{name} is checking the browser. Nothing to do now, please wait.'),
                _challenges.SUCCESS: _('{name}: verification succeeded.'),
                _challenges.FAILED: _('{name}: verification failed.'),
                _challenges.EXPIRED: _('{name}: the verification expired. Do it again.'),
            }.get(state) or _('{name} found. Its state is unknown.')
        return text.format(name=self._challengeName(kind))

    def _announceChallenge(self, event, kind, part, state):
        self._record('Challenge %s: %s, %s, %s' % (event, kind, part, state))
        name = self._challengeName(kind)
        shortcut = _shortcut('challenge')
        if event == 'passed':
            # Translators: The Cloudflare page is gone and the site opened.
            message = _('The Cloudflare check is over and the page opened.')
        elif event == 'slow':
            message = _('{name} is still checking.').format(name=name)
        elif event == 'stuck':
            # Translators: {name} is the verification service, {shortcut} is the challenge command.
            message = _('{name} has been checking for a minute and may be stuck. '
                        'Press {shortcut} twice for help.').format(name=name, shortcut=shortcut)
        elif event == 'repeat':
            message = _('{name} keeps coming back. Repeating it may not help. '
                        'Press {shortcut} twice for help.').format(name=name, shortcut=shortcut)
        else:
            if event == 'found' and state == _challenges.SUCCESS:
                return  # already done: nothing to say
            message = self._challengeStatus(kind, part, state)
            if part == _challenges.PUZZLE:
                # Translators: Added after the announcement of an open challenge.
                message += ' ' + _('Press {shortcut} for its options.').format(shortcut=shortcut)
            elif kind != _challenges.BLOCKED and state in (_challenges.ACTION, _challenges.UNKNOWN):
                # Translators: Added after the announcement of a challenge that needs the user.
                message += ' ' + _('Press {shortcut} to go to it.').format(shortcut=shortcut)
        self._sayNext(message)

    @staticmethod
    def _sayNext(message):
        """Speak after the current sentence, so the reading of the page does not hide it."""
        try:
            from speech.priorities import Spri
            ui.message(message, speechPriority=Spri.NEXT)
        except (ImportError, TypeError):
            ui.message(message)

    @script(
        # Translators: Description of the command for verification challenges in web pages.
        description=_('Report the verification challenge on the web page (Cloudflare, reCAPTCHA, hCaptcha) '
                      'and go to it. Pressed twice, show its options and help'),
        gesture='kb:NVDA+control+shift+v',
    )
    def script_challenge(self, gesture):
        try:
            page = self._lookAtPage()
        except Exception as error:
            self._scanner.reset()
            self._record('Challenge look failed', type(error).__name__)
            ui.message(_('Could not read this page. Wait until it has loaded and try again.'))
            return
        if page is None:
            ui.message(_('Go to a web page in Chrome, Edge or Firefox first.'))
            return
        self._record('Challenge command; found: %s; frames: %d, inner documents: %d, check boxes: %d' % (', '.join(
            '%s %s %s' % (c.kind, c.part, c.state) for c in page.challenges) or 'none',
            self._scanner.frames, self._scanner.documents, self._scanner.boxes))
        if not page.challenges:
            ui.message(_('No known verification challenge was found on this page.'))
            return
        # An open puzzle comes first, then a check that needs the user.
        order = (_challenges.ACTION, _challenges.EXPIRED, _challenges.FAILED)
        challenge = min(page.challenges, key=lambda c: (
            c.part != _challenges.PUZZLE, order.index(c.state) if c.state in order else len(order)))
        status = self._challengeStatus(challenge.kind, challenge.part, challenge.state)
        if challenge.part == _challenges.PUZZLE or getLastScriptRepeatCount() > 0:
            self._showChallengeOptions(page, challenge, status)
            return
        ui.message(status)
        if challenge.checkBox is not None and challenge.state in order:
            self._goToControl(page, challenge.checkBox)

    def _goToControl(self, page, control):
        try:
            focused = _challenges.moveTo(page, control)
        except Exception as error:
            self._record('Moving to the challenge failed', type(error).__name__)
            ui.message(_('Could not go to this element. The page may have changed. Try again.'))
            return
        self._record('Moved to a challenge element: %s, focus: %s' % (control.role, focused))
        if focused and control.role == 'checkBox':
            # Translators: Spoken after the focus moved to the check box of a challenge.
            ui.message(_('Press Space to start the check.'))

    def _useControl(self, page, control, before):
        """Run the chosen line: press a button, or go to a check box or edit field."""
        if control.role not in ('button', 'link', 'menuItem'):
            self._goToControl(page, control)
            return
        try:
            _challenges.activate(control)
        except Exception as error:
            self._record('Pressing the chosen element failed', type(error).__name__)
            self._goToControl(page, control)  # the user can still press it
            return
        self._record('Chosen challenge element pressed: %s, other kind of check: %s' % (
            control.role, control.alternative))
        ui.message(_('Pressed: {label}').format(label=control.label))
        window = _capture.foregroundWindow()
        self._goTimer = wx.CallLater(1000, self._afterPress, control, before, window)

    def _afterPress(self, control, before, window, attempt=1):
        """A menu can open without NVDA saying so: offer what is new."""
        self._goTimer = None
        if self._terminated or _capture.foregroundWindow() != window:
            return
        try:
            page = self._lookAtPage()
            if page is None or not any(c.part == _challenges.PUZZLE for c in page.challenges):
                self._record('After the press: no open challenge')
                return  # the announcements of the page tell the rest
            found = _challenges.controls(page)
            focus = api.getFocusObject()
            moved = focus != control.item.obj and _challenges.focusInside(page, focus)
        except Exception as error:
            self._scanner.reset()
            self._record('Look after the press failed', type(error).__name__)
            return
        new = [c for c in found if _challenges.identities([c]) - before]
        self._record('After the press: new elements %d, menu items %d, page moved the focus: %s' % (
            len(new), sum(c.role == 'menuItem' for c in new), moved))
        if moved:
            return  # the page took the user to the right place, and NVDA read it
        if new:
            puzzle = next(c for c in page.challenges if c.part == _challenges.PUZZLE)
            # Translators: Shown above the list when a pressed button added new options.
            self._showChallengeOptions(page, puzzle, _('New options appeared.'), new)
        elif attempt == 1:
            self._goTimer = wx.CallLater(1500, self._afterPress, control, before, window, 2)
        elif control.alternative:
            ui.message(_('Nothing new appeared. This site may not offer another kind of check.'))

    def _showChallengeOptions(self, page, challenge, status, first=()):
        """first: new elements, which go to the top of the list."""
        roles = {
            # Translators: Kinds of elements in the list of challenge options.
            'checkBox': _('check box'),
            'edit': _('edit field'),
            'button': _('button'),
            'link': _('link'),
            'menuItem': _('menu item'),
        }
        labels, actions = [], []
        try:
            found = _challenges.controls(page)
        except Exception as error:
            self._record('Reading the challenge elements failed', type(error).__name__)
            found = []
        before = _challenges.identities(found)
        new = _challenges.identities(first)
        found.sort(key=lambda control: not _challenges.identities([control]) & new)
        for control in found:
            # Translators: An element in the list of challenge options.
            label = _('{label}, {role}').format(label=control.label, role=roles[control.role])
            if control.alternative:
                # Translators: Marks a button that leads to another kind of check, such as audio.
                label = _('Other kind of check: {label}').format(label=label)
            labels.append(label)
            actions.append(lambda control=control: self._useControl(page, control, before))
        if not first and _challenges.isOnePicture(challenge, found):
            self._record('Challenge looks like one picture without keyboard elements')
            # Translators: Added when the parts of a challenge picture cannot be reached with the keyboard.
            status += ' ' + _('It is one picture and may need a mouse. Try another kind of check.')
        if challenge.kind == _challenges.HCAPTCHA:
            # Translators: Option that opens the hCaptcha registration page in the browser.
            labels.append(_('Register for the hCaptcha accessibility cookie (opens a web page)'))
            actions.append(self._openHcaptchaSignup)
        if challenge.part == _challenges.PUZZLE and challenge.item is not None:
            # Translators: Option that describes the picture of the challenge with the cloud service.
            labels.append(_('Describe the picture of this challenge'))
            actions.append(lambda: self._offerCloud(describe=True, target=challenge.item.obj))
        # Translators: Option that opens advice about verification challenges.
        labels.append(_('Help when the check fails or keeps coming back'))
        actions.append(self._showChallengeHelp)
        self._record('Challenge options shown: %d, other kinds of check: %d' % (
            len(labels), sum(control.alternative for control in found)))
        self._record('Challenge elements: %s' % (', '.join('%s %d' % (
            role, sum(control.role == role for control in found)) for role in roles)))
        window = _capture.foregroundWindow()
        wx.CallAfter(_dialogs.showChallengeDialog, status, labels,
                     lambda index: self._runWhenBack(actions[index], window))

    def _openHcaptchaSignup(self):
        try:
            os.startfile(_challenges.HCAPTCHA_SIGNUP)
        except Exception as error:
            self._record('Opening the registration page failed', type(error).__name__)
            ui.message(_('Could not open the web page.'))
            return
        self._record('hCaptcha registration page opened')

    def _runWhenBack(self, action, window, attempt=1):
        """Run an option when the browser is in front again."""
        self._goTimer = None
        if self._terminated:
            return
        if _capture.foregroundWindow() != window or attempt == 1:
            if attempt >= 6:
                ui.message(_('The web page is not in front. Go back to it and try again.'))
                return
            self._goTimer = wx.CallLater(300, self._runWhenBack, action, window, attempt + 1)
            return
        action()

    def _showChallengeHelp(self):
        text = '\n\n'.join((
            # Translators: Advice about verification challenges, shown in a window.
            _('The protection service decides whether the check is accepted. The add-on cannot change that decision, '
              'but these steps solve most problems.'),
            _('1. Cloudflare often checks the browser without asking for anything. Wait half a minute before you reload the page.'),
            _('2. Check the date, time and time zone of Windows, and update the browser.'),
            _('3. Turn off ad blockers and other browser extensions for this site, then reload the page. '
              'A private window is a quick way to test this.'),
            _('4. Turn off the VPN or proxy, or try another network, such as the hotspot of your phone.'),
            _('5. Allow JavaScript and cookies for this site, or try another browser.'),
            _('6. In reCAPTCHA, choose the audio challenge. You hear a few words or digits and type them.'),
            _('7. In hCaptcha, look for the accessibility challenge in the options of the widget. Some sites do not enable it. '
              'You can also register for the accessibility cookie at www.hcaptcha.com/accessibility.'),
            _('8. If nothing helps, write to the site. Say that you use a screen reader, and give the Ray ID '
              'or the error code shown on the page.'),
        ))
        try:
            # Translators: Title of the window with advice about verification challenges.
            ui.browseableMessage(text, _('Help with verification challenges'), closeButton=True)
        except Exception as error:
            self._record('Help window failed', type(error).__name__)
            ui.message(text)

    # ---- local OCR ---------------------------------------------------

    def _handleOcrText(self, token, text):
        if token != self._ocrToken:
            return  # from an older result window, or a cloud result came since
        self.lastText = text
        if self._ocrAnnounced:
            # NVDA can refresh the result window periodically: keep the newest
            # text for the copy command, but announce only once per request.
            return
        self._ocrAnnounced = True
        self._record('OCR result length: %d' % len(text))
        if not text.strip():
            # Never finish silently.
            ui.message(_('No text was recognized. Try the cloud command: {shortcut}.').format(
                shortcut=_shortcut('cloudImage')))
            return
        if _settings.get('copyToClipboard'):
            api.copyToClip(text)
        self._announceRecognized()

    @script(
        # Translators: Description of the local OCR command.
        description=_('Recognize navigator object using NVDA built-in Windows OCR'),
        gesture='kb:NVDA+control+shift+c',
    )
    def script_readCaptcha(self, gesture):
        try:
            from contentRecog import recogUi
            if isinstance(api.getFocusObject(), recogUi.RecogResultNVDAObject):
                # Keep the current result: NVDA would not start a new one here.
                ui.message(_('A recognition result is already open. Press Escape to close it first.'))
                return
            if _capture.screenCurtainActive() and not _capture.ocrHandlesScreenCurtain():
                ui.message(_('Screen Curtain is on, so the image cannot be captured. Turn it off and try again.'))
                return
        except Exception as error:
            self._record('Check before recognition failed', type(error).__name__)
        self.lastText = None
        self._ocrToken += 1  # stop listening to an older result window
        token = self._ocrToken
        self._record('Recognition requested')
        obj = api.getNavigatorObject()
        if not obj or not getattr(obj, 'location', None):
            ui.message(_('Object has no screen location. Move the NVDA navigator to the image.'))
            return
        try:
            from contentRecog import recogUi
            # NVDA may deliver the result on a background thread, so hand it
            # over to the main thread before speaking or using the clipboard.
            recognizer = _ocr.createRecognizer(
                lambda text: wx.CallAfter(self._handleOcrText, token, text), self._record)
            self._ocrAnnounced = False
            recogUi.recognizeNavigatorObject(recognizer)
            self._record('NVDA OCR invoked; awaiting asynchronous callback')
        except Exception as error:
            self._record('Recognition failed', type(error).__name__ + ': ' + str(error))
            ui.message(_('Local recognition unavailable. Details are in the diagnostic report.'))

    @script(
        # Translators: Description of the copy command.
        description=_('Copy last recognized plain text when available'),
        gesture='kb:NVDA+control+shift+t',
    )
    def script_copyRecognized(self, gesture):
        if not self.lastText:
            ui.message(_('No plain text recognition result available to copy.'))
            return
        self._stopTyping()  # the user is going to paste it
        api.copyToClip(self.lastText)
        ui.message(_('Recognized text copied.'))

    # ---- cloud service ----------------------------------------------

    def _cloudSetup(self):
        """Read the cloud settings once. The same values are named in the consent
        dialog and used for the request, even if the settings change meanwhile."""
        provider = _settings.provider()
        return {
            'provider': provider,
            'service': _providers.DISPLAY[provider],
            'model': _settings.modelFor(provider),
            'baseUrl': _settings.get('baseUrl'),
        }

    @staticmethod
    def _slot(setup):
        return _providers.keySlot(setup['provider'], setup['baseUrl'])

    @staticmethod
    def _keyOptional(setup):
        # An OpenAI-compatible service on this computer may work without a key.
        return setup['provider'] == _providers.COMPATIBLE and _providers.isLocalUrl(setup['baseUrl'])

    def _apiKey(self, setup):
        try:
            return _keystore.loadKey(self._slot(setup))
        except FileNotFoundError:
            if self._keyOptional(setup):
                return None
            raise

    def _keyAvailable(self, setup):
        return _keystore.keyExists(self._slot(setup)) or self._keyOptional(setup)

    @script(
        # Translators: Description of the API key command.
        description=_('Set the API key of the selected cloud service securely (Windows DPAPI)'),
        gesture='kb:NVDA+control+shift+g',
    )
    def script_setApiKey(self, gesture):
        self._record('API key dialog requested')
        setup = self._cloudSetup()
        try:
            slot = self._slot(setup)
        except _providers.CloudError as error:
            ui.message(_errorMessage(error.kind, setup['service']))
            return
        wx.CallAfter(_dialogs.showKeyDialog, setup['provider'], slot)

    @script(
        # Translators: Description of the connection test command.
        description=_('Test the saved API key of the selected cloud service with a text-only request'),
        gesture='kb:NVDA+control+shift+k',
    )
    def script_testConnection(self, gesture):
        setup = self._cloudSetup()
        service = setup['service']
        try:
            key = self._apiKey(setup)
        except _providers.CloudError as error:
            ui.message(_errorMessage(error.kind, service))
            return
        except FileNotFoundError:
            ui.message(_('No saved API key. Set one with {shortcut}.').format(shortcut=_shortcut('setApiKey')))
            return
        except Exception as error:
            self._record('Key load failed', type(error).__name__)
            ui.message(_('Cannot read the saved key. Check the diagnostic report.'))
            return
        ui.message(_('Testing the connection to {service} without sending an image.').format(service=service))

        def worker():
            try:
                text = _providers.testConnection(setup['provider'], key, setup['model'], setup['baseUrl'])
            except _providers.CloudError as error:
                wx.CallAfter(self._testFailed, service, error)
                return
            wx.CallAfter(self._testSucceeded, service, bool(text))

        threading.Thread(target=worker, daemon=True, name='CaptchaAssistantConnectionTest').start()

    def _testSucceeded(self, service, hasText):
        self._record('%s text-only test succeeded; response received=%s' % (service, hasText))
        ui.message(_('Connection to {service} successful.').format(service=service) if hasText
                   else _('{service} responded without text.').format(service=service))

    def _testFailed(self, service, error):
        self._record('%s text-only test failed' % service, str(error))
        ui.message(_errorMessage(error.kind, service))

    @script(
        # Translators: Description of the cloud image command.
        description=_('Read the text in the navigator image with the selected cloud service, without a confirmation'),
        gesture='kb:NVDA+control+shift+a',
    )
    def script_cloudImage(self, gesture):
        self._offerCloud(describe=False)

    @script(
        # Translators: Description of the command that describes a picture.
        description=_('Describe the navigator image with the selected cloud service after explicit consent'),
        gesture='kb:NVDA+control+shift+d',
    )
    def script_describeImage(self, gesture):
        self._offerCloud(describe=True)

    def _offerCloud(self, describe, target=None):
        """Check everything that can be checked, then send
        the image (text) or ask for consent first (description).
        describe: True to describe the picture, False to read only its text.
        target: an object to use instead of the navigator object."""
        self._stopTyping()  # an older answer must not be typed for a new image
        setup = self._cloudSetup()
        setup['describe'] = describe
        setup['wholeWindow'] = False
        if self._pendingSince is not None:
            # A second request would only cost more and drop the first answer.
            self._announceWaiting()
            return
        problem = _providers.checkSetup(setup['provider'], setup['model'], setup['baseUrl'])
        if problem:
            # Do not ask for consent when the request could not be sent anyway.
            ui.message(_errorMessage(problem, setup['service']))
            return
        if not self._keyAvailable(setup):
            ui.message(_('No saved API key. Set one with {shortcut}.').format(shortcut=_shortcut('setApiKey')))
            return
        if _capture.screenCurtainActive():
            self._reportScreenCurtain()
            return
        obj = target or api.getNavigatorObject()
        if not obj or not getattr(obj, 'location', None):
            ui.message(_('Navigator object has no screen location.'))
            return
        if describe and target is None:
            isPicture = False
            try:
                obj, isPicture = _capture.findPicture(obj)
            except Exception as error:
                self._record('Picture search failed', type(error).__name__)
            self._record('Element to describe: role %s, picture: %s' % (
                getattr(getattr(obj, 'role', None), 'name', 'unknown'), isPicture))
            if not isPicture and _capture.tooSmallForPicture(obj.location):
                # A button, a label or a line of text: the picture is somewhere
                # else in the window, so offer the window instead.
                window = api.getForegroundObject()
                if window and getattr(window, 'location', None):
                    obj = window
                    setup['wholeWindow'] = True
                    self._record('Not a picture; offering the whole window')
        setup['obj'] = obj
        try:
            # Check the place and size now, so the user is never asked for
            # consent for an image that could not be captured anyway.
            setup['window'] = _capture.topWindow(obj)
            _capture.currentRect(obj, setup['window'])
        except _capture.NotVisible:
            self._reportNotVisible()
            return
        except OSError as error:
            self._record('Cloud request not offered; window lookup failed', type(error).__name__)
            ui.message(_('Could not prepare the image. Check the diagnostic report.'))
            return
        except (ValueError, TypeError):
            self._record('Cloud request not offered; rectangle empty or larger than %d pixels' % _capture.MAX_SIDE)
            ui.message(_('The object is too large or has no size. Move the navigator to the image itself.'))
            return
        self._record('Cloud %s offered to %s; navigator rectangle available' % (
            'description' if describe else 'text request', setup['service']))
        if not describe:
            # The command itself is the decision: a CAPTCHA can expire quickly.
            if self._captureTimer is not None:
                self._captureTimer.Stop()
            self._startCloud(setup)
            return
        # For a custom service the dialog also names the host the image goes to.
        label = _providers.describeEndpoint(setup['provider'], setup['baseUrl'])
        wx.CallAfter(_dialogs.showConsentDialog, label,
                     lambda: self._consentAccepted(setup), self._consentDeclined, setup['wholeWindow'])

    def _reportScreenCurtain(self):
        self._record('Cloud request stopped; Screen Curtain is on')
        ui.message(_('Screen Curtain is on, so the image cannot be captured. Turn it off and try again.'))

    def _reportNotVisible(self):
        self._record('Cloud request stopped; object is not fully visible')
        ui.message(_('The image is not fully visible on the screen. No image was sent. Move to it again and retry.'))

    def _consentDeclined(self):
        self._record('Cloud image consent declined; no capture or upload')
        ui.delayedMessage(_('Cancelled. No image sent.'))

    def _consentAccepted(self, setup):
        self._record('Cloud image consent accepted')
        # The dialog is already hidden (see _dialogs); also let focus return
        # to the application before taking the screenshot.
        if self._captureTimer is not None:
            self._captureTimer.Stop()
        self._captureTimer = wx.CallLater(350, self._startCloud, setup)

    def _startCloud(self, setup, attempt=1):
        self._captureTimer = None
        if self._terminated:
            return
        service = setup['service']
        if _capture.screenCurtainActive():
            self._reportScreenCurtain()
            return
        try:
            if _capture.foregroundWindow() != setup['window']:
                if attempt < 5:  # the application may need a moment to come back
                    self._captureTimer = wx.CallLater(300, self._startCloud, setup, attempt + 1)
                    return
                # Another window may cover the image: never send that instead.
                self._record('Cloud request stopped; another window is in front')
                ui.message(_('Another window is in front of the image. No image was sent. Try again.'))
                return
            key = self._apiKey(setup)
            # Ask for the location again: the page may have moved while the
            # consent dialog was open.
            rect = _capture.currentRect(setup['obj'], setup['window'])
            png, dimensions = _capture.capturePng(rect, forText=not setup['describe'])
            self._record('Image captured; dimensions: %sx%s' % dimensions, '%d KB' % (len(png) // 1024 + 1))
        except _capture.NotVisible:
            self._reportNotVisible()
            return
        except Exception as error:
            self._record('Cloud capture or key load failed', type(error).__name__)
            ui.message(_('Could not prepare the image. Check the diagnostic report.'))
            return
        self._stopTyping()  # an older answer must not be typed for a new image
        self._requestId += 1
        requestId = self._requestId
        self._pendingSince = time.monotonic()
        self._waitingService = service
        self._waitTimer = wx.CallLater(self._WAIT_NOTICE_MS, self._stillWaiting)
        language = _settings.descriptionLanguage()
        describe = setup['describe']
        if not describe:
            self._record('Model for text: %s' % (
                _providers.textModel(setup['provider'], setup['model']) or 'default'))
            fingerprint = hashlib.sha256(png).digest()
            if fingerprint == self._lastImage:
                self._record('Same image as the previous text request')
                # Translators: Spoken when the user asks to read the image that was read last time,
                # for example because the navigator has not moved to the next image.
                ui.message(_('This is the same image as last time.'))
            self._lastImage = fingerprint
        ui.message((_('Describing the image with {service}.') if describe
                    else _('Analyzing the image with {service}.')).format(service=service))

        def onFallback(reason, model):
            wx.CallAfter(self._record, 'Using the second model %s' % model, reason)

        def worker():
            try:
                if describe:
                    text = _providers.describe(
                        setup['provider'], key, png, setup['model'], setup['baseUrl'], language, onFallback,
                        setup['wholeWindow'])
                else:
                    text = _providers.transcribe(
                        setup['provider'], key, png, setup['model'], setup['baseUrl'], onFallback)
            except _providers.CloudError as error:
                wx.CallAfter(self._cloudFailed, requestId, service, error)
                return
            wx.CallAfter(self._cloudSucceeded, requestId, service, text, describe, dimensions, setup['window'])

        threading.Thread(target=worker, daemon=True, name='CaptchaAssistantCloudImage').start()

    # How often to say that the answer has not come yet.
    _WAIT_NOTICE_MS = 10000

    def _announceWaiting(self):
        ui.message(_('Still waiting for the answer of {service}.').format(service=self._waitingService))

    def _stillWaiting(self):
        self._waitTimer = None
        if self._pendingSince is None or self._terminated:
            return
        self._announceWaiting()
        self._waitTimer = wx.CallLater(self._WAIT_NOTICE_MS, self._stillWaiting)

    def _requestEnded(self):
        """Stop the waiting notices. Return how many seconds the request took."""
        if self._waitTimer is not None:
            try:
                self._waitTimer.Stop()
            except Exception:
                pass
            self._waitTimer = None
        started, self._pendingSince = self._pendingSince, None
        return 0 if started is None else round(time.monotonic() - started)

    def _cloudFailed(self, requestId, service, error):
        if requestId != self._requestId:
            return  # a newer request replaced this one
        seconds = self._requestEnded()
        self._record('%s image request failed after %d seconds' % (service, seconds), str(error))
        ui.message(_errorMessage(error.kind, service))

    def _cloudSucceeded(self, requestId, service, text, describe=False, dimensions=None, window=None):
        if requestId != self._requestId:
            return
        self._record('%s answered after %d seconds' % (service, self._requestEnded()))
        if not text:
            self._record('%s image completed with no text' % service)
            ui.message(_('{service} returned no text.').format(service=service))
            return
        if describe:
            if dimensions and max(dimensions) < _capture.SMALL_SIDE:
                text = _('Note: the element is small, {width} by {height} pixels. It may be an icon or a label and not the picture you want.').format(
                    width=dimensions[0], height=dimensions[1]) + '\n\n' + text
            self._showDescription(text, service)
        else:
            self._deliver(text, service, window)

    # ---- diagnostics commands ---------------------------------------

    @script(
        # No default shortcut: NVDA+Shift+D is NVDA's own audio ducking command.
        # Translators: Description of the save report command.
        description=_('Save CAPTCHA Assistant diagnostic report'),
    )
    def script_saveDiagnostic(self, gesture):
        import os
        try:
            folder = _keystore.dataDir()
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, 'diagnostic.txt')
            with open(path, 'w', encoding='utf-8') as stream:
                stream.write(self._makeReport())
            ui.message(_('Diagnostic report saved in the add-on folder inside the NVDA configuration.'))
        except Exception as error:
            log.error('CAPTCHA Assistant report save failed: %s', error)
            ui.message(_('Could not save the diagnostic report.'))

    @script(
        # Translators: Description of the copy report command.
        description=_('Copy CAPTCHA Assistant diagnostic report'),
        gesture='kb:NVDA+control+shift+l',
    )
    def script_copyDiagnostic(self, gesture):
        try:
            api.copyToClip(self._makeReport())
            ui.message(_('Diagnostic report copied to the clipboard.'))
        except Exception as error:
            log.error('CAPTCHA Assistant report copy failed: %s', error)
            ui.message(_('Could not copy the diagnostic report.'))
