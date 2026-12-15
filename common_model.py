"""
Model selection shared by both parts.

Environment variables:
  MODEL      pydantic-ai model string. Examples:
               openai:gpt-4o-mini                (needs OPENAI_API_KEY)
               anthropic:claude-haiku-4-5        (needs ANTHROPIC_API_KEY)
               google-gla:gemini-2.5-flash       (needs GEMINI_API_KEY - free tier!)
  BASE_URL   optional - any OpenAI-compatible endpoint
             (OpenRouter, Groq, Together, local Ollama / LM Studio / vLLM).
             Then MODEL is just the model name, API_KEY is its key.
             e.g. BASE_URL=http://localhost:11434/v1 MODEL=qwen2.5:14b API_KEY=ollama
             e.g. BASE_URL=https://api.groq.com/openai/v1 MODEL=llama-3.3-70b-versatile
"""
import os


def get_model():
    model = os.getenv("MODEL", "openai:gpt-4o-mini")
    base_url = os.getenv("BASE_URL")
    if base_url:
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        name = model.split(":", 1)[1] if model.startswith("openai:") else model
        return OpenAIChatModel(
            name,
            provider=OpenAIProvider(base_url=base_url, api_key=os.getenv("API_KEY", "none")),
        )
    return model
