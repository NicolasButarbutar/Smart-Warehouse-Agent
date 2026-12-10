"""Pembungkus klien LLM Gemini 2.5 Flash dan FakeLLM berskrip untuk pengujian."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Union

from dotenv import load_dotenv
from google import genai
from google.genai import types

DEFAULT_MODEL = "gemini-2.5-flash"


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


class LLMClient(Protocol):
    """Protokol klien LLM yang dipakai oleh agent_core."""

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
    ) -> LLMResponse: ...


class GeminiClient:
    """Klien Gemini 2.5 Flash dengan automatic function calling dimatikan."""

    def __init__(self, api_key: Optional[str] = None, model: str = DEFAULT_MODEL) -> None:
        load_dotenv()
        key = api_key or os.getenv("GEMINI_API_KEY")
        if not key:
            raise ValueError(
                "GEMINI_API_KEY tidak ditemukan di environment atau berkas .env."
            )
        self.model = model
        self._client = genai.Client(api_key=key)

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
    ) -> LLMResponse:
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tools or None,
            temperature=temperature,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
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
        text = None
        if not calls:
            text = response.text
        else:
            # Ambil teks thought/narasi jika model menyertakan teks bersama function_call
            parts_text = [
                p.text
                for p in (raw_content.parts if raw_content and raw_content.parts else [])
                if getattr(p, "text", None)
            ]
            text = "\n".join(parts_text) if parts_text else None
        return LLMResponse(text=text, tool_calls=calls, raw_content=raw_content)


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
    ) -> LLMResponse:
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
