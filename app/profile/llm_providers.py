"""Fournisseurs gratuits ou locaux (Ollama, Mistral) et bascule automatique.

LLM_PROVIDER accepte une liste : « ollama,mistral,mock ». Le premier fournisseur est
utilisé tant qu'il répond ; s'il échoue (quota dépassé, service injoignable, réponse
invalide), la requête est rejouée sur le suivant.
"""

from __future__ import annotations

import copy
import json
import logging
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.ingestion.offer_page import OfferDraft
from app.profile.cv_reader import CvFile
from app.profile.llm import (
    CHAT_PROMPT,
    EXTRACTION_PROMPT,
    OFFER_PROMPT,
    LlmError,
    LlmNotConfiguredError,
    LlmQuotaError,
    LlmUnavailableError,
    ProfileLlm,
    ProfileUpdate,
    offer_prompt,
    profile_snapshot,
    to_offer_draft,
)
from app.profile.llm_schema import (
    LlmCv,
    LlmOffer,
    LlmProfileUpdate,
    to_cv_data,
    to_update_fields,
)
from app.profile.schema import CandidateProfile, CvData

logger = logging.getLogger(__name__)


def json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Schéma JSON autonome : références $defs remplacées, objets fermés."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def inline(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(copy.deepcopy(defs[node["$ref"].rsplit("/", 1)[-1]]))
            # Retire les titres ajoutés par Pydantic, pas un champ qui s'appelle « title ».
            node = {
                key: inline(value)
                for key, value in node.items()
                if key != "title" or isinstance(value, dict)
            }
            if node.get("type") == "object":
                node["additionalProperties"] = False
            return node
        if isinstance(node, list):
            return [inline(item) for item in node]
        return node

    return inline(schema)


def _cv_prompt(cv: CvFile) -> str:
    if not cv.text.strip():
        raise LlmError(
            "Ce PDF ne contient pas de texte (CV scanné) : exporte-le en Word ou en PDF texte."
        )
    return f"<cv>\n{cv.text}\n</cv>"


class JsonSchemaProfileLlm:
    """Base commune : un appel « système + utilisateur » renvoyant du JSON conforme."""

    name = "llm"

    def generate(self, system: str, user: str, schema: dict[str, Any]) -> str:
        raise NotImplementedError

    def _call(self, system: str, user: str, output: type[BaseModel]):
        text = self.generate(system, user, json_schema(output))
        try:
            return output.model_validate_json(text)
        except ValidationError as exc:
            raise LlmError(f"{self.name} a renvoyé une réponse invalide.") from exc

    def extract(self, cv: CvFile) -> CvData:
        return to_cv_data(self._call(EXTRACTION_PROMPT, _cv_prompt(cv), LlmCv))

    def interpret(self, profile: CandidateProfile, message: str) -> ProfileUpdate:
        user = (
            f"<profil>\n{json.dumps(profile_snapshot(profile), ensure_ascii=False)}\n</profil>\n"
            f"<message>\n{message}\n</message>"
        )
        update = self._call(CHAT_PROMPT, user, LlmProfileUpdate)
        return ProfileUpdate(**to_update_fields(profile, update))

    def read_offer(self, text: str) -> OfferDraft:
        return to_offer_draft(self._call(OFFER_PROMPT, offer_prompt(text), LlmOffer), text)


class OllamaProfileLlm(JsonSchemaProfileLlm):
    """Modèle installé sur le poste (https://ollama.com) : gratuit, le CV reste en local."""

    name = "ollama"

    def __init__(self, url: str, model: str, timeout: float = 600.0, transport=None) -> None:
        self.url = url.rstrip("/")
        self.model = model
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def generate(self, system: str, user: str, schema: dict[str, Any]) -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": f"{system}\n\nRéponds uniquement en JSON."},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "format": schema,
            # Contexte élargi (défaut : 2 à 4 000 tokens), assez pour un CV, léger en RAM.
            "options": {"temperature": 0, "num_ctx": 8192},
        }
        try:
            response = self._client.post(f"{self.url}/api/chat", json=body)
        except httpx.TransportError as exc:
            raise LlmUnavailableError(
                f"Ollama injoignable à {self.url} : lance l'application Ollama."
            ) from exc
        if response.status_code == 404:
            raise LlmUnavailableError(
                f"Modèle Ollama « {self.model} » absent : lance `ollama pull {self.model}`."
            )
        if response.status_code >= 400:
            raise LlmError(f"Ollama a renvoyé une erreur ({response.status_code}).")
        data = response.json()
        if data.get("error"):
            raise LlmError(f"Ollama : {data['error']}")
        return (data.get("message") or {}).get("content") or ""


class MistralProfileLlm(JsonSchemaProfileLlm):
    """API Mistral (La Plateforme). Elle nécessite des crédits : sans eux, erreur 402."""

    name = "mistral"
    URL = "https://api.mistral.ai/v1/chat/completions"

    def __init__(self, api_key: str, model: str, timeout: float = 120.0, transport=None) -> None:
        if not api_key:
            raise LlmNotConfiguredError("MISTRAL_API_KEY manquante dans .env.")
        self.model = model
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        )

    def generate(self, system: str, user: str, schema: dict[str, Any]) -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "profil", "schema": schema, "strict": True},
            },
            "temperature": 0,
        }
        try:
            response = self._client.post(self.URL, json=body)
        except httpx.TransportError as exc:
            raise LlmUnavailableError("Impossible de joindre l'API Mistral.") from exc
        if response.status_code in (402, 429):
            raise LlmQuotaError(
                "Quota Mistral dépassé ou crédits épuisés." if response.status_code == 429
                else "L'API Mistral demande des crédits (offre gratuite sans accès API)."
            )  # fmt: skip
        if response.status_code in (401, 403):
            raise LlmNotConfiguredError("Clé Mistral refusée : vérifie MISTRAL_API_KEY.")
        if response.status_code >= 400:
            raise LlmError(f"L'API Mistral a renvoyé une erreur ({response.status_code}).")
        choice = response.json()["choices"][0]
        if choice.get("finish_reason") in ("length", "model_length"):
            raise LlmError("Réponse Mistral tronquée.")
        return choice["message"]["content"] or ""


class FallbackProfileLlm:
    """Essaie chaque fournisseur dans l'ordre ; passe au suivant en cas d'échec."""

    def __init__(self, providers: list[tuple[str, ProfileLlm]]) -> None:
        self.providers = providers
        self.used: str | None = None  # fournisseur qui a répondu en dernier

    def _run(self, action: str, *args: Any):
        errors: list[LlmError] = []
        for name, provider in self.providers:
            try:
                result = getattr(provider, action)(*args)
            except LlmError as exc:
                logger.warning("LLM %s en échec pour %s : %s", name, action, exc)
                errors.append(exc)
                continue
            self.used = name
            return result
        if len(errors) == 1:
            raise errors[0]
        names = [name for name, _ in self.providers]
        details = " | ".join(f"{n} : {e}" for n, e in zip(names, errors, strict=True))
        error_type = (
            LlmNotConfiguredError
            if all(isinstance(e, LlmNotConfiguredError) for e in errors)
            else LlmError
        )
        raise error_type(f"Aucun LLM n'a pu répondre. {details}")

    def extract(self, cv: CvFile) -> CvData:
        return self._run("extract", cv)

    def interpret(self, profile: CandidateProfile, message: str) -> ProfileUpdate:
        return self._run("interpret", profile, message)

    def read_offer(self, text: str) -> OfferDraft:
        return self._run("read_offer", text)
