"""Chat and embedding models: Microsoft Foundry in Azure, or a local OpenAI-compatible server for the chat part."""
from functools import lru_cache

from . import config

HAS_CHAT = bool(config.FOUNDRY_ENDPOINT or config.LLM_BASE_URL)
HAS_EMBEDDINGS = bool(config.FOUNDRY_ENDPOINT)


@lru_cache
def _token_provider():
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    return get_bearer_token_provider(DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default")


def token():
    return _token_provider()()


def project_token():
    """Token for the agents in AI Foundry. They use another address than the models."""
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential().get_token("https://ai.azure.com/.default").token


@lru_cache
def _client():
    from openai import OpenAI
    if config.FOUNDRY_ENDPOINT:
        return OpenAI(base_url=f"{config.FOUNDRY_ENDPOINT}/openai/v1/", api_key=_token_provider())
    return OpenAI(base_url=config.LLM_BASE_URL, api_key="local")


def embed(texts):
    return [item.embedding for item in _client().embeddings.create(model=config.EMBEDDING_MODEL, input=texts).data]


def chat(system, user):
    """Returns the answer and the used input and output tokens."""
    answer = _client().chat.completions.create(
        model=config.CHAT_MODEL, max_completion_tokens=2000,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    return answer.choices[0].message.content or "", answer.usage.prompt_tokens, answer.usage.completion_tokens
