# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reversible, signed-profile-only provider selection. No provider keys on disk."""
from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile
import tomllib

from . import desktop_profile as profile
from .desktop_responses import WINDOW_ENV, WINDOW_HEADER, catalogue
from .workflow_companion import _Channel, _private_directory, _private_file, verify_executable

_PROVIDER = "wbp_direct"
_SAVED = "# WBP saved native choice | "
_CHOICE = re.compile(r'''(?m)^[ \t]*(?:"(model|model_reasoning_effort)"|'(model|model_reasoning_effort)'|(model|model_reasoning_effort))[ \t]*=[^\n]*''')
_ACTIVE_MODEL = re.compile(r'(?m)^model = "([a-zA-Z0-9._/+:-]+)"$')


class DirectOverlay(profile.Overlay):
    """Keep the caller's exact model/effort lines, including any comments."""

    def __init__(self, base, workspace, bridge):
        super().__init__(base, workspace, None)
        self.entries = bridge.turns.entries
        self.default = next(iter(self.entries))
        self.url = "http://" + bridge.host + "/v1"
        self.catalog = json.dumps(catalogue(self.entries), ensure_ascii=False).encode()
        self._tmp = tempfile.TemporaryDirectory(dir=base.root / "runtime", prefix="wbp-direct-")
        self.scratch = Path(self._tmp.name)
        self.file = self.scratch / "models.json"
        self.saved = ()
        self.header += (
            f'model = {json.dumps(self.default)}\nmodel_provider = "{_PROVIDER}"\n'
            f'model_catalog_json = {json.dumps(str(self.file), ensure_ascii=False)}\n'
            'default_permissions = "wbp-project"\n'
        )
        self.tail = (
            f'\n[model_providers.{_PROVIDER}]\nname = "Wild Boar Proxy"\n'
            f'base_url = {json.dumps(self.url)}\nwire_api = "responses"\n'
            'requires_openai_auth = false\nsupports_websockets = false\n'
            f'env_http_headers = {{ "{WINDOW_HEADER}" = "{WINDOW_ENV}" }}\n'
            'request_max_retries = 0\nstream_max_retries = 0\nstream_idle_timeout_ms = 150000\n'
            '[permissions.wbp-project.filesystem]\n":minimal" = "read"\n'
            f'{json.dumps(str(base.root.parent), ensure_ascii=False)} = "deny"\n'
            '[permissions.wbp-project.filesystem.":workspace_roots"]\n"." = "read"\n'
            '"**/.codex/**" = "deny"\n[permissions.wbp-project.network]\nenabled = false\n'
            f'[shell_environment_policy]\nexclude = ["{WINDOW_ENV}"]\n'
        )

    def compose(self, text):
        if _SAVED in text:
            profile.refuse()
        choices = tomllib.loads(text)
        self.saved = tuple(match.group() for match in _CHOICE.finditer(text))
        if len(self.saved) != len(choices.keys() & {"model", "model_reasoning_effort"}):
            profile.refuse()
        return super().compose(_CHOICE.sub(lambda m: _SAVED + m.group(), text))

    def plain(self, text):
        # The picker may change the model, but must stay in the launch catalog.
        active = _ACTIVE_MODEL.findall(text)
        if len(active) != 1 or active[0] not in self.entries:
            profile.refuse()
        canonical = _ACTIVE_MODEL.sub(lambda _: f'model = {json.dumps(self.default)}', text)
        body = super().plain(canonical)
        saved = tuple(line[len(_SAVED):] for line in body.split("\n") if line.startswith(_SAVED))
        if saved != self.saved or body.count(_SAVED) != len(saved):
            profile.refuse()
        return body.replace(_SAVED, "")

    def verify(self):
        if (self.scratch.resolve(strict=True) != self.scratch or not _private_directory(self.scratch)
                or _private_file(self.file, 16384) != self.catalog):
            profile.refuse()
        self.base._verify_profile()

    def install(self):
        with self.file.open("xb") as out:
            self.file.chmod(0o600)
            out.write(self.catalog)
        self.verify()
        super().install()

    def check_route(self, workspace):
        """Only after the independent signed, pinned account and workspace checks.

        For a provider that does not use OpenAI authentication, account/read
        must expose no ChatGPT account. A foreign or ambiguous answer is fatal.
        No turns or GUI during this check. The sandbox cannot contact loopback.
        """
        self.verify()
        verify_executable()
        rpc = _Channel(self.base.root / "codex-home", self.scratch, desktop_check=True)
        try:
            rpc.request("initialize", clientInfo={"name": "wbp", "version": profile.WORKFLOW_DESKTOP_RELEASE_VERSION})
            rpc.send({"method": "initialized", "params": {}})
            account = rpc.request("account/read", refreshToken=False)
            if (account.get("requiresOpenaiAuth") is not False or account.get("account") is not None
                    or account.get("userId") or (account.get("workspaceRouting") or {}).get("chatgptAccountId")):
                profile.refuse()
            config = rpc.request("config/read", includeLayers=False)["config"]
            if (config.get("forced_login_method") != "chatgpt" or config.get("forced_chatgpt_workspace_id") != workspace
                    or config.get("cli_auth_credentials_store") != "file"):
                profile.refuse()
            self.confirm(rpc, config)
        finally:
            rpc.close()

    def confirm(self, rpc, config):
        self.verify()
        row = config["model_providers"][_PROVIDER]
        if (config["model_provider"] != _PROVIDER or config["model"] != self.default
                or config.get("model_catalog_json") != str(self.file)
                or row.get("requires_openai_auth") is not False or row.get("supports_websockets") is not False
                or row.get("base_url") != self.url or row.get("wire_api") != "responses"
                or row.get("request_max_retries") != 0 or row.get("stream_max_retries") != 0
                or row.get("env_http_headers") != {WINDOW_HEADER: WINDOW_ENV}
                or any(row.get(k) for k in ("auth", "env_key", "experimental_bearer_token", "http_headers",
                                           "query_params", "gateway_oauth", "model_catalog_url"))):
            profile.refuse()
        data = rpc.request("model/list", limit=20, includeHidden=False)
        if data.get("nextCursor") or {m["model"] for m in data["data"]} != set(self.entries):
            profile.refuse()

    def restore(self):
        super().restore()
        self._tmp.cleanup()
