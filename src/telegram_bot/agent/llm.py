"""The one place that knows which AI provider is used.

Change providers here; the rest of the bot only sees a chat model with tools.
"""

from ..config import Config


def get_chat_model(config: Config, tools: list):
    """Return a chat model with `tools` bound, or None when no AI is configured.

    Groq is the primary model. If NVIDIA is also configured, it is used when
    the Groq call fails (rate limit, outage).
    """
    models = []
    if config.groq_api_key and config.groq_model:
        from langchain_groq import ChatGroq

        models.append(
            ChatGroq(
                model=config.groq_model,
                api_key=config.groq_api_key,
                temperature=0.2,
                max_retries=1,
            )
        )
    if config.nvidia_api_key and config.nvidia_model:
        from langchain_nvidia_ai_endpoints import ChatNVIDIA

        models.append(
            ChatNVIDIA(model=config.nvidia_model, api_key=config.nvidia_api_key, temperature=0.2)
        )
    if not models:
        return None

    bound = [model.bind_tools(tools) for model in models]
    return bound[0].with_fallbacks(bound[1:]) if len(bound) > 1 else bound[0]
