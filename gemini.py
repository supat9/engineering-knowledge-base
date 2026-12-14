"""Gemini Developer API requests and text embeddings."""

import json
import math
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
EMBEDDING_MODEL = "gemini-embedding-2"
EMBEDDING_DIMENSIONS = 768
EMBEDDING_BATCH_SIZE = 100


def model_request(model, method, payload):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Set GEMINI_API_KEY to use the Gemini API. See the project README.")
    request = Request(
        f"{MODELS_URL}/{quote(model, safe='')}:{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    request.add_unredirected_header("x-goog-api-key", api_key)
    try:
        with urlopen(request, timeout=120) as response:
            return json.load(response)
    except HTTPError as exc:
        hint = {
            400: "Check the API key and model configuration.",
            401: "Check GEMINI_API_KEY.",
            403: "Check that the API key's project can access this model.",
            404: "Check that the model is available for this API key.",
            429: "Check the API project's quota and rate limits.",
        }.get(exc.code, "Try again when the API is available.")
        raise RuntimeError(f"Gemini {method} returned HTTP {exc.code}. {hint}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("Couldn't reach Gemini. Check your internet connection.") from exc


def embed_texts(texts):
    vectors = []
    for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch = texts[start:start + EMBEDDING_BATCH_SIZE]
        requests = [
            {
                "model": f"models/{EMBEDDING_MODEL}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": EMBEDDING_DIMENSIONS,
            }
            for text in batch
        ]
        try:
            reply = model_request(EMBEDDING_MODEL, "batchEmbedContents", {"requests": requests})
            if len(reply["embeddings"]) != len(batch):
                raise ValueError
            for embedding in reply["embeddings"]:
                values = embedding["values"]
                if len(values) != EMBEDDING_DIMENSIONS:
                    raise ValueError
                norm = math.hypot(*values)
                if norm == 0 or not math.isfinite(norm):
                    raise ValueError
                vectors.append([value / norm for value in values])
        except (ValueError, LookupError, TypeError) as exc:
            raise RuntimeError("Gemini returned an invalid embedding.") from exc
    return vectors
