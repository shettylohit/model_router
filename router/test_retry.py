import asyncio
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, "/tmp")

from fastapi import HTTPException
from app import main


def success_response():
    return {
        "choices": [{
            "message": {"content": "Successful answer"},
            "finish_reason": "stop",
        }],
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 20,
            "total_tokens": 30,
        },
    }


def truncated_response():
    return {
        "choices": [{
            "message": {"content": "Partial answer"},
            "finish_reason": "length",
        }],
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 512,
            "total_tokens": 522,
        },
    }


class RetryTests(unittest.TestCase):

    def run_request(self, outcomes, candidates=None, extra_payload=None,
                    reservations=None, finalize_error=None):

        candidates = candidates or ["model-a", "model-b"]
        extra_payload = extra_payload or {}
        reservations = reservations or [
            {"reservation_id": f"reservation-{i}"}
            for i in range(1, 10)
        ]

        calls = []
        finalized = []
        recorded = []
        reserved = []
        released = []

        async def fake_call_model(client, model, payload):
            calls.append({
                "model": model,
                "budget": payload.get("max_completion_tokens")
                          or payload.get("max_tokens"),
            })
            outcome = outcomes.pop(0)

            if outcome == "truncated":
                raise main.ModelTruncatedError(truncated_response())

            if outcome == "error":
                raise RuntimeError("Simulated provider error")

            return success_response()

        def fake_reserve(request_id, model, tokens, reserve_percent):
            reserved.append((model, tokens))
            result = reservations.pop(0)
            return result

        def fake_finalize(*args, **kwargs):
            finalized.append({
                "reservation_id": args[0],
                "status": kwargs.get("status", "success"),
            })
            if finalize_error:
                raise RuntimeError("Simulated accounting failure")
            return {"status": "ok"}

        def fake_record(*args, **kwargs):
            recorded.append(args)

        def fake_release(reservation_id):
            released.append(reservation_id)
            return True

        classification = {
            "task": "simple",
            "intent": "simple_question",
            "domain": "general",
            "complexity": "low",
            "reasoning": "basic",
            "context_size": "small",
            "classifier": "test",
        }

        patches = [
            patch.object(main, "verify_auth"),
            patch.object(main, "LITELLM_KEY", "test-key"),
            patch.object(main, "classify_request",
                         return_value=classification),
            patch.object(main, "get_route", return_value={
                "primary": candidates[0],
                "fallback": candidates[1:],
            }),
            patch.object(main, "call_model", side_effect=fake_call_model),
            patch.object(main, "reserve_quota", side_effect=fake_reserve),
            patch.object(main, "finalize_reservation",
                         side_effect=fake_finalize),
            patch.object(main, "record_attempt", side_effect=fake_record),
            patch.object(main, "release_reservation",
                         side_effect=fake_release),
            patch.object(main, "MAX_SAME_MODEL_RETRIES", 1),
            patch.object(main, "RETRY_TOKEN_MULTIPLIER", 2),
            patch.object(main, "MAX_RETRY_COMPLETION_TOKENS", 8192),
        ]

        for p in patches:
            p.start()

        async def execute():
            payload = {
                "model": "auto",
                "messages": [{"role": "user", "content": "Test request"}],
                **extra_payload,
            }
            return await main.chat_completions(
                payload,
                authorization="Bearer test",
            )

        try:
            try:
                response = asyncio.run(execute())
                return response, calls, finalized, recorded, reserved, released
            except HTTPException as error:
                return error, calls, finalized, recorded, reserved, released
        finally:
            for p in reversed(patches):
                p.stop()

    def test_truncation_then_same_model_success(self):
        result = self.run_request(["truncated", "success"])
        response, calls, finalized, recorded, reserved, released = result

        self.assertEqual([c["model"] for c in calls],
                         ["model-a", "model-a"])
        self.assertEqual([c["budget"] for c in calls], [512, 1024])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Router-Attempt-Count"], "2")
        self.assertEqual(response.headers["X-Router-Same-Model-Retries"], "1")
        self.assertEqual([f["status"] for f in finalized],
                         ["truncated", "success"])
        self.assertEqual(len(reserved), 2)

    def test_two_truncations_then_fallback(self):
        result = self.run_request(
            ["truncated", "truncated", "success"]
        )
        response, calls, finalized, recorded, reserved, released = result

        self.assertEqual([c["model"] for c in calls],
                         ["model-a", "model-a", "model-b"])
        self.assertEqual([c["budget"] for c in calls],
                         [512, 1024, 512])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Router-Attempt-Count"], "3")
        self.assertEqual([f["status"] for f in finalized],
                         ["truncated", "truncated", "success"])

    def test_explicit_token_limit_disables_same_model_retry(self):
        result = self.run_request(
            ["truncated", "success"],
            extra_payload={"max_tokens": 100},
        )
        response, calls, finalized, recorded, reserved, released = result

        self.assertEqual([c["model"] for c in calls],
                         ["model-a", "model-b"])
        self.assertEqual([c["budget"] for c in calls], [100, 100])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Router-Same-Model-Retries"], "0")

    def test_retry_quota_unavailable_moves_to_fallback(self):
        result = self.run_request(
            ["truncated", "success"],
            reservations=[
                {"reservation_id": "reservation-1"},
                None,
                {"reservation_id": "reservation-3"},
            ],
        )
        response, calls, finalized, recorded, reserved, released = result

        self.assertEqual([c["model"] for c in calls],
                         ["model-a", "model-b"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Router-Attempt-Count"], "3")

    def test_truncated_accounting_failure_stops_all_calls(self):
        result = self.run_request(
            ["truncated", "success"],
            finalize_error=True,
        )
        response, calls, finalized, recorded, reserved, released = result

        self.assertIsInstance(response, HTTPException)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(reserved), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
