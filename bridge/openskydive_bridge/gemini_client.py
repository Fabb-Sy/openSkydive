"""openJiuwen's OpenAI client for Gemini's OpenAI-compatible endpoint: each tool call's thought signature goes back.

Gemini 3 and 4 put ``extra_content.google.thought_signature`` on each tool call and refuse, with HTTP 400, a later
request that sends the call without it. openJiuwen's ``ToolCall`` has no field for it, so this client keeps each
call's ``extra_content`` by call id as replies are parsed and puts it back on that call in the next requests.
"""

from collections import OrderedDict
from collections.abc import Iterable, Iterator

from openai.types.chat import ChatCompletion, ChatCompletionChunk, ChatCompletionMessageToolCallUnion
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall
from openjiuwen.core.foundation.llm import (AssistantMessage, AssistantMessageChunk, ModelClientConfig,
                                           ModelRequestConfig, OpenAIModelClient)
from openjiuwen.core.foundation.llm.output_parsers.output_parser import BaseOutputParser

from .model_config import GEMINI_CLIENT

# ponytail: the newest 512 calls' signatures, against one task's 40 model calls at most. An older call goes back
# unsigned, which Google accepts for an earlier turn (2026-12-20). Delete this module once openJiuwen keeps
# extra_content itself (https://github.com/openJiuwen-ai/agent-core/pull/78): the strict xfail in
# tests/test_gemini_signatures.py then passes.
KEPT = 512


class GeminiOpenAIClient(OpenAIModelClient):
    # openJiuwen registers the class under this name when it is defined, so import this module before the model.
    __client_name__ = [GEMINI_CLIENT]

    def __init__(self, model_config: ModelRequestConfig, model_client_config: ModelClientConfig):
        super().__init__(model_config, model_client_config)
        self._signed: OrderedDict[str, dict] = OrderedDict()

    def _keep(self, calls: Iterable[ChatCompletionMessageToolCallUnion | ChoiceDeltaToolCall] | None) -> None:
        for call in calls or ():
            # The OpenAI SDK keeps the fields it has no name for, extra_content among them, in model_extra.
            extra = (call.model_extra or {}).get("extra_content")
            if extra is not None:
                self._signed[call.id] = extra
                self._signed.move_to_end(call.id)
        while len(self._signed) > KEPT:
            self._signed.popitem(last=False)

    async def _parse_response(self, response: ChatCompletion, parser: BaseOutputParser | None) -> AssistantMessage:
        self._keep(response.choices[0].message.tool_calls if response.choices else None)
        return await super()._parse_response(response, parser)

    def _parse_stream_chunk(self, chunk: ChatCompletionChunk) -> AssistantMessageChunk | None:
        for choice in chunk.choices or ():
            self._keep(choice.delta.tool_calls)
        return super()._parse_stream_chunk(chunk)

    def _build_request_params(self, **kwargs) -> dict:
        params = super()._build_request_params(**kwargs)
        for call in _assistant_calls(params["messages"]):
            if call["id"] in self._signed:
                call["extra_content"] = self._signed[call["id"]]
        return params


def _assistant_calls(messages: list[dict]) -> Iterator[dict]:
    for message in messages:
        if message["role"] == "assistant":
            yield from message.get("tool_calls") or ()
