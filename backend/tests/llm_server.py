"""A small OpenAI-compatible endpoint for tests: POST /chat/completions answers `reply` (a dict is sent as JSON text);
every call's body is recorded, and `answer` makes every call fail with that status, like 500."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class LlmServer:
    def __init__(self, reply=None):
        self.calls: list[dict] = []
        self.reply = reply
        self.answer: int | None = None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                server.calls.append(body)
                if server.answer:
                    self.send_response(server.answer)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                reply = server.reply(body) if callable(server.reply) else server.reply
                text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
                data = json.dumps({"choices": [{"message": {"role": "assistant", "content": text}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()


def use(monkeypatch, server: LlmServer):
    """Point the app's LLM settings at this server."""
    from app.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "llm_base_url", server.url)
    monkeypatch.setattr(s, "llm_model", "fake-vision")
    monkeypatch.setattr(s, "llm_api_key", "test-key")
