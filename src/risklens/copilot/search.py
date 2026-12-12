"""Policy search on Azure AI Search: keyword and vector together."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from azure.search.documents.models import VectorizedQuery
from openai import AzureOpenAI

INDEX = "policies"
POLICIES = Path(__file__).resolve().parents[3] / "docs" / "policies"


def openai_client() -> AzureOpenAI:
    token = get_bearer_token_provider(
        DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default"
    )
    return AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        azure_ad_token_provider=token,
        api_version="2024-10-21",
        max_retries=6,
        timeout=httpx.Timeout(60.0, connect=20.0),
    )


def embed(client: AzureOpenAI, texts: list[str]) -> list[list[float]]:
    return [d.embedding for d in client.embeddings.create(model="embed", input=texts).data]


def build_index(client: AzureOpenAI) -> int:
    endpoint, credential = os.environ["AZURE_SEARCH_ENDPOINT"], DefaultAzureCredential()
    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SearchableField(name="title"),
        SearchableField(name="content"),
        SearchField(
            name="vector",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=1536,
            vector_search_profile_name="default",
        ),
    ]
    vectors = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name="hnsw")],
        profiles=[VectorSearchProfile(name="default", algorithm_configuration_name="hnsw")],
    )
    SearchIndexClient(endpoint, credential).create_or_update_index(
        SearchIndex(name=INDEX, fields=fields, vector_search=vectors)
    )
    docs = []
    for path in sorted(POLICIES.glob("*.md")):
        text = path.read_text()
        docs.append({"id": path.stem, "title": text.splitlines()[0].lstrip("# "), "content": text})
    for doc, vector in zip(docs, embed(client, [d["content"] for d in docs]), strict=True):
        doc["vector"] = vector
    SearchClient(endpoint, INDEX, credential).upload_documents(docs)
    return len(docs)


def search_policy(client: AzureOpenAI, question: str, top: int = 3) -> list[dict]:
    search = SearchClient(os.environ["AZURE_SEARCH_ENDPOINT"], INDEX, DefaultAzureCredential())
    vector = VectorizedQuery(
        vector=embed(client, [question])[0], k_nearest_neighbors=top, fields="vector"
    )
    hits = search.search(
        search_text=question, vector_queries=[vector], top=top, select=["id", "title", "content"]
    )
    return [{"id": h["id"], "title": h["title"], "content": h["content"]} for h in hits]
