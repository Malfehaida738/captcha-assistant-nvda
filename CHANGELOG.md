# Changelog

## 0.7.6

- An open reCAPTCHA challenge is announced, and its audio option listed first, also when its frame is hidden from screen readers.

## 0.7.5

- reCAPTCHA is recognized by its inner document or by its check box, because its frame can be hidden from screen readers.

## 0.7.4

- reCAPTCHA is also recognized when the browser does not give the address of its frame, as on pages of Google itself.

## 0.7.3

- The options of an hCaptcha challenge say when it seems to be one picture that may need a mouse.
- New option for hCaptcha: open the registration page for its accessibility cookie.

## 0.7.2

- Choosing a button, link or menu item in the list of challenge options now presses it, like the Activate button of the NVDA Elements List. If a menu or new options open, they are listed first.
- Menu items inside a challenge are listed.
- Pages that NVDA cannot search no longer add an error to the report.

## 0.7.1

- A new challenge is announced once, when its state is known, instead of first as unknown.
- While a picture or audio challenge is open, the list of options shows only its own elements, so the check box behind it cannot restart the check by mistake. Links to policies come last.

## 0.7.0

- New: help with human verification challenges in Chrome, Edge and Firefox: Cloudflare Turnstile, the Cloudflare security page, Google reCAPTCHA and hCaptcha. The add-on says when a challenge appears, whether it needs you or only needs time, and whether it succeeded, failed, expired or keeps coming back.
- New command NVDA+Control+Shift+V: report the challenge and go to its check box. Press it twice for a list of its elements, other kinds of check such as audio, and help.
- New setting, on by default: tell me about verification challenges in web pages.
- Detection is local: no image, address or page text is sent. You complete the check yourself; the add-on does not click, answer or transcribe anything for you.
- The diagnostic report names the kind and state of a challenge, never the site.

## 0.6.10

- Better descriptions of numbered tiles and of pictures with a missing piece: every tile is listed with its number, and the place of the gap and the separate pieces are described.

## 0.6.9

- Answer typing: an answer that was not used is dropped as soon as you copy it, use another cloud command, or enter a field that has text, so it cannot be typed in the field of the next image. It waits for one minute instead of two.
- The add-on says which text it typed.
- The text command tells you when the image is the same as last time.

## 0.6.8

- New setting, off by default: type the answer of the cloud text command when you enter an empty edit field in the same window, within two minutes. Password fields and fields with text are left alone, and Enter is never pressed.

## 0.6.7

- When the cloud text command reads a simple arithmetic question, such as 37 + 6 = ?, the add-on also speaks the answer. The copy command then copies only the answer. The answer is calculated on the computer, not by the AI model.

## 0.6.6

- The text command (NVDA+Control+Shift+A) sends the image at once, without a confirmation dialog. The describe command still asks first.

## 0.6.5

- Stronger reading of short codes: small images are enlarged, faint text gets more contrast, and the request explains how to treat noise and overlapping letters.
- With the default Gemini setting, the text command uses gemini-3.5-flash-lite directly, so there is no waiting. Descriptions still try gemini-helium first.

## 0.6.4

- When the navigator is on a button, a label or a line of text, the describe command offers to send the whole window, so that the picture and its text are found. The consent question says so clearly.

## 0.6.3

- The second Gemini model is used after 15 seconds instead of 30, and then directly for the next 30 minutes.
- The description starts with a note when the captured element is small, because it may be an icon and not the picture.
- The diagnostic report shows what kind of element was captured.

## 0.6.2

- The default Gemini model is now gemini-helium. The previous one often did not answer in time.
- When the default Gemini model is overloaded or does not answer within 30 seconds, the add-on tries gemini-3.5-flash-lite once, with the same key. A model you chose yourself is never replaced.
- The diagnostic report shows the size of the image and whether the second model was used.
- The author name is now written "Mohammed Alfehaida", as in the other add-ons.

## 0.6.1

- Faster answers from the default Gemini model, by asking for a low thinking level.
- When the navigator is on a link around a picture, the picture itself is described. A line of text is not sent.
- A notice every 10 seconds while waiting, and no second request meanwhile. The diagnostic report shows how long an answer took.

## 0.6.0

- New setting: the language of picture descriptions. The default is the language of NVDA.

## 0.5.0

- New command, NVDA+Control+Shift+D, that describes ordinary pictures and opens the description in a window.

## 0.4.3

- Local recognition moved to NVDA+Control+Shift+C, and saving the report has no default shortcut. The old shortcuts blocked NVDA's own commands.
- Newer default models for Gemini, OpenAI and Claude.
- The image location is checked again after consent. Nothing is sent if the image is hidden, covered, or behind the Screen Curtain.
- Each custom server has its own API key, so a key is never sent to a different server.
- Incomplete answers are no longer read as complete, and error messages are more precise.
- An invalid service address no longer blocks saving the settings of another service.
- Messages name the shortcuts the user really has.
- Arabic add-on name and description, and the license text inside the package.
