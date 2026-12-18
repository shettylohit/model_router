import json
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, "/tmp")
from app import main


class FakeClient:
    async def aclose(self):
        pass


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
                completion_budget=128, client_specified_budget=False,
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
