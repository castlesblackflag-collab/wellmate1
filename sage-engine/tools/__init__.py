"""Tools Sage can choose to use: search, literature, providers, memory, Age Well and more.

Each tool is a small class with a typed input model. See tools/base.py and tools/README.md.
"""

from engine.embeddings import Embedder
from engine.settings import Settings
from memory.store import MemoryStore
from tools.base import ToolRegistry


def build_registry(
    settings: Settings,
    *,
    memory: MemoryStore | None = None,
    supabase=None,
    embedder: Embedder | None = None,
) -> ToolRegistry:
    """Every tool Sage can use, in one place. A tool whose dependency or setting is missing is
    left out, so Sage is never offered a tool that can't work."""
    from tools.knowledge import KnowledgeSearch
    from tools.literature import LiteratureSearch
    from tools.memory_tools import Forget, Remember
    from tools.providers import FindProvider

    registry = ToolRegistry()
    key = settings.ncbi_api_key.get_secret_value() if settings.ncbi_api_key else None
    registry.register(LiteratureSearch(api_key=key))
    if memory is not None:
        registry.register(Remember(memory))
        registry.register(Forget(memory))
    if supabase is not None and embedder is not None:
        registry.register(KnowledgeSearch(supabase, embedder))
    if settings.provider_finder_url:
        registry.register(FindProvider(settings.provider_finder_url))
    return registry
