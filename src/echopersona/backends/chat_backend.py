"""Conversation backends: reviewed local fallback, local Ollama, local Transformers, and opt-in hosted API."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import socket
import threading
from time import perf_counter
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urlparse

from ..config import Settings
from ..models import ConversationReply, ConversationRequest
from ..privacy import redact_secrets, require_cloud_opt_in
from .errors import (
    BackendError,
    BackendTimeoutError,
    DependencyMissingError,
    InvalidOutputError,
    ModelDownloadError,
    ResourceLimitError,
)


def _trim_at_sentence(text: str, limit: int) -> str:
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) <= limit:
        return text
    candidate = text[:limit]
    for sep in ('. ', '! ', '? '):
        idx = candidate.rfind(sep)
        if idx >= max(40, limit // 3):
            return candidate[: idx + 1].strip()
    idx = candidate.rfind(' ')
    if idx >= 40:
        return candidate[:idx].rstrip(',;:') + '.'
    return candidate.rstrip()


class RuleBasedFallbackChatBackend:
    """Deterministic, reviewed local conversational baseline requiring zero model weights.

    Adapts wording to the latest user message, recent-turn conversation state,
    and approved persona facts without inventing memories or making clinical claims.
    """

    name = 'Local reviewed conversational baseline (no LLM)'
    model_id = 'reviewed-local-baseline-v1'
    is_cloud = False

    def health_check(self) -> str:
        return 'Local reviewed conversational baseline ready (offline, no model download required).'

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def generate_reply(self, request: ConversationRequest) -> ConversationReply:
        start = perf_counter()
        user_messages = [m for m in request.messages if m.role == 'user']
        latest = user_messages[-1].content.strip() if user_messages else ''
        lower = latest.lower()
        state = request.conversation_state
        intent = state.delivery_intent if state else 'neutral_chat'
        topic = (state.active_topic or '').strip() if state else ''
        goal = (state.active_goal or '').strip() if state else ''
        cited_ids: list[str] = []

        # Memory / recall question check: ground strictly in approved facts or acknowledge uncertainty.
        asks_memory = any(
            cue in lower
            for cue in (
                'do you remember',
                'remember when',
                'what did we',
                'what is my',
                'tell me about my',
                'what do you know about',
            )
        )
        if asks_memory:
            if request.approved_facts:
                top_fact = request.approved_facts[0]
                cited_ids.append(top_fact.memory_id)
                reply = (
                    f'From the notes you approved for this profile, I have that {top_fact.content.rstrip(".")}. '
                    'Let me know if you want to add or correct anything else.'
                )
            else:
                reply = (
                    'I do not have an approved note about that in this persona profile, and I do not want to invent a memory. '
                    'You are welcome to tell me about it or add it as an approved note if you want me to keep track of it.'
                )
        elif any(cue in lower for cue in ('stop for now', 'take a break', 'pause here', 'end the session', 'goodbye', 'bye for now')):
            reply = 'Of course, we can pause right here whenever you like. Take care, and come back only if and when you want to.'
        elif intent == 'motivation':
            focus = goal or topic or 'this next step'
            reply = (
                f'That sounds like a clear shift into action. Let us focus on {focus} and turn that energy into one concrete first step. '
                'What is the first piece you want to tackle right now?'
            )
        elif intent == 'celebration':
            focus = topic or 'that progress'
            reply = (
                f'That is wonderful news about {focus} — you put real effort into getting here. '
                'Take a moment to enjoy it, and tell me what stood out most to you.'
            )
        elif intent == 'practical_planning':
            focus = goal or topic or 'your plan'
            reply = (
                f'Let us break {focus} into manageable steps so it feels steady and clear. '
                'Which step feels most important to start with first?'
            )
        elif intent == 'supportive_deescalation':
            reply = (
                'It sounds like this has been genuinely frustrating, and it makes sense to feel worn down by it. '
                'We can slow down for a moment — would you like to talk through what happened or pick one small thing to simplify?'
            )
        elif intent == 'reassurance':
            focus = f' around {topic}' if topic else ''
            reply = (
                f'It makes sense that things feel heavy{focus}. You do not have to carry everything all at once. '
                'We can take this one steady step at a time — what would feel most helpful right now?'
            )
        elif intent == 'reflection':
            focus = f' about {topic}' if topic else ''
            reply = (
                f'Thank you for sharing what has been on your mind{focus}. '
                'It is completely okay to sit with those thoughts at your own pace. Would you like to talk more about it or keep things quiet and simple?'
            )
        elif intent == 'explanation':
            focus = topic or 'that question'
            if request.approved_facts:
                top_fact = request.approved_facts[0]
                cited_ids.append(top_fact.memory_id)
                reply = (
                    f'Looking at {focus}, one relevant approved detail we noted is: {top_fact.content.rstrip(".")}. '
                    'Let us walk through the details clearly — which part would you like to look at first?'
                )
            else:
                reply = (
                    f'Happy to walk through {focus} clearly. '
                    'Tell me which part you want to focus on, and we can take it step by step.'
                )
        else:
            if len(user_messages) > 1 and (goal or topic):
                focus = goal or topic
                reply = (
                    f'Got it — staying with {focus}, how would you like to move forward from here?'
                )
            elif request.approved_facts:
                top_fact = request.approved_facts[0]
                cited_ids.append(top_fact.memory_id)
                reply = (
                    f'I am here and listening. Keeping your approved note in mind ({top_fact.content.rstrip(".")}), '
                    'what would you like to focus on together?'
                )
            else:
                reply = (
                    'I am here as an AI simulation in your authorized voice profile. '
                    'What is on your mind today, and how would you like to approach it?'
                )

        reply = _trim_at_sentence(reply, request.max_reply_chars)
        return ConversationReply(
            reply_text=reply,
            spoken_text=reply,
            finish_reason='stop',
            provider='local_reviewed_fallback',
            model_id=self.model_id,
            elapsed_seconds=round(perf_counter() - start, 4),
            warnings=[],
            used_fallback=False,
            cited_fact_ids=cited_ids,
        )


class OllamaChatBackend:
    """Localhost-only Ollama chat backend (no cloud data transfer)."""

    name = 'Local Ollama Chat'
    is_cloud = False

    def __init__(
        self,
        model_id: str = 'llama3.2:3b',
        base_url: str = 'http://127.0.0.1:11434',
        timeout_seconds: int = 45,
    ) -> None:
        parsed = urlparse(base_url)
        host = (parsed.hostname or '').lower()
        if host not in {'127.0.0.1', 'localhost', '::1'}:
            raise ValueError('OllamaChatBackend only permits localhost URLs.')
        self.model_id = model_id
        self.base_url = base_url.rstrip('/')
        self.timeout_seconds = timeout_seconds
        self._lock = threading.Lock()

    def health_check(self) -> str:
        req = urlrequest.Request(f'{self.base_url}/api/tags', method='GET')
        try:
            with urlrequest.urlopen(req, timeout=2) as resp:
                if resp.status == 200:
                    return f'Local Ollama reachable at {self.base_url} (configured model: {self.model_id}).'
        except Exception:
            pass
        return f'Local Ollama not currently reachable at {self.base_url}. Start Ollama or use the local reviewed baseline.'

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def generate_reply(self, request: ConversationRequest) -> ConversationReply:
        start = perf_counter()
        messages_payload = [{'role': 'system', 'content': request.system_prompt}]
        for msg in request.messages:
            messages_payload.append({'role': msg.role, 'content': msg.content})
        body = json.dumps(
            {
                'model': self.model_id,
                'messages': messages_payload,
                'stream': False,
                'options': {
                    'temperature': 0.5,
                    'num_predict': max(80, request.max_reply_chars // 3),
                },
            }
        ).encode('utf-8')
        req = urlrequest.Request(
            f'{self.base_url}/api/chat',
            data=body,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with self._lock:
            try:
                with urlrequest.urlopen(req, timeout=self.timeout_seconds) as resp:
                    raw = resp.read().decode('utf-8')
            except (TimeoutError, socket.timeout) as exc:
                raise BackendTimeoutError('Local Ollama chat timed out before completing a reply.') from exc
            except urlerror.HTTPError as exc:
                raise BackendError(f'Local Ollama returned HTTP {exc.code}. Check that model "{self.model_id}" is pulled.') from exc
            except urlerror.URLError as exc:
                raise BackendError(f'Could not reach local Ollama at {self.base_url}.') from exc
        try:
            parsed = json.loads(raw)
            content = str(((parsed.get('message') or {}).get('content')) or '').strip()
        except Exception as exc:
            raise InvalidOutputError('Local Ollama returned malformed JSON output.') from exc
        if not content:
            raise InvalidOutputError('Local Ollama returned an empty reply.')
        return ConversationReply(
            reply_text=content,
            spoken_text=content,
            finish_reason=str(parsed.get('done_reason') or 'stop'),
            provider='ollama_local',
            model_id=self.model_id,
            elapsed_seconds=round(perf_counter() - start, 3),
        )


class TransformersChatBackend:
    """Optional lazy local Hugging Face Transformers causal LM backend."""

    name = 'Local Transformers Chat'
    is_cloud = False

    def __init__(self, model_id: str, device: str = 'auto') -> None:
        self.model_id = model_id
        self.device = device
        self._tokenizer = None
        self._model = None
        self._lock = threading.Lock()

    def health_check(self) -> str:
        if importlib.util.find_spec('transformers') and importlib.util.find_spec('torch'):
            return f'Transformers + PyTorch installed (model "{self.model_id}" loads on demand).'
        return 'transformers/torch not installed; install requirements-chat.txt or use Ollama / fallback.'

    def load(self) -> None:
        with self._lock:
            self._load_unlocked()

    def _load_unlocked(self) -> None:
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise DependencyMissingError(
                'Missing transformers/torch dependency. Install requirements-chat.txt.'
            ) from exc
        resolved = self.device
        if resolved == 'auto':
            resolved = (
                'cuda'
                if torch.cuda.is_available()
                else 'mps'
                if hasattr(torch.backends, 'mps') and torch.backends.mps.is_available()
                else 'cpu'
            )
        try:
            self._tokenizer = AutoTokenizer.from_pretrained(self.model_id)
            self._model = AutoModelForCausalLM.from_pretrained(self.model_id)
            self._model.to(resolved)
        except MemoryError as exc:
            raise ResourceLimitError(f'Insufficient memory to load {self.model_id} on {resolved}.') from exc
        except Exception as exc:
            msg = str(exc).lower()
            if any(tok in msg for tok in ('connection', 'download', 'huggingface', 'http', 'offline')):
                raise ModelDownloadError(f'Could not download local chat model "{self.model_id}".') from exc
            raise BackendError(f'Could not load local chat model "{self.model_id}" on {resolved}.') from exc

    def generate_reply(self, request: ConversationRequest) -> ConversationReply:
        start = perf_counter()
        with self._lock:
            self._load_unlocked()
            try:
                import torch
                messages = [{'role': 'system', 'content': request.system_prompt}]
                messages.extend({'role': m.role, 'content': m.content} for m in request.messages)
                if hasattr(self._tokenizer, 'apply_chat_template'):
                    prompt = self._tokenizer.apply_chat_template(
                        messages, tokenize=False, add_generation_prompt=True
                    )
                else:
                    prompt = '\n'.join(f'{m["role"].upper()}: {m["content"]}' for m in messages) + '\nASSISTANT:'
                inputs = self._tokenizer(prompt, return_tensors='pt').to(self._model.device)
                max_new = max(48, request.max_reply_chars // 4)
                with torch.no_grad():
                    out = self._model.generate(
                        **inputs,
                        max_new_tokens=max_new,
                        do_sample=True,
                        temperature=0.6,
                        pad_token_id=self._tokenizer.eos_token_id,
                    )
                generated_ids = out[0][inputs['input_ids'].shape[-1]:]
                text = self._tokenizer.decode(generated_ids, skip_special_tokens=True).strip()
                if not text:
                    raise InvalidOutputError('Local Transformers model returned an empty reply.')
                return ConversationReply(
                    reply_text=text,
                    spoken_text=text,
                    finish_reason='stop',
                    provider='transformers_local',
                    model_id=self.model_id,
                    elapsed_seconds=round(perf_counter() - start, 3),
                )
            except (BackendError, ValueError):
                raise
            except Exception as exc:
                raise BackendError('Local Transformers chat generation failed.') from exc

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._tokenizer = None


class HostedOpenAICompatibleChatBackend:
    """Explicitly opted-in hosted OpenAI-compatible chat backend (disabled by default)."""

    name = 'Hosted OpenAI-compatible Chat (opt-in)'
    is_cloud = True

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.model_id = settings.chat_model
        self.base_url = settings.chat_base_url.rstrip('/')
        self.timeout_seconds = settings.chat_timeout_seconds

    def health_check(self) -> str:
        if not self._settings.allow_cloud_chat:
            return 'Hosted chat disabled (ALLOW_CLOUD_CHAT=false).'
        has_key = bool(os.getenv('CLOUD_CHAT_API_KEY', '').strip())
        return (
            f'Hosted chat enabled for {self.model_id} (API key configured).'
            if has_key
            else 'Hosted chat enabled, but CLOUD_CHAT_API_KEY is not set in local environment.'
        )

    def load(self) -> None:
        require_cloud_opt_in(self._settings, 'chat')

    def unload(self) -> None:
        pass

    def generate_reply(self, request: ConversationRequest) -> ConversationReply:
        require_cloud_opt_in(self._settings, 'chat')
        api_key = os.getenv('CLOUD_CHAT_API_KEY', '').strip()
        if not api_key:
            raise BackendError('CLOUD_CHAT_API_KEY is missing in your local environment.')
        start = perf_counter()
        messages_payload = [{'role': 'system', 'content': request.system_prompt}]
        messages_payload.extend({'role': m.role, 'content': m.content} for m in request.messages)
        payload = json.dumps(
            {
                'model': self.model_id,
                'messages': messages_payload,
                'max_tokens': max(80, request.max_reply_chars // 3),
                'temperature': 0.5,
            }
        ).encode('utf-8')
        req = urlrequest.Request(
            f'{self.base_url}/chat/completions',
            data=payload,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {api_key}',
            },
            method='POST',
        )
        try:
            with urlrequest.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode('utf-8')
        except (TimeoutError, socket.timeout) as exc:
            raise BackendTimeoutError('Hosted chat provider timed out.') from exc
        except urlerror.HTTPError as exc:
            raise BackendError(f'Hosted chat request failed with HTTP {exc.code}.') from exc
        except urlerror.URLError as exc:
            raise BackendError(redact_secrets(f'Hosted chat network error: {exc.reason}')) from exc
        try:
            parsed: dict[str, Any] = json.loads(raw)
            choice = (parsed.get('choices') or [{}])[0]
            content = str(((choice.get('message') or {}).get('content')) or '').strip()
            finish_reason = str(choice.get('finish_reason') or 'stop')
        except Exception as exc:
            raise InvalidOutputError('Hosted chat provider returned malformed output.') from exc
        if not content:
            raise InvalidOutputError('Hosted chat provider returned an empty reply.')
        return ConversationReply(
            reply_text=content,
            spoken_text=content,
            finish_reason=finish_reason,
            provider='hosted_openai_compatible',
            model_id=self.model_id,
            elapsed_seconds=round(perf_counter() - start, 3),
        )


def build_chat_backend(settings: Settings):
    """Factory that builds the configured chat backend while enforcing cloud opt-in."""
    if settings.chat_backend == 'fallback':
        return RuleBasedFallbackChatBackend()
    if settings.chat_backend == 'ollama':
        return OllamaChatBackend(
            model_id=settings.chat_model,
            base_url=settings.chat_base_url,
            timeout_seconds=settings.chat_timeout_seconds,
        )
    if settings.chat_backend == 'transformers':
        return TransformersChatBackend(model_id=settings.chat_model, device=settings.chat_device)
    if settings.chat_backend == 'hosted_openai':
        require_cloud_opt_in(settings, 'chat')
        return HostedOpenAICompatibleChatBackend(settings)
    if settings.chat_backend == 'fake':
        from .fake_chat import FakeChatBackend
        return FakeChatBackend()
    raise ValueError(f'Unsupported chat backend: {settings.chat_backend}')
