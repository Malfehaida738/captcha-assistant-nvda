# -*- coding: utf-8 -*-
# Copyright (C) 2026 Mohammed Alfehaida
# This file is covered by the GNU General Public License, version 2.
# See the file COPYING.txt for more details.
"""Key entry and consent dialogs. Hotkey-triggered dialogs are modeless so they
never block NVDA's event loop."""
import addonHandler
import ui
import wx

from . import _keystore, _providers

addonHandler.initTranslation()

_keyDialog = None
_consentDialog = None


def _show(dialog):
    import gui
    gui.mainFrame.prePopup()
    dialog.Show()
    dialog.Raise()
    gui.mainFrame.postPopup()


def showKeyDialog(provider, slot, parent=None, modal=False, onSaved=None):
    """Ask for the API key of a provider and store it under slot.
    modal=True is for use inside NVDA Settings."""
    global _keyDialog
    import gui
    if _keyDialog is not None:
        try:
            if getattr(_keyDialog, 'slot', None) == slot:
                _keyDialog.Raise()
                _keyDialog.field.SetFocus()
                return
            _keyDialog.Destroy()  # a dialog for another service is still open
        except RuntimeError:
            pass
        _keyDialog = None
    name = _providers.DISPLAY[provider]
    # Translators: Title of the key dialog. {service} is the name of the cloud service.
    dialog = wx.Dialog(parent or gui.mainFrame, title=_('NVDA CAPTCHA Assistant - {service}').format(service=name),
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
    panel = wx.Panel(dialog)
    layout = wx.BoxSizer(wx.VERTICAL)
    # Translators: Label above the key field. {service} is the name of the cloud service.
    layout.Add(wx.StaticText(panel, label=_('{service} API key (do not share it):').format(service=name)), 0, wx.ALL, 10)
    field = wx.TextCtrl(panel, style=wx.TE_PASSWORD | wx.TE_PROCESS_ENTER)
    layout.Add(field, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
    buttons = wx.StdDialogButtonSizer()
    save = wx.Button(panel, wx.ID_OK, _('Save'))
    cancel = wx.Button(panel, wx.ID_CANCEL, _('Cancel'))
    buttons.AddButton(save)
    buttons.AddButton(cancel)
    buttons.Realize()
    layout.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 10)
    panel.SetSizer(layout)
    outer = wx.BoxSizer(wx.VERTICAL)
    outer.Add(panel, 1, wx.EXPAND)
    dialog.SetSizerAndFit(outer)
    dialog.SetMinSize((420, 160))
    dialog.field = field
    dialog.slot = slot
    dialog.SetEscapeId(wx.ID_CANCEL)

    def close():
        global _keyDialog
        if _keyDialog is dialog:
            _keyDialog = None
        if modal:
            dialog.EndModal(wx.ID_CANCEL)
        dialog.Destroy()

    def onSave(event):
        key = field.GetValue().strip()
        if not key:
            ui.message(_('Empty key not saved.'))
            return
        try:
            _keystore.saveKey(slot, key)
        except Exception:
            ui.message(_('Could not save the API key.'))
            return
        close()
        # Delayed, so that the focus change does not interrupt it.
        ui.delayedMessage(_('API key saved securely.'))
        if onSaved:
            onSaved()

    save.Bind(wx.EVT_BUTTON, onSave)
    field.Bind(wx.EVT_TEXT_ENTER, onSave)
    cancel.Bind(wx.EVT_BUTTON, lambda event: close())
    dialog.Bind(wx.EVT_CLOSE, lambda event: close())
    _keyDialog = dialog
    if modal:
        wx.CallAfter(field.SetFocus)
        dialog.ShowModal()
    else:
        _show(dialog)
        wx.CallAfter(field.SetFocus)


def showConsentDialog(service, onYes, onNo, wholeWindow=False):
    """Ask before any image leaves the computer. The default button is No.
    service is the name shown to the user (with the host for a custom service).
    wholeWindow: say clearly that the whole window is sent, not one element."""
    global _consentDialog
    import gui
    if _consentDialog is not None:
        # A newer request replaces the old question, so the answer always
        # belongs to the object and service named in the dialog on screen.
        try:
            _consentDialog.Destroy()
        except RuntimeError:
            pass
        _consentDialog = None
    dialog = wx.Dialog(gui.mainFrame, title=_('NVDA CAPTCHA Assistant'), style=wx.DEFAULT_DIALOG_STYLE)
    panel = wx.Panel(dialog)
    layout = wx.BoxSizer(wx.VERTICAL)
    if wholeWindow:
        # Translators: Consent question when the navigator is not on a picture.
        message = _('The navigator is on a button or a text, not on a picture. '
                    'Send an image of the whole window to {service}? '
                    'Everything visible in the window is sent, including personal information. '
                    'Default is No.').format(service=service)
    else:
        # Translators: Consent question. {service} is the name of the cloud service.
        message = _('Send an image of the selected object to {service}? '
                    'It may contain personal information. Default is No.').format(service=service)
    layout.Add(wx.StaticText(panel, label=message), 0, wx.ALL, 12)
    buttons = wx.StdDialogButtonSizer()
    yes = wx.Button(panel, wx.ID_YES, _('Yes, send'))
    no = wx.Button(panel, wx.ID_NO, _('No, cancel'))
    buttons.AddButton(yes)
    buttons.AddButton(no)
    buttons.Realize()
    layout.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 12)
    panel.SetSizer(layout)
    outer = wx.BoxSizer(wx.VERTICAL)
    outer.Add(panel, 1, wx.EXPAND)
    dialog.SetSizerAndFit(outer)
    dialog.SetMinSize((530, 150))
    dialog.SetEscapeId(wx.ID_NO)
    no.SetDefault()

    def close():
        global _consentDialog
        if _consentDialog is dialog:
            _consentDialog = None
        # Hide at once: wx deletes the window only when idle, and it must not
        # still cover the image when the screenshot is taken.
        dialog.Hide()
        dialog.Destroy()

    def answer(callback):
        def handler(event):
            close()
            callback()
        return handler

    yes.Bind(wx.EVT_BUTTON, answer(onYes))
    no.Bind(wx.EVT_BUTTON, answer(onNo))
    dialog.Bind(wx.EVT_CLOSE, answer(onNo))
    _consentDialog = dialog
    _show(dialog)
    wx.CallAfter(no.SetFocus)


def closeAll():
    global _keyDialog, _consentDialog
    for dialog in (_keyDialog, _consentDialog):
        if dialog is not None:
            try:
                dialog.Destroy()
            except Exception:
                pass
    _keyDialog = None
    _consentDialog = None
