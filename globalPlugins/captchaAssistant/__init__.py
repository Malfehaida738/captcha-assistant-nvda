# -*- coding: utf-8 -*-
"""NVDA CAPTCHA Assistant.

Local recognition uses NVDA's built-in Windows OCR. Cloud recognition (Google
Gemini, OpenAI, Anthropic Claude or an OpenAI-compatible service) only ever runs
after an explicit consent dialog for each image."""
import datetime
import sys
import threading

import addonHandler
import api
import globalPluginHandler
import ui
import wx
from logHandler import log
from scriptHandler import script

addonHandler.initTranslation()

from . import _capture, _dialogs, _keystore, _ocr, _providers, _settings  # noqa: E402


def _errorMessage(kind, service):
    messages = {
        # Translators: Cloud service error messages. {service} is the name of the service.
        'auth': _('{service} rejected the API key. Set a valid key in the add-on settings.'),
        'quota': _('The {service} request limit was reached. Try again later.'),
        'model': _('The model name or the address was not found by {service}. Check them in the add-on settings.'),
        'novision': _('The selected model of {service} may not accept images. Choose a model that supports images in the add-on settings.'),
        'network': _('Could not reach {service}. Check the internet connection.'),
        'timeout': _('{service} took too long to respond.'),
        'server': _('The {service} service reported an error. Try again later.'),
        'blocked': _('{service} declined to process this image.'),
        'url': _('The service address is not valid. Use an https address, or http only for a service on this computer.'),
    }
    template = messages.get(kind, _('The {service} request failed. Save a diagnostic report with NVDA+Shift+D.'))
    return template.format(service=service)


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
        _settings.register()
        _settings.addPanel()
        self._record('Add-on loaded')

    def terminate(self):
        self._requestId += 1  # ignore any answer that is still on its way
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
            'Cloud upload: OPTIONAL, explicit confirmation for every image',
            '',
        ]
        for event in self.events:
            suffix = (' | ' + event['detail']) if event['detail'] else ''
            lines.append('%s | %s%s' % (event['time'], event['event'], suffix))
        return '\n'.join(lines) + '\n'

    # ---- delivering a result ----------------------------------------

    def _deliver(self, text, source):
        """Speak (and optionally spell and copy) a recognized text."""
        self._ocrToken += 1  # an open OCR result window must not replace this text
        self.lastText = text
        self._record('%s result length: %d' % (source, len(text)))
        if _settings.get('speakResult'):
            ui.message(text)
            if _settings.get('spellResult'):
                try:
                    import speech
                    speech.speakSpelling(text)
                except Exception as error:
                    self._record('Spelling failed', type(error).__name__)
        else:
            # Never finish silently.
            ui.message(_('Text recognized. Copy with NVDA+Control+Shift+T.'))
        if _settings.get('copyToClipboard'):
            api.copyToClip(text)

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
            return
        if _settings.get('copyToClipboard'):
            api.copyToClip(text)
        ui.message(_('Text recognized. Copy with NVDA+Control+Shift+T.'))

    @script(
        # Translators: Description of the local OCR command.
        description=_('Recognize navigator object using NVDA built-in Windows OCR'),
        gesture='kb:NVDA+shift+c',
    )
    def script_readCaptcha(self, gesture):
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
            ui.message(_('Local recognition unavailable. Generate a report with NVDA+Shift+D.'))

    @script(
        # Translators: Description of the copy command.
        description=_('Copy last recognized plain text when available'),
        gesture='kb:NVDA+control+shift+t',
    )
    def script_copyRecognized(self, gesture):
        if not self.lastText:
            ui.message(_('No plain text recognition result available to copy.'))
            return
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
    def _keyOptional(setup):
        # An OpenAI-compatible service on this computer may work without a key.
        return setup['provider'] == _providers.COMPATIBLE and _providers.isLocalUrl(setup['baseUrl'])

    def _apiKey(self, setup):
        try:
            return _keystore.loadKey(setup['provider'])
        except FileNotFoundError:
            if self._keyOptional(setup):
                return None
            raise

    def _keyAvailable(self, setup):
        return _keystore.keyExists(setup['provider']) or self._keyOptional(setup)

    @script(
        # Translators: Description of the API key command.
        description=_('Set the API key of the selected cloud service securely (Windows DPAPI)'),
        gesture='kb:NVDA+control+shift+g',
    )
    def script_setApiKey(self, gesture):
        self._record('API key dialog requested')
        wx.CallAfter(_dialogs.showKeyDialog, _settings.provider())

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
        except FileNotFoundError:
            ui.message(_('No saved API key. Set one with NVDA+Control+Shift+G.'))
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
        description=_('Describe navigator image with the selected cloud service after explicit consent'),
        gesture='kb:NVDA+control+shift+a',
    )
    def script_cloudImage(self, gesture):
        setup = self._cloudSetup()
        if not self._keyAvailable(setup):
            ui.message(_('Set the API key first with NVDA+Control+Shift+G.'))
            return
        problem = _providers.checkSetup(setup['provider'], setup['model'], setup['baseUrl'])
        if problem:
            # Do not ask for consent when the request could not be sent anyway.
            ui.message(_errorMessage(problem, setup['service']))
            return
        obj = api.getNavigatorObject()
        if not obj or not getattr(obj, 'location', None):
            ui.message(_('Navigator object has no screen location.'))
            return
        setup['rect'] = tuple(obj.location)
        self._record('Cloud request offered to %s; navigator rectangle available' % setup['service'])
        # For a custom service the dialog also names the host the image goes to.
        label = _providers.describeEndpoint(setup['provider'], setup['baseUrl'])
        wx.CallAfter(_dialogs.showConsentDialog, label,
                     lambda: self._consentAccepted(setup), self._consentDeclined)

    def _consentDeclined(self):
        self._record('Cloud image consent declined; no capture or upload')
        ui.message(_('Cancelled. No image sent.'))

    def _consentAccepted(self, setup):
        self._record('Cloud image consent accepted')
        # Let focus return to the application before taking the screenshot.
        wx.CallLater(350, self._startCloud, setup)

    def _startCloud(self, setup):
        service = setup['service']
        try:
            key = self._apiKey(setup)
            png, dimensions = _capture.capturePng(setup['rect'])
            self._record('Image captured after consent; dimensions: %sx%s' % dimensions)
        except Exception as error:
            self._record('Cloud capture or key load failed', type(error).__name__)
            ui.message(_('Could not prepare the image. Check the diagnostic report.'))
            return
        self._requestId += 1
        requestId = self._requestId
        ui.message(_('Analyzing the image with {service}.').format(service=service))

        def worker():
            try:
                text = _providers.transcribe(setup['provider'], key, png, setup['model'], setup['baseUrl'])
            except _providers.CloudError as error:
                wx.CallAfter(self._cloudFailed, requestId, service, error)
                return
            wx.CallAfter(self._cloudSucceeded, requestId, service, text)

        threading.Thread(target=worker, daemon=True, name='CaptchaAssistantCloudImage').start()

    def _cloudFailed(self, requestId, service, error):
        if requestId != self._requestId:
            return  # a newer request replaced this one
        self._record('%s image request failed' % service, str(error))
        ui.message(_errorMessage(error.kind, service))

    def _cloudSucceeded(self, requestId, service, text):
        if requestId != self._requestId:
            return
        if not text:
            self._record('%s image completed with no text' % service)
            ui.message(_('{service} returned no text.').format(service=service))
            return
        self._deliver(text, service)

    # ---- diagnostics commands ---------------------------------------

    @script(
        # Translators: Description of the save report command.
        description=_('Save CAPTCHA Assistant diagnostic report'),
        gesture='kb:NVDA+shift+d',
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
