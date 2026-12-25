"""A critic's thread on a Codex version, without a model (a check of tools/codex_compat.py and of
tests/test_critic_signed_in.py): one turn of a thread with the critic's own parameters (hosts/codex_critic.thread) under a
ChatGPT sign-in, both the sign-in and its backend being stand-ins.

The sign-in matters: with one, Codex (seen in 0.177.3) reads the thread's settings again before each request to the
model, from its config alone, and what it refuses there ends the turn. With no sign-in it does not look, so a thread that
is sound for the fake API of the other checks may still answer nothing on a hub."""
import base64
import json
import os
import subprocess
import sys

from tools import codex_compat

ACCOUNT = "compat-account"


class Backend(codex_compat.FakeApi):
    """ChatGPT's backend: the workspaces of the account. Apart from the fake API: Codex sends its requests to a workspace's
    own address, an https one, only when the model's address is this backend's."""

    def __init__(self):
        super().__init__()
        self.server.RequestHandlerClass.do_GET = lambda handler: self.get(handler)
        self.url, self.asked = self.url.removesuffix("/v1") + "/backend-api", 0

    def get(self, handler):
        entry = {"id": ACCOUNT, "workspace_backend_origin": "https://chatgpt.com", "account_routing_override": "NO_CONSTRAINT"}
        there = handler.path.split("?")[0].endswith("/accounts/check")
        self.asked += there
        handler._send(200, json.dumps({"accounts": [entry]} if there else {}).encode())


def _part(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()


def sign_in(home):
    """A made-up ChatGPT sign-in in this Codex folder: no key in it is anyone's."""
    from datetime import datetime, timezone
    auth = {"chatgpt_plan_type": "pro", "chatgpt_account_id": ACCOUNT}
    token = ".".join((_part({"alg": "none", "typ": "JWT"}), _part({"https://api.openai.com/auth": auth}), "x"))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, "auth.json"), "w", encoding="utf-8") as f:
        json.dump({"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": now,
                   "tokens": {"id_token": token, "access_token": "compat", "refresh_token": "compat",
                              "account_id": ACCOUNT}}, f)


def flags(model, backend):
    """codex's own flags: both addresses it calls are the stand-ins'. By the name and the path Codex takes the provider for
    its own: only then it looks at the workspace of the sign-in."""
    provider = f'{{name="OpenAI",base_url="{model}/backend-api/codex",wire_api="responses",requires_openai_auth=true}}'
    return ["-c", 'cli_auth_credentials_store="file"', "-c", f'chatgpt_base_url="{backend}"',
            "-c", 'model_provider="compat"', "-c", f"model_providers.compat={provider}",
            "-c", "features.enable_request_compression=false"]   # the fake API reads the body as it is


def problems(binary, run, timeout=60):
    """[] — a critic's first turn and a turn after its process came up again both answer."""
    from hosts import codex_critic
    if os.name == "nt":
        return []   # a critic does not start on Codex there
    state, work = os.path.join(run, "state"), os.path.join(run, "work")
    home = os.path.join(run, "codex-home")
    for folder in (state, work):
        os.makedirs(folder)
    sign_in(home)
    api, backend, env, apps = codex_compat.FakeApi(), Backend(), codex_compat.isolated_env(run), []
    params = codex_critic.thread({"cwd": work, "model": "fake-model"}, [], state, [binary])

    def turn(method, **more):
        app = codex_compat._App(binary, home, env, flags(api.url, backend.url), work, timeout)
        apps.append(app)
        got = app.call(method, {**params, **more})
        if "error" in got:
            raise RuntimeError(f"{method}: {got['error'].get('message')}")
        under = (got["result"].get("activePermissionProfile") or {}).get("id")
        if under != codex_critic.PROFILE:
            raise RuntimeError(f"{method}: the thread stands under {under!r}, not under the critic's profile")
        app.turn(got["result"]["thread"]["id"], method)
        app.close()
        return got["result"]["thread"]["id"]
    try:
        turn("thread/resume", threadId=turn("thread/start"))
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        return [f"critic: with a ChatGPT sign-in its turn gave no answer — {e}"]
    finally:
        for app in apps:
            app.close()
        api.stop()
        backend.stop()
    return [] if len(api.bodies) == 2 else [f"critic: {len(api.bodies)} requests to the model, not 2"]


if __name__ == "__main__":
    sys.exit("a part of tools/codex_compat.py")
