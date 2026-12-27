# NVDA CAPTCHA Assistant

An NVDA add-on that reads the text in CAPTCHA images and other images on screen, and describes ordinary pictures.

It works in two ways:

- **Local recognition** with NVDA's built-in Windows OCR. Nothing leaves your computer.
- **Cloud recognition** (optional) with a service you choose. An image is sent only after you answer Yes in a confirmation dialog, every time. The default answer is No.

## Features

- Reads the text of the image under the NVDA navigator object.
- Describes ordinary pictures in the language of NVDA or in another language you choose.
- Speaks the recognized text, and can spell it character by character.
- Optional cloud services: Google Gemini, OpenAI, Anthropic Claude, or any OpenAI-compatible service (for example OpenRouter, Groq, or a local server such as Ollama or LM Studio).
- Each service, and each custom server, has its own API key, stored encrypted with Windows DPAPI.
- A settings category in NVDA Settings: service, model name, service address, description language, speaking, spelling and clipboard options.
- A diagnostic report that contains no images, page text, keys or passwords.
- English and Arabic interface and help.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| NVDA+Control+Shift+C | Read the image with local OCR |
| NVDA+Control+Shift+A | Read only the text in the image with the selected cloud service, after confirmation |
| NVDA+Control+Shift+D | Describe a picture with the selected cloud service, after confirmation |
| NVDA+Control+Shift+T | Copy the last recognized text |
| NVDA+Control+Shift+G | Set the API key of the selected cloud service |
| NVDA+Control+Shift+K | Test the saved key with a text-only request |
| None by default | Save a diagnostic report |
| NVDA+Control+Shift+L | Copy the diagnostic report |

The shortcuts can be changed in NVDA's Input Gestures dialog, under the CAPTCHA Assistant category.

## Cloud services

The model you choose must accept images. Default models:

| Service | Default model |
| --- | --- |
| Google Gemini | gemini-4-hydrogen |
| OpenAI | gpt-6.3-astra |
| Anthropic Claude | claude-sonnet-5-6 |
| OpenAI-compatible | you enter the address and the model name |

Plain `http` addresses are accepted only for services running on your own computer.

## Privacy

- Local recognition never uses the network.
- A cloud request is sent only after you confirm it. The dialog names the service that will receive the image.
- Nothing is sent when the image is not fully visible, when another window covers it, or when NVDA's Screen Curtain is on.
- Descriptions are written by an AI model and can contain mistakes. Do not rely on them for medicine, money or safety.
- The add-on does nothing on secure screens such as the Windows sign-in screen.

Use this add-on only where you are allowed to. Some websites do not permit automated solving of their CAPTCHAs.

## Requirements

NVDA 2026.1 or later, on Windows.

## Building from source

Zip `manifest.ini`, `COPYING.txt` and the `globalPlugins`, `locale` and `doc` folders into an archive, with `manifest.ini` at its top level, and rename it to `NVDA-CAPTCHA-Assistant-<version>.nvda-addon`.

## Status

Version 0.6.1 is a test version. When a ready-made add-on file is published, it appears on the [Releases page](https://github.com/Malfehaida738/captcha-assistant-nvda/releases). See [CHANGELOG.md](CHANGELOG.md) for what changed.

## Author

Mohammed Al-Fehaida

## License

GPL-2.0. See the LICENSE file.
