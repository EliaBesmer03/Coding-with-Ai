"""Local provider interface for translating text between two languages.

The external translation adapter realizes this interface so that
TranslationService never depends on the external provider directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


# @trace -> class:TranslationProvider, UC-7, REQ-6, REQ-8, CON-1
class TranslationProvider(ABC):
    """Local seam for a translation provider.

    Implementations must return the translated text, or ``None`` when the
    translation cannot be obtained (error or timeout).
    """

    # @trace -> class:TranslationProvider, UC-7, REQ-6, REQ-8, CON-1
    @abstractmethod
    def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
    ) -> str | None:
        """Translate ``text`` from ``source_language`` into ``target_language``."""
        raise NotImplementedError(
            "TranslationProvider.translate must be implemented by a concrete provider"
        )
