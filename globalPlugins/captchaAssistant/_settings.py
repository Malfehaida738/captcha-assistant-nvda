# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Alfehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""Add-on settings stored in NVDA's configuration, with a panel in NVDA Settings."""
import addonHandler
import config
import languageHandler
import wx
import ui
from gui import guiHelper
from gui.settingsDialogs import NVDASettingsDialog, SettingsPanel
from logHandler import log

from . import _dialogs, _keystore, _providers

addonHandler.initTranslation()

SECTION = 'captchaAssistant'
DEFAULTS = {
    'provider': _providers.DEFAULT_PROVIDER,
    'baseUrl': '',
    'descriptionLanguage': '',  # empty means: the language of NVDA
    'speakResult': True,
    'spellResult': True,
    'copyToClipboard': False,
    'typeResult': False,
    'detectChallenges': True,
}
for _id in _providers.ORDER:
    DEFAULTS['model_' + _id] = ''  # empty means: use the provider's default model
_SPEC = {
    'provider': 'string(default="%s")' % _providers.DEFAULT_PROVIDER,
    'baseUrl': 'string(default="")',
    'descriptionLanguage': 'string(default="")',
    'speakResult': 'boolean(default=True)',
    'spellResult': 'boolean(default=True)',
    'copyToClipboard': 'boolean(default=False)',
    'typeResult': 'boolean(default=False)',
    'detectChallenges': 'boolean(default=True)',
    'model': 'string(default="")',  # 0.3.0 setting: the Gemini model
}
for _id in _providers.ORDER:
    _SPEC['model_' + _id] = 'string(default="")'


_LEGACY_DEFAULT_MODEL = 'gemini-2.5-flash'


def register():
    config.conf.spec[SECTION] = _SPEC


def get(name):
    try:
        return config.conf[SECTION][name]
    except Exception:
        return DEFAULTS.get(name, '')


def provider():
    value = get('provider')
    return value if value in _providers.ORDER else _providers.DEFAULT_PROVIDER


def modelFor(providerId):
    """The model chosen for a provider, or the provider's default."""
    value = (get('model_' + providerId) or '').strip()
    if not value and providerId == _providers.GEMINI:
        value = (get('model') or '').strip()  # carried over from 0.3.0
        if value == _LEGACY_DEFAULT_MODEL:
            value = ''  # 0.3.0 saved its default; new projects can no longer use it
    return value or _providers.DEFAULT_MODELS[providerId]


def descriptionLanguage():
    """Code of the language in which pictures are described."""
    return (get('descriptionLanguage') or '').strip() or languageHandler.getLanguage() or 'en'


def _languageChoices(selected):
    """(code, name) pairs. The first entry follows the language of NVDA."""
    try:
        # NVDA gives the names in its own language. "Windows" is not a language code.
        languages = [pair for pair in languageHandler.getAvailableLanguages(presentational=True)
                     if pair[0] != 'Windows']
    except Exception:
        log.debugWarning('CAPTCHA Assistant: language list failed', exc_info=True)
        languages = [('ar', 'العربية, ar'), ('en', 'English, en')]
    if selected and selected not in [code for code, name in languages]:
        languages.append((selected, selected))  # keep a language that is no longer listed
    # Translators: First entry in the list of languages for picture descriptions.
    return [('', _('Same as NVDA'))] + languages


class CaptchaAssistantSettingsPanel(SettingsPanel):
    # Translators: Title of the add-on's category in NVDA Settings.
    title = _('CAPTCHA Assistant')

    def makeSettings(self, settingsSizer):
        helper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)
        self._ids = list(_providers.ORDER)
        self._models = {i: modelFor(i) if i != _providers.COMPATIBLE else get('model_' + i) for i in self._ids}
        self._current = provider()
        # Translators: Label of the list where the cloud service is chosen.
        self.providerChoice = helper.addLabeledControl(
            _('Cloud &service:'), wx.Choice, choices=[_providers.DISPLAY[i] for i in self._ids])
        self.providerChoice.SetSelection(self._ids.index(self._current))
        # Translators: Label of the model name field of the selected service.
        self.modelEdit = helper.addLabeledControl(_('&Model name:'), wx.TextCtrl)
        self.modelEdit.SetValue(self._models[self._current])
        # Translators: Label of the service address field (OpenAI-compatible service only).
        self.urlEdit = helper.addLabeledControl(_('Service add&ress (OpenAI-compatible only):'), wx.TextCtrl)
        self.urlEdit.SetValue(get('baseUrl'))
        chosen = get('descriptionLanguage')
        self._languages = _languageChoices(chosen)
        # Translators: Label of the list where the language of picture descriptions is chosen.
        self.languageChoice = helper.addLabeledControl(
            _('Picture description &language:'), wx.Choice, choices=[name for code, name in self._languages])
        self.languageChoice.SetSelection([code for code, name in self._languages].index(chosen))
        # Translators: Check box. When on, the recognized text is spoken.
        self.speakCheck = helper.addItem(wx.CheckBox(self, label=_('S&peak the recognized text')))
        self.speakCheck.SetValue(get('speakResult'))
        # Translators: Check box. When on, the text is also spelled letter by letter.
        self.spellCheck = helper.addItem(wx.CheckBox(self, label=_('Sp&ell the recognized text character by character')))
        self.spellCheck.SetValue(get('spellResult'))
        # Translators: Check box. When on, results are copied to the clipboard automatically.
        self.copyCheck = helper.addItem(wx.CheckBox(self, label=_('C&opy the result to the clipboard automatically')))
        self.copyCheck.SetValue(get('copyToClipboard'))
        # Translators: Check box. When on, the answer of the cloud text command is typed in the edit field the user enters.
        self.typeCheck = helper.addItem(wx.CheckBox(self, label=_('&Type the answer when I enter an empty edit field')))
        self.typeCheck.SetValue(get('typeResult'))
        # Translators: Check box. When on, the add-on says when a web page has a Cloudflare, reCAPTCHA or hCaptcha check.
        self.detectCheck = helper.addItem(wx.CheckBox(self, label=_('Tell me about &verification challenges in web pages')))
        self.detectCheck.SetValue(get('detectChallenges'))
        # Translators: Button that opens the dialog for entering the API key of the selected service.
        self.setKeyButton = helper.addItem(wx.Button(self, label=_('Set API &key of the selected service...')))
        # Translators: Button that deletes the saved API key of the selected service.
        self.deleteKeyButton = helper.addItem(wx.Button(self, label=_('&Delete the saved API key of the selected service')))
        self.providerChoice.Bind(wx.EVT_CHOICE, self._onProviderChanged)
        self.setKeyButton.Bind(wx.EVT_BUTTON, self._onSetKey)
        self.deleteKeyButton.Bind(wx.EVT_BUTTON, self._onDeleteKey)
        self.urlEdit.Bind(wx.EVT_TEXT, self._onUrlChanged)
        self._refresh()

    def _onUrlChanged(self, event):
        event.Skip()
        self._refresh()  # each custom server has its own key

    def _slot(self):
        """Where the key of the selected service is stored, or None for a bad address."""
        try:
            return _providers.keySlot(self._selected(), self.urlEdit.GetValue())
        except _providers.CloudError:
            return None

    def _showUrlError(self):
        import gui
        gui.messageBox(
            _('The service address is not valid. Use an https address, or http only for a service on this computer.'),
            # Translators: Title of the error shown when the settings cannot be saved.
            _('CAPTCHA Assistant'), wx.OK | wx.ICON_ERROR, self)
        self.urlEdit.SetFocus()

    def _selected(self):
        index = self.providerChoice.GetSelection()
        return self._ids[index] if index >= 0 else self._current

    def _refresh(self):
        selected = self._selected()
        self.urlEdit.Enable(selected == _providers.COMPATIBLE)
        slot = self._slot()
        self.deleteKeyButton.Enable(slot is not None and _keystore.keyExists(slot))

    def _onProviderChanged(self, event):
        self._models[self._current] = self.modelEdit.GetValue().strip()  # keep what was typed
        self._current = self._selected()
        self.modelEdit.SetValue(self._models[self._current])
        self._refresh()

    def _onSetKey(self, event):
        slot = self._slot()
        if slot is None:
            self._showUrlError()  # the key is tied to the server, so the address comes first
            return
        _dialogs.showKeyDialog(self._selected(), slot, parent=self, modal=True)
        self._refresh()

    def _onDeleteKey(self, event):
        import gui
        selected = self._selected()
        slot = self._slot()
        if slot is None:
            return
        answer = gui.messageBox(
            # Translators: Confirmation before deleting a saved API key. {service} is the name of the cloud service.
            _('Delete the saved API key of {service}? This cannot be undone.').format(
                service=_providers.DISPLAY[selected]),
            # Translators: Title of the delete confirmation.
            _('Delete API key'),
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self)
        if answer != wx.YES:
            return
        try:
            removed = _keystore.deleteKey(slot)
        except OSError:
            # Translators: Spoken when the saved API key could not be deleted.
            message = _('Could not delete the saved API key.')
        else:
            # Translators: Spoken after the saved API key was deleted, or when none was found.
            message = _('The saved API key was deleted.') if removed else _('No saved API key was found.')
        ui.delayedMessage(message)
        self._refresh()

    def isValid(self):
        """Refuse to save an address that could never be used, instead of
        reporting it only at the first cloud request."""
        url = self.urlEdit.GetValue().strip()
        # The field is disabled for the other services, so it must not block saving there.
        if url and self._selected() == _providers.COMPATIBLE and self._slot() is None:
            self._showUrlError()
            return False
        return super().isValid()

    def onSave(self):
        section = config.conf[SECTION]
        self._models[self._current] = self.modelEdit.GetValue().strip()
        for providerId in self._ids:
            value = self._models[providerId]
            # Storing the default as "empty" lets future default updates reach the user.
            section['model_' + providerId] = '' if value == _providers.DEFAULT_MODELS[providerId] else value
        section['model'] = ''  # the 0.3.0 setting is now kept in model_gemini
        section['provider'] = self._selected()
        url = self.urlEdit.GetValue().strip()
        try:
            section['baseUrl'] = _providers.validateBaseUrl(url) if url else ''
        except _providers.CloudError:
            pass  # another service is selected: keep the last valid address
        section['descriptionLanguage'] = self._languages[max(self.languageChoice.GetSelection(), 0)][0]
        section['speakResult'] = self.speakCheck.GetValue()
        section['spellResult'] = self.spellCheck.GetValue()
        section['copyToClipboard'] = self.copyCheck.GetValue()
        section['typeResult'] = self.typeCheck.GetValue()
        section['detectChallenges'] = self.detectCheck.GetValue()


def addPanel():
    if CaptchaAssistantSettingsPanel not in NVDASettingsDialog.categoryClasses:
        NVDASettingsDialog.categoryClasses.append(CaptchaAssistantSettingsPanel)


def removePanel():
    if CaptchaAssistantSettingsPanel in NVDASettingsDialog.categoryClasses:
        NVDASettingsDialog.categoryClasses.remove(CaptchaAssistantSettingsPanel)
