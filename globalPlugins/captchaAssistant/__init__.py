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
from scriptHandler import script

addonHandler.initTranslation()

from . import _arithmetic, _capture, _dialogs, _keystore, _ocr, _providers, _settings, _typing  # noqa: E402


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

    def _offerCloud(self, describe):
        """Check everything that can be checked, then send
        the image (text) or ask for consent first (description).
        describe: True to describe the picture, False to read only its text."""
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
        obj = api.getNavigatorObject()
        if not obj or not getattr(obj, 'location', None):
            ui.message(_('Navigator object has no screen location.'))
            return
        if describe:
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
