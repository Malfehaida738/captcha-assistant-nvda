# -*- coding: utf-8 -*-
"""Cloud vision providers (standard library only): Google Gemini, OpenAI,
Anthropic Claude and any OpenAI-compatible service. Never logs keys."""
import base64
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

GEMINI = 'gemini'
OPENAI = 'openai'
ANTHROPIC = 'anthropic'
COMPATIBLE = 'compatible'

# Order shown in the settings panel.
ORDER = (GEMINI, OPENAI, ANTHROPIC, COMPATIBLE)
DISPLAY = {
    GEMINI: 'Google Gemini',
    OPENAI: 'OpenAI',
    ANTHROPIC: 'Anthropic Claude',
    COMPATIBLE: 'OpenAI-compatible service',
}
# Models checked against each provider's documentation to accept image input.
DEFAULT_MODELS = {
    GEMINI: 'gemini-3.5-flash-lite',
    OPENAI: 'gpt-6.1-terra',
    ANTHROPIC: 'claude-haiku-5-5',
    COMPATIBLE: '',
}
DEFAULT_PROVIDER = GEMINI

_GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
_OPENAI_URL = 'https://api.openai.com/v1/chat/completions'
_ANTHROPIC_URL = 'https://api.anthropic.com/v1/messages'
_ANTHROPIC_VERSION = '2023-06-01'
# Generous, because reasoning models spend part of this budget before answering.
_MAX_TOKENS = 2048
_PROMPT = ('Transcribe clearly visible ordinary text in this image. Preserve case and digits. '
           'If uncertain, say so. Do not invent text.')
_TEST_PROMPT = 'Reply with OK only.'
_LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


class CloudError(Exception):
    """kind: auth, quota, model, novision, network, timeout, server, blocked, url or other."""

    def __init__(self, kind, status=None):
        super().__init__(kind + (' HTTP %s' % status if status else ''))
        self.kind = kind
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: they could carry the key to another site."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def isLocalUrl(url):
    try:
        return (urllib.parse.urlparse(url).hostname or '').lower() in _LOCAL_HOSTS
    except ValueError:
        return False


def validateBaseUrl(url):
    """Return a cleaned base URL, or raise CloudError('url'). Plain http is only
    accepted for services running on this computer."""
    url = (url or '').strip().rstrip('/')
    if url.lower().endswith('/chat/completions'):
        url = url[:-len('/chat/completions')]  # the full endpoint was pasted
    try:
        parts = urllib.parse.urlparse(url)
    except ValueError:
        raise CloudError('url') from None
    if not parts.hostname or parts.scheme not in ('http', 'https'):
        raise CloudError('url')
    if parts.scheme == 'http' and not isLocalUrl(url):
        raise CloudError('url')
    return url


def describeEndpoint(provider, baseUrl):
    """Short text for the diagnostic report: never includes a path or a key."""
    if provider != COMPATIBLE:
        return DISPLAY[provider]
    try:
        return '%s (%s)' % (DISPLAY[provider], urllib.parse.urlparse(baseUrl).hostname or 'unset')
    except ValueError:
        return DISPLAY[provider]


def classify(error):
    """Turn any exception raised while talking to a service into a CloudError."""
    if isinstance(error, CloudError):
        return error
    if isinstance(error, urllib.error.HTTPError):
        code = error.code
        body = ''
        try:
            body = error.read().decode('utf-8', 'replace')[:2000].lower()
        except Exception:
            pass
        if code in (401, 403) or 'api_key_invalid' in body or 'api key not valid' in body:
            return CloudError('auth', code)
        if code in (402, 429):  # 402: no credit left
            return CloudError('quota', code)
        if code in (400, 415, 422) and any(w in body for w in ('image', 'vision', 'multimodal', 'modalit')):
            return CloudError('novision', code)
        if code == 404:
            return CloudError('model', code)
        if code >= 500:
            return CloudError('server', code)
        return CloudError('other', code)
    if isinstance(error, (socket.timeout, TimeoutError)):
        return CloudError('timeout')
    if isinstance(error, urllib.error.URLError):
        if isinstance(getattr(error, 'reason', None), (socket.timeout, TimeoutError)):
            return CloudError('timeout')
        return CloudError('network')
    if isinstance(error, OSError):
        return CloudError('network')
    return CloudError('other')


def _post(url, headers, payload, timeout=35):
    headers = dict(headers)
    headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers=headers, method='POST')
    with _opener.open(request, timeout=timeout) as response:
        return json.load(response)


# ---- request builders: return (url, headers, payload) --------------------

def _png64(png):
    return base64.b64encode(png).decode('ascii')


def _build(provider, key, model, baseUrl, png):
    """png=None builds a text-only request (connection test)."""
    model = (model or DEFAULT_MODELS.get(provider) or '').strip()
    if not model:
        raise CloudError('model')
    if key is not None and (not key.isascii() or any(c.isspace() or ord(c) < 32 for c in key)):
        raise CloudError('auth')  # such a key cannot be sent in a header
    prompt = _PROMPT if png else _TEST_PROMPT
    if provider == GEMINI:
        parts = [{'text': prompt}]
        if png:
            parts.append({'inlineData': {'mimeType': 'image/png', 'data': _png64(png)}})
        if model.startswith('models/'):
            model = model[len('models/'):]
        # No temperature: Google's Gemini 3 guide says to keep the default.
        return (_GEMINI_URL.format(model=urllib.parse.quote(model, safe='.-_')),
                {'x-goog-api-key': key},
                {'contents': [{'role': 'user', 'parts': parts}]})
    if provider == ANTHROPIC:
        content = []
        if png:
            content.append({'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': _png64(png)}})
        content.append({'type': 'text', 'text': prompt})
        return (_ANTHROPIC_URL,
                {'x-api-key': key, 'anthropic-version': _ANTHROPIC_VERSION},
                {'model': model, 'max_tokens': _MAX_TOKENS, 'messages': [{'role': 'user', 'content': content}]})
    # OpenAI and OpenAI-compatible: Chat Completions format.
    content = [{'type': 'text', 'text': prompt}]
    if png:
        content.append({'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + _png64(png)}})
    payload = {'model': model, 'messages': [{'role': 'user', 'content': content}]}
    headers = {'Authorization': 'Bearer ' + key} if key else {}
    if provider == OPENAI:
        url = _OPENAI_URL
        payload['max_completion_tokens'] = _MAX_TOKENS
    else:
        url = validateBaseUrl(baseUrl) + '/chat/completions'
        payload['max_tokens'] = _MAX_TOKENS
        payload['temperature'] = 0
    return url, headers, payload


# ---- response parsers -----------------------------------------------------

def _parseGemini(result):
    if (result.get('promptFeedback') or {}).get('blockReason'):
        raise CloudError('blocked')
    first = (result.get('candidates') or [{}])[0] or {}
    if first.get('finishReason') in ('SAFETY', 'PROHIBITED_CONTENT', 'BLOCKLIST'):
        raise CloudError('blocked')
    parts = (first.get('content') or {}).get('parts') or []
    return '\n'.join(p.get('text', '') for p in parts if isinstance(p, dict)).strip()


def _parseAnthropic(result):
    if result.get('stop_reason') == 'refusal':
        raise CloudError('blocked')
    blocks = result.get('content') or []
    return '\n'.join(b.get('text') or '' for b in blocks if isinstance(b, dict) and b.get('type') == 'text').strip()


def _parseChat(result):
    error = result.get('error')
    if error and not result.get('choices'):
        # Some services answer HTTP 200 with an error object inside.
        code = error.get('code') if isinstance(error, dict) else None
        code = code if isinstance(code, int) else None
        kind = {401: 'auth', 403: 'auth', 402: 'quota', 429: 'quota', 404: 'model'}.get(code)
        raise CloudError(kind or ('server' if code and code >= 500 else 'other'), code)
    choice = (result.get('choices') or [{}])[0] or {}
    if choice.get('finish_reason') == 'content_filter':
        raise CloudError('blocked')
    message = choice.get('message') or {}
    if message.get('refusal'):
        raise CloudError('blocked')
    content = message.get('content')
    if isinstance(content, list):
        content = '\n'.join(p.get('text', '') for p in content if isinstance(p, dict))
    return (content or '').strip()


_PARSERS = {GEMINI: _parseGemini, ANTHROPIC: _parseAnthropic, OPENAI: _parseChat, COMPATIBLE: _parseChat}


def _run(provider, key, model, baseUrl, png):
    try:
        url, headers, payload = _build(provider, key, model, baseUrl, png)
        return _PARSERS[provider](_post(url, headers, payload))
    except Exception as error:
        raise classify(error) from None


def checkSetup(provider, model, baseUrl=''):
    """Return an error kind when a request cannot even be built (no model name,
    invalid address), otherwise None. Sends nothing."""
    try:
        _build(provider, 'x', model, baseUrl, None)
    except CloudError as error:
        return error.kind
    return None


def testConnection(provider, key, model, baseUrl=''):
    """Text-only request: no image leaves the computer."""
    return _run(provider, key, model, baseUrl, None)


def transcribe(provider, key, png, model, baseUrl=''):
    return _run(provider, key, model, baseUrl, png)
