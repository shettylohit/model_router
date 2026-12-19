import json
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, "/tmp")
from app import main


class FakeClient:
    def __init__(self):
        self.closed = False

    async def aclose(self):
        self.closed = True


class FakeResponse:
    status_code = 200

    def __init__(self, lines):
        self.lines = lines
        self.closed = False

    async def aiter_lines(self):
        for line in self.lines:
            yield line

    async def aclose(self):
        self.closed = True


class StreamingTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_completes_accounts_and_saves_assistant(self):
        chunks = [
            'data: ' + json.dumps({"choices": [{"delta": {"content": "Hello"}, "finish_reason": None}]}),
            'data: ' + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
            'data: ' + json.dumps({"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}}),
            'data: [DONE]',
        ]
        response = FakeResponse(chunks)
        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }
        with patch.object(main.httpx, "AsyncClient", return_value=FakeClient()), \
             patch.object(main, "reserve_quota", return_value={"reservation_id": "r1"}), \
             patch.object(main, "open_streaming_model", new=AsyncMock(return_value=response)), \
             patch.object(main, "finalize_reservation") as finalize, \
             patch.object(main, "record_attempt") as record, \
             patch.object(main, "save_message") as save:
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="req1", conversation_id="conv1", candidates=["model-a"],
                task="simple", mode="automatic", classification=classification,
                completion_budget=128, client_specified_budget=False,
            )
            body = b""
            async for part in result.body_iterator:
                body += part if isinstance(part, bytes) else part.encode()

        self.assertIn(b"Hello", body)
        self.assertIn(b"[DONE]", body)
        self.assertEqual(finalize.call_args.kwargs["status"], "success")
        self.assertEqual(finalize.call_args.args[4]["total_tokens"], 6)
        save.assert_called_once()
        self.assertEqual(save.call_args.kwargs["content"], "Hello")
        record.assert_called_once()
        self.assertTrue(response.closed)

    async def test_pre_stream_failure_tries_fallback(self):
        chunks = ['data: ' + json.dumps({"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}]}), 'data: [DONE]']
        response = FakeResponse(chunks)
        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }
        with patch.object(main.httpx, "AsyncClient", side_effect=[FakeClient(), FakeClient()]), \
             patch.object(main, "reserve_quota", side_effect=[{"reservation_id": "r1"}, {"reservation_id": "r2"}]), \
             patch.object(main, "open_streaming_model", new=AsyncMock(side_effect=[RuntimeError("connect failed"), response])), \
             patch.object(main, "finalize_reservation") as finalize, \
             patch.object(main, "record_attempt") as record:
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="req2", conversation_id=None, candidates=["model-a", "model-b"],
                task="simple", mode="automatic", classification=classification,
                completion_budget=128, client_specified_budget=False,
            )
            body = b""
            async for part in result.body_iterator:
                body += part if isinstance(part, bytes) else part.encode()

        self.assertIn(b"OK", body)
        self.assertEqual(finalize.call_args_list[0].kwargs["status"], "failed")
        self.assertEqual(finalize.call_args_list[1].kwargs["status"], "success")
        self.assertEqual(record.call_count, 2)


    async def test_truncated_stream_is_not_saved_as_success(self):
        chunks = [
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "Partial answer"},
                    "finish_reason": "length"
                }]
            }),
            'data: [DONE]',
        ]
        response = FakeResponse(chunks)
        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }

        with patch.object(main.httpx, "AsyncClient", return_value=FakeClient()), \
             patch.object(main, "reserve_quota", return_value={"reservation_id": "r3"}), \
             patch.object(main, "open_streaming_model", new=AsyncMock(return_value=response)), \
             patch.object(main, "finalize_reservation") as finalize, \
             patch.object(main, "record_attempt"), \
             patch.object(main, "save_message") as save:
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="req3", conversation_id="conv3", candidates=["model-a"],
                task="simple", mode="automatic", classification=classification,
                completion_budget=128, client_specified_budget=True,
            )
            body = b""
            async for part in result.body_iterator:
                body += part if isinstance(part, bytes) else part.encode()

        self.assertIn(b"stream_truncated", body)
        self.assertIn(b"[DONE]", body)
        self.assertEqual(finalize.call_args.kwargs["status"], "truncated")
        save.assert_not_called()

    async def test_missing_done_marker_is_interrupted(self):
        chunks = [
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "Partial answer"},
                    "finish_reason": "stop"
                }]
            }),
        ]
        response = FakeResponse(chunks)
        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }

        with patch.object(main.httpx, "AsyncClient", return_value=FakeClient()), \
             patch.object(main, "reserve_quota", return_value={"reservation_id": "r4"}), \
             patch.object(main, "open_streaming_model", new=AsyncMock(return_value=response)), \
             patch.object(main, "finalize_reservation") as finalize, \
             patch.object(main, "record_attempt"), \
             patch.object(main, "save_message") as save:
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="req4", conversation_id="conv4", candidates=["model-a"],
                task="simple", mode="automatic", classification=classification,
                completion_budget=128, client_specified_budget=False,
            )
            body = b""
            async for part in result.body_iterator:
                body += part if isinstance(part, bytes) else part.encode()

        self.assertIn(b"stream_interrupted", body)
        self.assertNotIn(b"[DONE]", body)
        self.assertEqual(finalize.call_args.kwargs["status"], "interrupted")
        save.assert_not_called()


    async def test_client_disconnect_finalizes_interrupted(self):
        chunks = [
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "Partial response"},
                    "finish_reason": None
                }]
            }),
        ]

        response = FakeResponse(chunks)
        fake_client = FakeClient()

        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }

        with (
            patch.object(main.httpx, "AsyncClient", return_value=fake_client),
            patch.object(main, "reserve_quota", return_value={"reservation_id": "r5"}),
            patch.object(main, "open_streaming_model", new=AsyncMock(return_value=response)),
            patch.object(main, "finalize_reservation") as finalize,
            patch.object(main, "record_attempt") as record,
            patch.object(main, "save_message") as save,
        ):
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="req5", conversation_id="conv5", candidates=["model-a"],
                task="simple", mode="automatic", classification=classification,
                completion_budget=128, client_specified_budget=False,
            )

            first_chunk = await result.body_iterator.__anext__()
            self.assertIn("Partial response", first_chunk)

            await result.body_iterator.aclose()

        self.assertEqual(finalize.call_count, 1)
        self.assertEqual(finalize.call_args.kwargs["status"], "interrupted")
        save.assert_not_called()
        record.assert_called_once()
        self.assertTrue(response.closed)


    async def test_truncated_stream_retries_same_model_and_saves_only_final_answer(self):
        first = FakeResponse([
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "Incomplete first answer"},
                    "finish_reason": None,
                }]
            }),
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {},
                    "finish_reason": "length",
                }]
            }),
            'data: [DONE]',
        ])

        second = FakeResponse([
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "Complete retry answer"},
                    "finish_reason": None,
                }]
            }),
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {},
                    "finish_reason": "stop",
                }]
            }),
            'data: ' + json.dumps({
                "choices": [],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                },
            }),
            'data: [DONE]',
        ])

        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }

        clients = [FakeClient(), FakeClient()]

        with (
            patch.object(main.httpx, "AsyncClient", side_effect=clients),
            patch.object(
                main, "reserve_quota",
                side_effect=[
                    {"reservation_id": "initial"},
                    {"reservation_id": "retry"},
                ],
            ) as reserve,
            patch.object(
                main, "open_streaming_model",
                new=AsyncMock(side_effect=[first, second]),
            ) as open_model,
            patch.object(main, "finalize_reservation") as finalize,
            patch.object(main, "record_attempt") as record,
            patch.object(main, "save_message") as save,
            patch.object(main, "MAX_SAME_MODEL_RETRIES", 1),
            patch.object(main, "RETRY_TOKEN_MULTIPLIER", 2),
            patch.object(main, "MAX_RETRY_COMPLETION_TOKENS", 8192),
        ):
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="retry-success",
                conversation_id="conv-retry",
                candidates=["model-a"],
                task="simple",
                mode="automatic",
                classification=classification,
                completion_budget=128,
                client_specified_budget=False,
            )

            body = b""
            async for part in result.body_iterator:
                body += part if isinstance(part, bytes) else part.encode()

        self.assertIn(b"stream_reset", body)
        self.assertIn(b"Incomplete first answer", body)
        self.assertIn(b"Complete retry answer", body)
        self.assertNotIn(b"stream_truncated", body)

        self.assertEqual(reserve.call_count, 2)
        self.assertEqual(open_model.call_count, 2)
        self.assertEqual(
            [call.args[1] for call in open_model.call_args_list],
            ["model-a", "model-a"],
        )
        self.assertEqual(
            [call.args[2].get("max_tokens") for call in open_model.call_args_list],
            [128, 256],
        )

        self.assertEqual(
            [call.kwargs["status"] for call in finalize.call_args_list],
            ["truncated", "success"],
        )
        self.assertEqual(record.call_count, 2)
        save.assert_called_once()
        self.assertEqual(
            save.call_args.kwargs["content"],
            "Complete retry answer",
        )
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)

    async def test_retry_exhaustion_does_not_save_partial_answer(self):
        first = FakeResponse([
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "First partial"},
                    "finish_reason": "length",
                }]
            }),
            'data: [DONE]',
        ])

        second = FakeResponse([
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "Second partial"},
                    "finish_reason": "length",
                }]
            }),
            'data: [DONE]',
        ])

        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }

        with (
            patch.object(
                main.httpx, "AsyncClient",
                side_effect=[FakeClient(), FakeClient()],
            ),
            patch.object(
                main, "reserve_quota",
                side_effect=[
                    {"reservation_id": "initial-exhaust"},
                    {"reservation_id": "retry-exhaust"},
                ],
            ),
            patch.object(
                main, "open_streaming_model",
                new=AsyncMock(side_effect=[first, second]),
            ),
            patch.object(main, "finalize_reservation") as finalize,
            patch.object(main, "record_attempt") as record,
            patch.object(main, "save_message") as save,
            patch.object(main, "MAX_SAME_MODEL_RETRIES", 1),
            patch.object(main, "RETRY_TOKEN_MULTIPLIER", 2),
            patch.object(main, "MAX_RETRY_COMPLETION_TOKENS", 8192),
        ):
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="retry-exhausted",
                conversation_id="conv-exhausted",
                candidates=["model-a"],
                task="simple",
                mode="automatic",
                classification=classification,
                completion_budget=128,
                client_specified_budget=False,
            )

            body = b""
            async for part in result.body_iterator:
                body += part if isinstance(part, bytes) else part.encode()

        self.assertIn(b"stream_reset", body)
        self.assertIn(b"stream_truncated", body)
        self.assertIn(b"[DONE]", body)
        self.assertEqual(
            [call.kwargs["status"] for call in finalize.call_args_list],
            ["truncated", "truncated"],
        )
        self.assertEqual(record.call_count, 2)
        save.assert_not_called()
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)

    async def test_retry_quota_failure_returns_truncation_without_second_stream(self):
        first = FakeResponse([
            'data: ' + json.dumps({
                "choices": [{
                    "delta": {"content": "Partial answer"},
                    "finish_reason": "length",
                }]
            }),
            'data: [DONE]',
        ])

        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }

        with (
            patch.object(main.httpx, "AsyncClient", return_value=FakeClient()),
            patch.object(
                main, "reserve_quota",
                side_effect=[
                    {"reservation_id": "initial-quota"},
                    None,
                ],
            ) as reserve,
            patch.object(
                main, "open_streaming_model",
                new=AsyncMock(return_value=first),
            ) as open_model,
            patch.object(main, "finalize_reservation") as finalize,
            patch.object(main, "record_attempt"),
            patch.object(main, "save_message") as save,
            patch.object(main, "MAX_SAME_MODEL_RETRIES", 1),
            patch.object(main, "RETRY_TOKEN_MULTIPLIER", 2),
            patch.object(main, "MAX_RETRY_COMPLETION_TOKENS", 8192),
        ):
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="retry-no-quota",
                conversation_id="conv-no-quota",
                candidates=["model-a"],
                task="simple",
                mode="automatic",
                classification=classification,
                completion_budget=128,
                client_specified_budget=False,
            )

            body = b""
            async for part in result.body_iterator:
                body += part if isinstance(part, bytes) else part.encode()

        self.assertIn(b"stream_truncated", body)
        self.assertIn(b"[DONE]", body)
        self.assertNotIn(b"stream_reset", body)
        self.assertEqual(reserve.call_count, 2)
        open_model.assert_awaited_once()
        finalize.assert_called_once()
        self.assertEqual(finalize.call_args.kwargs["status"], "truncated")
        save.assert_not_called()
        self.assertTrue(first.closed)


    async def test_disconnect_immediately_after_retry_reset_cleans_up_retry(self):
        first = FakeResponse([
            'data: ' + json.dumps({
                "choices": [{"delta": {"content": "Partial first answer"}, "finish_reason": None}]
            }),
            'data: ' + json.dumps({
                "choices": [{"delta": {}, "finish_reason": "length"}]
            }),
            'data: [DONE]',
        ])

        second = FakeResponse([
            'data: ' + json.dumps({
                "choices": [{"delta": {"content": "Retry answer"}, "finish_reason": None}]
            }),
        ])

        classification = {
            "intent": "test", "domain": "general", "complexity": "low",
            "reasoning": "basic", "context_size": "small", "classifier": "test",
        }
        clients = [FakeClient(), FakeClient()]

        with (
            patch.object(main.httpx, "AsyncClient", side_effect=clients),
            patch.object(
                main, "reserve_quota",
                side_effect=[
                    {"reservation_id": "disconnect-initial"},
                    {"reservation_id": "disconnect-retry"},
                ],
            ),
            patch.object(
                main, "open_streaming_model",
                new=AsyncMock(side_effect=[first, second]),
            ),
            patch.object(main, "finalize_reservation") as finalize,
            patch.object(main, "record_attempt") as record,
            patch.object(main, "save_message") as save,
            patch.object(main, "MAX_SAME_MODEL_RETRIES", 1),
            patch.object(main, "RETRY_TOKEN_MULTIPLIER", 2),
            patch.object(main, "MAX_RETRY_COMPLETION_TOKENS", 8192),
        ):
            result = await main.stream_chat_completion(
                payload={"messages": [{"role": "user", "content": "Hi"}]},
                request_id="disconnect-after-reset",
                conversation_id="conv-disconnect",
                candidates=["model-a"],
                task="simple",
                mode="automatic",
                classification=classification,
                completion_budget=128,
                client_specified_budget=False,
            )

            reset_seen = False
            async for part in result.body_iterator:
                data = part.decode() if isinstance(part, bytes) else part
                if "stream_reset" in data:
                    reset_seen = True
                    break

            self.assertTrue(reset_seen, "Retry reset event was not emitted")
            await result.body_iterator.aclose()

        self.assertEqual(
            [call.kwargs["status"] for call in finalize.call_args_list],
            ["truncated", "interrupted"],
        )
        self.assertEqual(record.call_count, 2)
        save.assert_not_called()
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)
        self.assertTrue(clients[0].closed)
        self.assertTrue(clients[1].closed)



if __name__ == "__main__":
    unittest.main(verbosity=2)
