"""Adaptador opcional a la API de Anthropic. Solo se usa si hay ANTHROPIC_API_KEY."""

import os

import httpx

DEFAULT_MODEL = "claude-haiku-5-5"


class ClaudeModelo:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: httpx.Client | None = None,
        max_tokens: int = 1200,
    ) -> None:
        clave = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not clave:
            raise ValueError("Falta ANTHROPIC_API_KEY")
        self.api_key: str = clave
        self.model = model or os.environ.get("AEOS_MODEL", DEFAULT_MODEL)
        self.max_tokens = max_tokens
        self._client = client or httpx.Client(timeout=60)

    def completar(self, instrucciones: str, contenido: str) -> str:
        respuesta = self._client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": self.model,
                "max_tokens": self.max_tokens,
                "system": instrucciones,
                "messages": [{"role": "user", "content": contenido}],
            },
        )
        respuesta.raise_for_status()
        datos = respuesta.json()
        return "".join(
            bloque.get("text", "")
            for bloque in datos.get("content", [])
            if bloque.get("type") == "text"
        )
