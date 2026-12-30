# NVDA CAPTCHA Assistant

An NVDA add-on that reads the text in CAPTCHA images and other images on screen, and describes ordinary pictures.

It works in two ways:

- **Local recognition** with NVDA's built-in Windows OCR. Nothing leaves your computer.
- **Cloud recognition** (optional) with a service you choose. The text command sends the image as soon as you press it. The describe command asks first, and the default answer is No.

## Features

- Reads the text of the image under the NVDA navigator object.
- Describes ordinary pictures in the language of NVDA or in another language you choose.
- Speaks the recognized text, and can spell it character by character.
- For a CAPTCHA that asks a simple arithmetic question, such as 37 + 6 = ?, speaks the question and its answer. The answer is calculated on your computer.
- Can type the answer for you when you enter an empty edit field (off by default; turn it on in the settings). It never presses Enter.
- Tells you about Cloudflare Turnstile, Cloudflare security pages, Google reCAPTCHA and hCaptcha in Chrome, Edge and Firefox, takes you to them, and reports whether the check succeeded, failed, expired or keeps coming back. This works on your computer, without a cloud service. You complete the check yourself.
- Optional cloud services: Google Gemini, OpenAI, Anthropic Claude, or any OpenAI-compatible service (for example OpenRouter, Groq, or a local server such as Ollama or LM Studio).
- Each service, and each custom server, has its own API key, stored encrypted with Windows DPAPI.
- A settings category in NVDA Settings: service, model name, service address, description language, speaking, spelling and clipboard options.
- A diagnostic report that contains no images, page text, keys or passwords.
- English and Arabic interface and help.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| NVDA+Control+Shift+C | Read the image with local OCR |
| NVDA+Control+Shift+A | Read only the text in the image with the selected cloud service; sent at once, without a confirmation |
| NVDA+Control+Shift+D | Describe a picture with the selected cloud service, after confirmation |
| NVDA+Control+Shift+V | Report the verification challenge on the web page and go to it; pressed twice, show its options and help |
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
| Google Gemini | gemini-helium for descriptions, gemini-3.5-flash-lite for text |
| OpenAI | gpt-6.3-astra |
| Anthropic Claude | claude-sonnet-5-6 |
| OpenAI-compatible | you enter the address and the model name |

Plain `http` addresses are accepted only for services running on your own computer.

## Privacy

- Local recognition never uses the network.
- Nothing is sent until you press a cloud command. The text command sends the image under the NVDA navigator at once, so check where the navigator is. The describe command asks first and names the service that will receive the image.
- Nothing is sent when the image is not fully visible, when another window covers it, or when NVDA's Screen Curtain is on.
- Descriptions are written by an AI model and can contain mistakes. Do not rely on them for medicine, money or safety.
- The add-on does nothing on secure screens such as the Windows sign-in screen.

Use this add-on only where you are allowed to. Some websites do not permit automated solving of their CAPTCHAs.

## Requirements

NVDA 2026.1 or later, on Windows.

## Building from source

Zip `manifest.ini`, `COPYING.txt` and the `globalPlugins`, `locale` and `doc` folders into an archive, with `manifest.ini` at its top level, and rename it to `NVDA-CAPTCHA-Assistant-<version>.nvda-addon`.

## Status

Version 0.7.6 is the current stable version. The ready-made add-on file is published on the [Releases page](https://github.com/Malfehaida738/captcha-assistant-nvda/releases). See [CHANGELOG.md](CHANGELOG.md) for what changed.

## Author

Mohammed Alfehaida

## License

GPL-2.0. See the LICENSE file.
