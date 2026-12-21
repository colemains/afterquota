"""Optional SDK integrations for non-streaming text conversations."""
import os

from providers import Review, check_response

KEYS = {"openai": "OPENAI_API_KEY", "claude": "ANTHROPIC_API_KEY",
        "gemini": "GEMINI_API_KEY"}


def client_for(provider):
    key = os.environ[KEYS[provider]]
    if provider == "openai":
        from openai import OpenAI
        return OpenAI(api_key=key, max_retries=0, timeout=90)
    if provider == "claude":
        from anthropic import Anthropic
        return Anthropic(api_key=key, max_retries=0, timeout=90)
    from google import genai
    return genai.Client(api_key=key, http_options={
        "timeout": 90000, "retry_options": {"attempts": 1}})


def validate(messages):
    if not isinstance(messages, list) or not len(messages) % 2:
        raise ValueError("Expected alternating turns ending with a user message")
    for i, item in enumerate(messages):
        if (not isinstance(item, dict) or set(item) != {"role", "content"}
                or item["role"] != ("assistant" if i % 2 else "user")
                or not isinstance(item["content"], str) or not item["content"].strip()):
            raise ValueError("Use alternating user and assistant text turns")


def complete(client, provider, model, messages):
    """Return only final text. Never replay a partial or ambiguous response."""
    validate(messages)
    try:
        if provider == "openai":
            result = client.chat.completions.create(model=model, messages=messages)
            choice = result.choices[0]
            text = choice.message.content if choice.finish_reason == "stop" else None
        elif provider == "claude":
            result = client.messages.create(model=model, messages=messages, max_tokens=4096)
            text = "".join(b.text for b in result.content if b.type == "text") \
                if result.stop_reason == "end_turn" else None
        elif provider == "gemini":
            contents = [{"role": "model" if m["role"] == "assistant" else "user",
                         "parts": [{"text": m["content"]}]} for m in messages]
            result = client.models.generate_content(model=model, contents=contents)
            text = result.text if result.candidates and (
                result.candidates[0].finish_reason == "STOP") else None
        else:
            raise ValueError("Unsupported provider")
    except Exception as error:
        response = getattr(error, "response", None)
        if response is not None and getattr(response, "status_code", None) == 429:
            check_response(provider, 429, response.headers, response.json())
        raise
    if not text or not text.strip():
        raise Review("Incomplete response")
    return text


def chat_step(key, saved):
    provider = saved["provider"]
    with client_for(provider) as client:
        return complete(client, provider, saved["model"], saved["messages"])
