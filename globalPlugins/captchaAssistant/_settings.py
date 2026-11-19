# -*- coding: utf-8 -*-
"""Add-on settings stored in NVDA's configuration, with a panel in NVDA Settings."""
import addonHandler
import config
import wx
import ui
from gui import guiHelper
from gui.settingsDialogs import NVDASettingsDialog, SettingsPanel

from . import _dialogs, _keystore, _providers

addonHandler.initTranslation()

SECTION = 'captchaAssistant'
DEFAULTS = {
    'provider': _providers.DEFAULT_PROVIDER,
    'baseUrl': '',
    'speakResult': True,
    'spellResult': True,
    'copyToClipboard': False,
}
for _id in _providers.ORDER:
    DEFAULTS['model_' + _id] = ''  # empty means: use the provider's default model
_SPEC = {
    'provider': 'string(default="%s")' % _providers.DEFAULT_PROVIDER,
    'baseUrl': 'string(default="")',
    'speakResult': 'boolean(default=True)',
    'spellResult': 'boolean(default=True)',
    'copyToClipboard': 'boolean(default=False)',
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
        # Translators: Check box. When on, the recognized text is spoken.
        self.speakCheck = helper.addItem(wx.CheckBox(self, label=_('S&peak the recognized text')))
        self.speakCheck.SetValue(get('speakResult'))
        # Translators: Check box. When on, the text is also spelled letter by letter.
        self.spellCheck = helper.addItem(wx.CheckBox(self, label=_('Sp&ell the recognized text character by character')))
        self.spellCheck.SetValue(get('spellResult'))
        # Translators: Check box. When on, results are copied to the clipboard automatically.
        self.copyCheck = helper.addItem(wx.CheckBox(self, label=_('C&opy the result to the clipboard automatically')))
        self.copyCheck.SetValue(get('copyToClipboard'))
        # Translators: Button that opens the dialog for entering the API key of the selected service.
        self.setKeyButton = helper.addItem(wx.Button(self, label=_('Set API &key of the selected service...')))
        # Translators: Button that deletes the saved API key of the selected service.
        self.deleteKeyButton = helper.addItem(wx.Button(self, label=_('&Delete the saved API key of the selected service')))
        self.providerChoice.Bind(wx.EVT_CHOICE, self._onProviderChanged)
        self.setKeyButton.Bind(wx.EVT_BUTTON, self._onSetKey)
        self.deleteKeyButton.Bind(wx.EVT_BUTTON, self._onDeleteKey)
        self._refresh()

    def _selected(self):
        index = self.providerChoice.GetSelection()
        return self._ids[index] if index >= 0 else self._current

    def _refresh(self):
        selected = self._selected()
        self.urlEdit.Enable(selected == _providers.COMPATIBLE)
        self.deleteKeyButton.Enable(_keystore.keyExists(selected))

    def _onProviderChanged(self, event):
        self._models[self._current] = self.modelEdit.GetValue().strip()  # keep what was typed
        self._current = self._selected()
        self.modelEdit.SetValue(self._models[self._current])
        self._refresh()

    def _onSetKey(self, event):
        _dialogs.showKeyDialog(self._selected(), parent=self, modal=True)
        self._refresh()

    def _onDeleteKey(self, event):
        try:
            removed = _keystore.deleteKey(self._selected())
        except Exception:
            removed = False
        # Translators: Spoken after the saved API key was deleted, or when none was found.
        ui.message(_('The saved API key was deleted.') if removed else _('No saved API key was found.'))
        self._refresh()

    def onSave(self):
        section = config.conf[SECTION]
        self._models[self._current] = self.modelEdit.GetValue().strip()
        for providerId in self._ids:
            value = self._models[providerId]
            # Storing the default as "empty" lets future default updates reach the user.
            section['model_' + providerId] = '' if value == _providers.DEFAULT_MODELS[providerId] else value
        section['model'] = ''  # the 0.3.0 setting is now kept in model_gemini
        section['provider'] = self._selected()
        section['baseUrl'] = self.urlEdit.GetValue().strip()
        section['speakResult'] = self.speakCheck.GetValue()
        section['spellResult'] = self.spellCheck.GetValue()
        section['copyToClipboard'] = self.copyCheck.GetValue()


def addPanel():
    if CaptchaAssistantSettingsPanel not in NVDASettingsDialog.categoryClasses:
        NVDASettingsDialog.categoryClasses.append(CaptchaAssistantSettingsPanel)


def removePanel():
    if CaptchaAssistantSettingsPanel in NVDASettingsDialog.categoryClasses:
        NVDASettingsDialog.categoryClasses.remove(CaptchaAssistantSettingsPanel)
