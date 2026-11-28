"""Authorize a YouTube web client through a private Codespaces port."""

import os
import time
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIRequestHandler, make_server

PORT = 8765


def redirect_uri():
    name = os.environ["CODESPACE_NAME"]
    domain = os.environ["GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"]
    return f"https://{name}-{PORT}.{domain}/oauth2/callback"


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        # Authorization codes arrive in the query string.
        pass


def authorize(config, scopes):
    from google_auth_oauthlib.flow import Flow

    redirect = redirect_uri()
    if redirect not in config.get("web", {}).get("redirect_uris", []):
        raise ValueError(
            f"Register {redirect} on a Google Web application OAuth client and supply its updated JSON."
        )
    flow = Flow.from_client_config(
        config, scopes=scopes, redirect_uri=redirect, autogenerate_code_verifier=True
    )
    url, state = flow.authorization_url(access_type="offline", prompt="consent")
    result = {}

    def callback(environ, start_response):
        params = parse_qs(environ.get("QUERY_STRING", ""))
        matches = params.get("state") == [state]
        if environ["PATH_INFO"] != "/oauth2/callback" or not matches:
            status, message = "404 Not Found", b"Waiting for Google authorization."
        elif params.get("error") or len(params.get("code", [])) != 1:
            result["denied"] = True
            status, message = (
                "400 Bad Request",
                b"Authorization was not completed. Return to your Codespace.",
            )
        else:
            result["code"] = params["code"][0]
            status, message = (
                "200 OK",
                b"Return to your Codespace to see the result. You can close this tab.",
            )
        start_response(
            status,
            [
                ("Content-Type", "text/plain"),
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
            ],
        )
        return [message]

    with make_server("127.0.0.1", PORT, callback, handler_class=QuietHandler) as server:
        server.timeout = 1
        print(
            f"Forward port {PORT} privately in the Codespaces Ports tab, then open this Google link:\n{url}",
            flush=True,
        )
        deadline = time.monotonic() + 300
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if "code" not in result:
        raise ValueError(
            "Authorization was cancelled or timed out. Run youtube-login to try again."
        )
    flow.fetch_token(code=result["code"], timeout=30)
    return flow.credentials
