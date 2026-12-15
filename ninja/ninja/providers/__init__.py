from .base import Provider, ProviderError


def get_provider(name: str, model: str) -> Provider:
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider(model)
    if name == "local":
        raise ProviderError("The local provider isn't built yet; set AI_PROVIDER=anthropic.")
    raise ProviderError(f"Unknown AI_PROVIDER {name!r}")


__all__ = ["Provider", "ProviderError", "get_provider"]
