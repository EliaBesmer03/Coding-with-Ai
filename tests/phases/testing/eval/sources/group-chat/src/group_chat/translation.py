'''Translation boundary and shared reader-language presentation policy.'''
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod

import httpx

from .models import DisplayedMessage, Message

NOT_TRANSLATED_NOTE = 'not translated'
TRANSLATION_TIMEOUT_SECONDS = 3.0


class TranslationError(Exception):
    '''Raised when the external translation API fails or does not answer.'''

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# @trace -> class:TranslationPort, UC-4, UC-5, REQ-5, REQ-6, REQ-7, CON-1
class TranslationPort(ABC):
    '''Local application-owned boundary for the approved external provider.'''

    # @trace -> class:TranslationPort, UC-5, REQ-5, REQ-6, REQ-7, CON-1
    @abstractmethod
    async def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
        timeout_seconds: float,
    ) -> str:
        '''Translate text through the external HTTPS provider.'''
        raise NotImplementedError


# @trace -> class:TranslationPort, UC-5, REQ-5, REQ-6, REQ-7, CON-1
class HttpTranslationApi(TranslationPort):
    '''Translation adapter that calls the external HTTPS API only.'''

    __endpoint: str
    __api_key: str | None

    def __init__(self, endpoint: str, api_key: str | None = None) -> None:
        self.__endpoint = endpoint
        self.__api_key = api_key

    # @trace -> class:TranslationPort, UC-5, REQ-5, REQ-6, REQ-7, CON-1
    async def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
        timeout_seconds: float,
    ) -> str:
        '''Post one translation request over HTTPS with a total request deadline.'''
        headers = {'Accept': 'application/json'}
        if self.__api_key is not None:
            headers['Authorization'] = 'Bearer ' + self.__api_key
        payload = {
            'text': text,
            'source_language': source_language,
            'target_language': target_language,
        }
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                request = client.post(
                    self.__endpoint,
                    json=payload,
                    headers=headers,
                )
                response = await asyncio.wait_for(request, timeout=timeout_seconds)
        except (asyncio.TimeoutError, httpx.HTTPError) as error:
            raise TranslationError(str(error)) from error
        if response.status_code >= 400:
            raise TranslationError(
                'translation API returned status ' + str(response.status_code)
            )
        try:
            data = response.json()
        except ValueError as error:
            raise TranslationError('translation API returned invalid JSON') from error
        translated = data.get('translated_text')
        if not isinstance(translated, str):
            raise TranslationError('translation API returned no translated text')
        return translated


# @trace -> class:TranslationService, UC-4, UC-5, REQ-5, REQ-6, REQ-7, CON-1
class TranslationService:
    '''Applies one translation policy to history and final live presentations.'''

    __api: TranslationPort

    def __init__(self, api: TranslationPort) -> None:
        self.__api = api

    # @trace -> class:TranslationService, UC-3, UC-4, UC-5, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-1
    async def render(self, message: Message, target_language: str) -> DisplayedMessage:
        '''Render one message for a reader, falling back to the original text.'''
        if message.source_language == target_language:
            return DisplayedMessage(
                message=message,
                text=message.text,
                language=message.source_language,
                note=None,
            )
        try:
            translated = await self.__api.translate(
                message.text,
                message.source_language,
                target_language,
                TRANSLATION_TIMEOUT_SECONDS,
            )
        except Exception:
            return DisplayedMessage(
                message=message,
                text=message.text,
                language=message.source_language,
                note=NOT_TRANSLATED_NOTE,
            )
        return DisplayedMessage(
            message=message,
            text=translated,
            language=target_language,
            note=None,
        )
