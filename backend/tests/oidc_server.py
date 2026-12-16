"""A small Authentik for tests: the discovery document, the token call (code, client secret and PKCE verifier checked)
and userinfo, every call recorded with its method, path and form. `authorize()` stands in for the person typing their
password: it reads AutoAnime's authorize address and answers the code Authentik would send back."""
import base64
import hashlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

CLIENT_ID = "autoanime"
CLIENT_SECRET = "s3cr3t-client-secret"

ADMIN = {"sub": "8c1f0d3a9be2", "name": "Kenji Mori", "preferred_username": "anime-admin", "email": "kenji@example.com",
         "groups": ["autoanime-admins"]}
USER = {"sub": "41ab9c6e2f07", "name": "Ling Chen", "preferred_username": "anime-user", "email": "", "groups": ["autoanime-users"]}
GUEST = {"sub": "77d0e5c1a4b9", "name": "Aiko Sato", "preferred_username": "anime-guest", "email": "aiko@example.com",
         "groups": []}


class OidcServer:
    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []  # (method, path, form)
        self.codes: dict[str, dict] = {}  # code → {person, challenge, redirect_uri}
        self.tokens: dict[str, dict] = {}  # access token → person
        self.answer: int | None = None  # the token and userinfo calls answer this status code instead, like 503
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, code: int, body=None):
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                server.calls.append(("GET", self.path, {}))
                if self.path == "/application/o/autoanime/.well-known/openid-configuration":
                    return self._reply(200, {
                        "issuer": server.issuer,
                        "authorization_endpoint": f"{server.url}/application/o/authorize/",
                        "token_endpoint": f"{server.url}/application/o/token/",
                        "userinfo_endpoint": f"{server.url}/application/o/userinfo/",
                        "end_session_endpoint": f"{server.url}/application/o/autoanime/end-session/"})
                if self.path == "/application/o/userinfo/":
                    if server.answer:
                        return self._reply(server.answer, {"error": "server_error"})
                    person = server.tokens.get(self.headers.get("Authorization", "").removeprefix("Bearer "))
                    return self._reply(200, person) if person else self._reply(401, {"error": "invalid_token"})
                return self._reply(404)

            def do_POST(self):
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()).items()}
                server.calls.append(("POST", self.path, form))
                if self.path != "/application/o/token/":
                    return self._reply(404)
                if server.answer:
                    return self._reply(server.answer, {"error": "server_error"})
                grant = server.codes.pop(form.get("code", ""), None)
                verifier = form.get("code_verifier", "")
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
                if (form.get("client_id"), form.get("client_secret")) != (CLIENT_ID, CLIENT_SECRET):
                    return self._reply(401, {"error": "invalid_client"})
                if (not grant or form.get("grant_type") != "authorization_code" or challenge != grant["challenge"]
                        or form.get("redirect_uri") != grant["redirect_uri"]):
                    return self._reply(400, {"error": "invalid_grant"})
                token = secrets.token_urlsafe(24)
                server.tokens[token] = grant["person"]
                return self._reply(200, {"access_token": token, "token_type": "Bearer", "expires_in": 300, "id_token": "x.y.z"})

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    @property
    def issuer(self) -> str:
        return f"{self.url}/application/o/autoanime/"

    def authorize(self, authorize_url: str, person: dict) -> dict:
        """The person signs in at Authentik: the query AutoAnime's callback gets back ({code, state})."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(authorize_url).query).items()}
        assert q["client_id"] == CLIENT_ID and q["response_type"] == "code" and q["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe(16)
        self.codes[code] = {"person": person, "challenge": q["code_challenge"], "redirect_uri": q["redirect_uri"]}
        return {"code": code, "state": q["state"]}

    def close(self):
        self.httpd.shutdown()
