"""A stand-in OpenAI-compatible model provider for the e2e stack.

The api and worker reach it as OPENAI_BASE_URL (e2e/compose.yml), the
setting the OpenAI client reads itself, so no request from the stack goes to
a real provider or costs anything. It answers the chat and responses calls
with an empty JSON object, which a caller's parse refuses as it would any
answer it cannot use, refuses every other call with an OpenAI-shaped 404,
and counts what it was asked at GET /calls for the smoke to report.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CALLS: Counter[str] = Counter()


def _chat() -> dict:
    return {
        "id": "chatcmpl-e2e",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": "e2e",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "{}"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _response() -> dict:
    return {
        "id": "resp_e2e",
        "object": "response",
        "created_at": int(time.time()),
        "status": "completed",
        "model": "e2e",
        "output": [
            {
                "id": "msg_e2e",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": "{}", "annotations": []}],
            }
        ],
        "usage": {
            "input_tokens": 1,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 1,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 2,
        },
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/calls":
            self._send(200, dict(CALLS))
            return
        CALLS[f"GET {self.path}"] += 1
        if self.path == "/v1/models":
            self._send(200, {"object": "list", "data": [{"id": "e2e", "object": "model"}]})
        else:
            self._refuse()

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        CALLS[f"POST {self.path}"] += 1
        if self.path == "/v1/chat/completions":
            self._send(200, _chat())
        elif self.path == "/v1/responses":
            self._send(200, _response())
        else:
            self._refuse()

    def _refuse(self) -> None:
        error = {"message": f"the e2e model has no {self.path}", "type": "invalid_request_error"}
        self._send(404, {"error": error})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()  # noqa: S104
