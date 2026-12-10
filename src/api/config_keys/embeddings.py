"""Persisted embedding settings and their admin metadata."""

from __future__ import annotations

from pydantic import PositiveInt

from api.config_types import ConfigKey, by_key
from core.derivations.embeddings import Endpoint

# Read by api.embedding_settings, the embedding sweep
# (tasks.derivations.posting_embeddings) and every reader of
# posting_embeddings, which compares only vectors of this model.
EMBEDDING_ENDPOINT = ConfigKey[Endpoint](
    key="embedding_endpoint",
    label="Embeddings endpoint and model",
    tier="basic",
    section="Embeddings",
    default=Endpoint().model_dump(mode="json"),
    value_type=Endpoint,
    kind="json",
    help="The OpenAI-compatible embeddings endpoint postings are embedded with: "
    '{"url": "http://localhost:11434/v1", "model": "nomic-embed-text"}. llama.cpp\'s '
    "llama-server, Ollama and OpenAI all serve one; a key, when the endpoint wants one, "
    "is the JOBTRACKER_EMBEDDING_API_KEY environment variable. For you and the tech scope "
    "are off until a model is set. Changing the model embeds every posting again, and "
    "nothing is compared across models. document_prefix is put before every text, for a "
    'model trained with one (nomic-embed-text\'s "search_document: "); chunk_chars is the '
    "longest piece of a posting sent at once, within the model's window. With no url, "
    "only workers that name their own llama-servers (JOBTRACKER_EMBEDDING_URLS) embed, "
    "and those servers must serve this model. "
    "Calls are priced as model calls: a model no provider datasheet lists is priced "
    "under model prices.",
)

# At the 5.5 KB a page averaged (2026-11-26), about 11 MB of text a batch
# holds. Visible postings lead every batch, so a posting that has just
# become visible waits at most one batch during a backfill: about 45
# minutes on one machine's two llama-servers (0.75 postings a second),
# half a minute on four rented GPUs (68 a second).
EMBEDDING_BATCH = ConfigKey[int](
    key="embedding_batch",
    label="Postings per embedding batch",
    section="Embeddings",
    default=2000,
    value_type=PositiveInt,
    help="Postings one batch of the embedding sweep takes. A run takes batches until "
    "nothing is left; a smaller batch holds less text and gets a newly visible posting "
    "its vector sooner.",
)

CONFIG_KEYS = by_key(
    EMBEDDING_ENDPOINT,
    EMBEDDING_BATCH,
)
