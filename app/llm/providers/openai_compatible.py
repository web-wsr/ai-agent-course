import json
from collections.abc import AsyncGenerator

import httpx

from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider
from app.llm.errors import (
    LLMProviderConfigError,
    LLMProviderError,
    LLMProviderResponseParseError,
    LLMProviderTimeoutError,
)
from app.llm.http_client import create_llm_http_client
from app.llm.schemas import (
    LLMMessage,
    LLMProviderName,
    LLMRequest,
    LLMResponse,
    LLMRole,
    LLMStreamChunk,
    LLMToolCall,
    LLMUsage,
)

logger = get_logger(__name__)


class OpenAICompatibleProvider(BaseLLMProvider):
    provider_name: LLMProviderName

    def __init__(
        self,
        api_key: str,
        base_url: str,
        defalt_model: str,
        timeout_seconds: float = 60,
    ):
        if not api_key:
            raise LLMProviderConfigError(
                message="LLM API Key 未配置",
                provider=self.provider_name.value,
            )

        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.default_model = defalt_model
        self.timeout_seconds = timeout_seconds

    async def chat(self, request: LLMRequest) -> LLMResponse:
        payload = self._build_payload(request=request, stream=False)
        url = f"{self.base_url}/chat/completions"

        logger.info(
            f"llm_chat_start provider={self.provider_name.value}"
            f"model={payload['model']} message_count={len(request.messages)}"
        )

        try:
            async with create_llm_http_client(self.timeout_seconds) as client:
                response = await client.post(
                    url,
                    headers=self._headers(),
                    json=payload,
                )

                response.raise_for_status()

        except httpx.TimeoutException as exc:
            logger.exception(f"llm_chat_timeout provider={self.provider_name.value}")

            raise LLMProviderTimeoutError(
                message="大模型调用超时",
                provider=self.provider_name.value,
            ) from exc

        except httpx.HTTPStatusError as exc:
            logger.exception(
                f"llm_chat_requesr_error provider={self.provider_name.value}"
                f"status_code={exc.response.status_code}"
            )

            raise LLMProviderError(
                message="大模型 HTTP 调用失败",
                provider=self.provider_name.value,
                status_code=exc.response.status_code,
                raw_error=exc.response.text,
            ) from exc

        except httpx.RequestError as exc:
            logger.exception(
                f"llm_chat_requesr_error provider={self.provider_name.value}"
            )

            raise LLMProviderError(
                message="大模型网络请求失败",
                provider=self.provider_name.value,
                raw_error=repr(exc),
            ) from exc

        data = response.json()

        try:
            llm_response = self._parse_chat_response(data)
        except Exception as exc:
            logger.exception(
                f"llm_chat_parse_error provider={self.provider_name.value}"
            )
            raise LLMProviderResponseParseError(
                message="大模型响应解析失败",
                provider=self.provider_name.value,
                raw_error=json.dumps(data, ensure_ascii=False),
            ) from exc

        logger.info(
            f"llm_chat_success provider={self.provider_name.value} "
            f"model={llm_response.model} total_tokens={llm_response.usage.total_tokens}"
        )

        return llm_response

    async def stream_chat(
        self, request: LLMRequest
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        payload = self._build_payload(request=request, stream=True)
        url = f"{self.base_url}/chat/completions"

        logger.info(
            f"llm_stream_start provider={self.provider_name.value} "
            f"model={payload['model']} message_count={len(request.messages)}"
        )

        try:
            async with (
                create_llm_http_client(self.timeout_seconds) as client,
                client.stream(
                    "POST",
                    url,
                    json=payload,
                    headers=self._headers(),
                ) as response,
            ):
                response.raise_for_status()

                async for line in response.aiter_lines():
                    if not line:
                        continue

                    if not line.startswith("data:"):
                        continue

                    data = line.removeprefix("data:").strip()

                    if data == "[DONE]":
                        break

                    chunk_data = json.loads(data)
                    chunk = self._parse_stream_chunk(chunk_data)

                    yield chunk
        except httpx.TimeoutException as exc:
            logger.exception(f"llm_stream_timeout provider={self.provider_name.value}")
            raise LLMProviderTimeoutError(
                message="大模型流式调用超时",
                provider=self.provider_name.value,
            ) from exc

        except httpx.HTTPStatusError as exc:
            logger.exception(
                f"llm_stream_http_error provider={self.provider_name.value} "
                f"status_code={exc.response.status_code}"
            )
            raise LLMProviderError(
                message="大模型流式 HTTP 调用失败",
                provider=self.provider_name.value,
                status_code=exc.response.status_code,
                raw_error=exc.response.text,
            ) from exc

        except httpx.RequestError as exc:
            logger.exception(
                f"llm_stream_request_error provider={self.provider_name.value}"
            )
            raise LLMProviderError(
                message="大模型流式网络请求失败",
                provider=self.provider_name.value,
                raw_error=repr(exc),
            ) from exc

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _build_payload(
        self,
        request: LLMRequest,
        stream: bool,
    ) -> dict:
        payload = {
            "model": request.model or self.default_model,
            "messages": [self._build_message(message) for message in request.messages],
            "temperature": request.temperature,
            "stream": stream,
        }

        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens

        if request.response_format is not None:
            payload["response_format"] = request.response_format

        if request.tools:
            payload["tools"] = request.tools

        if request.tool_choice is not None:
            payload["tool_choice"] = request.tool_choice

        return payload

    def _build_message(self, message: LLMMessage) -> dict:
        payload: dict = {"role": message.role.value, "content": message.content}

        if message.tool_calls:
            payload["tool_calls"] = [
                {
                    "id": tool_call.id,
                    "type": "function",
                    "function": {
                        "name": tool_call.name,
                        # 优先回传模型原始参数字符串，缺失时用解析后的参数兜底，
                        # 避免构造场景下把参数丢成 "{}"
                        "arguments": tool_call.raw_arguments
                        or json.dumps(
                            tool_call.arguments,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    },
                }
                for tool_call in message.tool_calls
            ]

        if message.tool_call_id is not None:
            payload["tool_call_id"] = message.tool_call_id

        return payload

    def _parse_chat_response(self, data: dict) -> LLMResponse:
        choice = data["choices"][0]
        message = choice["message"]

        usage_data = data.get("usage") or {}

        usage = LLMUsage(
            prompt_tokens=usage_data.get("prompt_tokens", 0),
            completion_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0),
        )

        tool_calls = self._parse_tool_calls(message)

        return LLMResponse(
            provider=self.provider_name,
            model=data.get("model", self.default_model),
            content=message.get("content") or "",
            usage=usage,
            tool_calls=tool_calls,
            finish_reason=choice.get("finish_reason"),
            raw_response=data,
        )

    def _parse_stream_chunk(self, data: dict) -> LLMStreamChunk:
        choice = data["choices"][0]
        delta = choice.get("delta") or {}
        usage_data = data.get("usage")

        usage = None

        if usage_data:
            usage = LLMUsage(
                prompt_tokens=usage_data.get("prompt_tokens", 0),
                completion_tokens=usage_data.get("completion_tokens", 0),
                total_tokens=usage_data.get("total_tokens", 0),
            )

        return LLMStreamChunk(
            provider=self.provider_name,
            model=data.get("model", self.default_model),
            content=delta.get("content") or "",
            finish_reason=choice.get("finish_reason"),
            usage=usage,
            raw_chunk=data,
        )

    def _parse_tool_calls(self, message: dict) -> list[LLMToolCall]:
        raw_tool_calls = message.get("tool_calls") or []
        parsed_tool_calls: list[LLMToolCall] = []

        for item in raw_tool_calls:
            function = item.get("function") or {}
            raw_arguments = function.get("arguments") or "{}"

            try:
                arguments = json.loads(raw_arguments)
            except json.JSONDecodeError:
                arguments = {}

            parsed_tool_calls.append(
                LLMToolCall(
                    id=item.get("id", ""),
                    name=function.get("name", ""),
                    arguments=arguments,
                    raw_arguments=raw_arguments,
                )
            )

        return parsed_tool_calls
