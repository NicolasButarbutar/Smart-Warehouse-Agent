"""Pembungkus klien LLM Gemini 3.5 Flash dan FakeLLM berskrip untuk pengujian."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Union

from dotenv import load_dotenv
from google import genai
from google.genai import types

# gemini-2.5-flash dibalas 404 untuk kunci API baru, sehingga dipakai penerusnya.
DEFAULT_MODEL = "gemini-3.5-flash"

# Gemini kadang menulis panggilan alat sebagai teks biasa (mis. "responsive_call:default_api:...")
# alih-alih function_call; respons seperti itu diulang, bukan dianggap jawaban.
BATAS_ULANG_PANGGILAN_BOCOR = 2
SUHU_ULANG = 0.3
POLA_PANGGILAN_BOCOR = re.compile(r"\b(?:responsive_call|default_api)\b")


class GenerasiDibatalkan(Exception):
    """Dilempar klien LLM saat pemanggil meminta berhenti di tengah pembangkitan."""


@dataclass
class ToolCall:
    """Representasi seragam panggilan fungsi dari LLM."""

    name: str
    args: Dict[str, Any] = field(default_factory=dict)
    id: Optional[str] = None


@dataclass
class LLMResponse:
    """Respons terstruktur dari satu putaran generasi LLM."""

    text: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    raw_content: Optional[types.Content] = None
    thought: Optional[str] = None  # ringkasan penalaran model, bukan bagian jawaban


class LLMClient(Protocol):
    """Protokol klien LLM yang dipakai oleh agent_core.

    Parameter keyword opsional `should_stop` (callable tanpa argumen) dipakai agen untuk
    meminta berhenti; klien yang mendukungnya melempar GenerasiDibatalkan.
    """

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
    ) -> LLMResponse: ...


class GeminiClient:
    """Klien Gemini dengan automatic function calling dimatikan."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None) -> None:
        load_dotenv()
        key = api_key or os.getenv("GEMINI_API_KEY")
        if not key:
            raise ValueError(
                "GEMINI_API_KEY tidak ditemukan di environment atau berkas .env."
            )
        self.model = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self._client = genai.Client(api_key=key)

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
        *,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> LLMResponse:
        for percobaan in range(BATAS_ULANG_PANGGILAN_BOCOR + 1):
            if should_stop is not None and should_stop():
                raise GenerasiDibatalkan()
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=tools or None,
                temperature=temperature if percobaan == 0 else max(temperature, SUHU_ULANG),
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                # Tanpa ini Gemini tidak mengirim ringkasan penalaran untuk transkrip.
                thinking_config=types.ThinkingConfig(include_thoughts=True),
            )
            response = self._client.models.generate_content(
                model=self.model,
                contents=contents,
                config=config,
            )
            raw_content = response.candidates[0].content if response.candidates else None
            calls = [
                ToolCall(
                    name=fc.name,
                    args=dict(fc.args) if fc.args else {},
                    id=getattr(fc, "id", None),
                )
                for fc in (response.function_calls or [])
            ]
            parts = raw_content.parts if raw_content and raw_content.parts else []
            text = "".join(p.text for p in parts if p.text and not p.thought).strip()
            if not (tools and not calls and self._panggilan_bocor(response, text)):
                break
        thought = "\n".join(p.text.strip() for p in parts if p.text and p.thought)
        return LLMResponse(text=text or None, tool_calls=calls, raw_content=raw_content,
                           thought=thought or None)

    @staticmethod
    def _panggilan_bocor(response: Any, text: str) -> bool:
        """True bila model gagal menyusun function_call dan menuliskannya sebagai teks."""
        alasan = response.candidates[0].finish_reason if response.candidates else None
        return "MALFORMED_FUNCTION_CALL" in str(alasan) or bool(POLA_PANGGILAN_BOCOR.search(text))


class FakeLLM:
    """Klien LLM berskrip untuk pengujian unit tanpa jaringan."""

    def __init__(
        self,
        script: Union[
            Sequence[LLMResponse],
            Callable[[List[types.Content], List[types.Tool], str], LLMResponse],
        ],
    ) -> None:
        self._script = script
        self._index = 0
        self.calls: List[Dict[str, Any]] = []

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
        *,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> LLMResponse:
        if should_stop is not None and should_stop():
            raise GenerasiDibatalkan()
        self.calls.append(
            {
                "contents_len": len(contents),
                "tools_count": len(tools),
                "system_instruction": system_instruction,
                "temperature": temperature,
            }
        )
        if callable(self._script):
            resp = self._script(contents, tools, system_instruction)
        else:
            if self._index >= len(self._script):
                raise RuntimeError(
                    f"FakeLLM kehabisan skrip pada panggilan ke-{self._index + 1}."
                )
            resp = self._script[self._index]
            self._index += 1

        if resp.raw_content is None:
            parts: List[types.Part] = []
            if resp.text:
                parts.append(types.Part.from_text(text=resp.text))
            for tc in resp.tool_calls:
                parts.append(types.Part.from_function_call(name=tc.name, args=tc.args))
            resp.raw_content = types.Content(role="model", parts=parts)
        return resp
