"""A key is tried before it is kept, and a refusal says what to do about it."""

import asyncio

import pytest

from src.core.agent.types import AssistantMessage
from src.core.config import BrainConfig
from src.modules.llm import keycheck
from src.modules.llm.base import ProviderError


@pytest.mark.parametrize("pasted", [
    "sk-or-v1-abc", "  sk-or-v1-abc\n", '"sk-or-v1-abc"', "“sk-or-v1-abc”", "Bearer sk-or-v1-abc",
    "OPENROUTER_API_KEY=sk-or-v1-abc", 'export OPENROUTER_API_KEY="sk-or-v1-abc"',
    "sk-or-\nv1-abc", "sk-or-v1-abc\u200b", "sk-or-v1-abc,",
])
def test_what_was_copied_along_with_the_key_is_taken_off(pasted):
    assert keycheck.clean(pasted) == "sk-or-v1-abc"


@pytest.mark.parametrize("key,provider", [
    ("sk-or-v1-abc", "openrouter"), ("sk-ant-api03-x", "claude"), ("sk-proj-x", "openai"),
    ("gsk_x", "groq"), ("AIzaSy", "google"), ("AQ.Ab8", "google"), ("hello", None),
])
def test_a_key_says_whose_it_is(key, provider):
    assert keycheck.provider_of(key) == provider


@pytest.mark.parametrize("provider,said,outcome", [
    ("openrouter", 'm: HTTP 401: {"error":{"message":"User not found."}}', keycheck.WRONG_KEY),
    ("google", 'm: HTTP 400: [{"error":{"message":"API key not valid. Please pass a valid API key."}}]',
     keycheck.WRONG_KEY),
    ("openrouter", 'm: HTTP 402: {"error":{"message":"Insufficient credits"}}', keycheck.NO_CREDIT),
    ("claude", 'm: HTTP 400: {"error":{"message":"Your credit balance is too low"}}', keycheck.NO_CREDIT),
    ("openai", 'm: HTTP 429: {"error":{"message":"You exceeded your current quota"}}', keycheck.NO_CREDIT),
    # the free tier says the same words about the last minute
    ("google", 'm: HTTP 429: {"error":{"message":"You exceeded your current quota"}}', keycheck.BUSY),
    ("groq", "m: HTTP 503: down", keycheck.BUSY),
    ("groq", 'm: HTTP 404: {"error":{"message":"no such model"}}', keycheck.NO_MODEL),
    ("local", 'm: HTTP 400: {"error":{"message":"gemma does not support tools"}}', keycheck.NO_MODEL),
    ("openai", 'm: HTTP 400: {"error":{"message":"bad field"}}', keycheck.REFUSED),
])
def test_a_refusal_becomes_something_to_do(provider, said, outcome):
    verdict = keycheck.explain(ProviderError(said), provider, "m")
    assert verdict.outcome == outcome and verdict.message
    assert "HTTP" not in verdict.message


def test_a_network_that_is_down_is_not_a_wrong_key():
    assert keycheck.explain(OSError("no route"), "openrouter", "m").outcome == keycheck.UNREACHABLE
    assert "Ollama" in keycheck.explain(OSError("refused"), "local", "m").message


class Client:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    async def complete(self, messages, tools=None, response_format=None):
        self.asked.append(tools)
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def test_the_key_is_tried_on_the_model_with_a_tool_and_the_config_keeps_its_own(monkeypatch):
    seen, client = {}, Client(AssistantMessage(content="hi"))

    def build(provider, model, config):
        seen.update(provider=provider, model=model, key=config.openrouter_key)
        return client

    monkeypatch.setattr(keycheck, "build_client", build)
    config = BrainConfig()
    config.openrouter_key = "old"
    verdict = asyncio.run(keycheck.check(config, "openrouter", "new"))
    assert verdict.ok and seen["key"] == "new" and config.openrouter_key == "old"
    assert seen["model"] and client.asked[0]


@pytest.mark.parametrize("key,outcome", [("", keycheck.EMPTY), ("la mia chiave è", keycheck.WRONG_KEY)])
def test_what_cannot_be_a_key_costs_no_call(monkeypatch, key, outcome):
    monkeypatch.setattr(keycheck, "build_client", lambda *_: pytest.fail("called the provider"))
    assert asyncio.run(keycheck.check(BrainConfig(), "openrouter", key)).outcome == outcome
