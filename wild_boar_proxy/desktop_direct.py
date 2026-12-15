# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reversible, signed-profile-only provider selection. No provider keys on disk."""
from __future__ import annotations

from copy import copy
from dataclasses import dataclass
import json
from pathlib import Path
import re
import tempfile
import tomllib

from . import desktop_profile as profile
from .desktop_responses import WINDOW_ENV, WINDOW_HEADER, catalogue, picker_entries
from .workflow_companion import _Channel, _private_directory, _private_file, verify_executable

_PROVIDER = "wbp_direct"
_SAVED = "# WBP saved native choice | "
_NATIVE_CHOICES = ("model", "model_reasoning_effort", "service_tier")
_CHOICE = re.compile(r'''(?m)^[ \t]*(?P<quote>["']?)(?P<key>''' + "|".join(_NATIVE_CHOICES)
                     + r''')(?P=quote)[ \t]*=[^\n]*''')
_ACTIVE_MODEL = re.compile(r'(?m)^model = "([a-zA-Z0-9._/+:-]+)"$')


class _DirectLayout(profile.Overlay):
    """Describe the exact blocks without starting a server or creating files."""

    def __init__(self, base, workspace, entries, url, file):
        super().__init__(base, workspace, None)
        self.entries, self.url, self.file = entries, url, file
        self.default = next(iter(entries))
        self.catalog = json.dumps(catalogue(entries), ensure_ascii=False).encode()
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
        matches = list(_CHOICE.finditer(text))
        keys = choices.keys() & set(_NATIVE_CHOICES)
        if len(matches) != len(keys) or {match["key"] for match in matches} != keys:
            profile.refuse()
        self.saved = tuple(match.group() for match in matches)
        return super().compose(_CHOICE.sub(lambda m: _SAVED + m.group(), text))

    def plain(self, text):
        # The picker may change the model, but must stay in the launch catalog.
        active = _ACTIVE_MODEL.findall(text)
        if len(active) != 1 or active[0] not in self.entries:
            profile.refuse()
        canonical = _ACTIVE_MODEL.sub(lambda _: f'model = {json.dumps(self.default)}', text)
        body = super().plain(canonical)
        if "service_tier" in tomllib.loads(body):
            profile.refuse()
        saved = tuple(line[len(_SAVED):] for line in body.split("\n") if line.startswith(_SAVED))
        if saved != self.saved or body.count(_SAVED) != len(saved):
            profile.refuse()
        return body.replace(_SAVED, "")

class DirectOverlay(_DirectLayout):
    """Keep exact native model, effort and service-tier lines with comments."""

    def __init__(self, base, workspace, bridge):
        self._tmp = tempfile.TemporaryDirectory(dir=base.root / "runtime", prefix="wbp-direct-")
        self.scratch = Path(self._tmp.name)
        super().__init__(base, workspace, bridge.turns.entries, "http://" + bridge.host + "/v1",
                         self.scratch / "models.json")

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
        rpc = _Channel(self.base.root / "codex-home", self.scratch, desktop_check=True,
                       **({"personal": True} if getattr(self.base, "personal", None) else {}))
        try:
            if getattr(self.base, "personal", None):
                rpc.plan = self.base.plan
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
                or config.get("service_tier") is not None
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


@dataclass(frozen=True, repr=False)
class InterruptedDirect:
    """One exact, inactive, WBP-owned API overlay. Never serialized or logged."""

    before: bytes
    after: bytes
    proof: profile.Inspection

    @classmethod
    def inspect(cls, base, actors):
        personal = getattr(base, "personal", None)
        if personal is not None:
            from .personal_install import check
            check(base)
        if ((base.enrolled and not personal) or base._desktop_config is not None or not profile.check_window(base.root)
                or base.root.resolve(strict=True) != base.root or not _private_directory(base.root / "codex-home")):
            profile.refuse()
        before = _private_file(base.root / "codex-home/config.toml", 65536)
        text = before.decode()
        config = tomllib.loads(text)
        if config.get("model_provider") != _PROVIDER or _SAVED in text:
            profile.refuse()
        workspace = config["forced_chatgpt_workspace_id"]
        url = config["model_providers"][_PROVIDER]["base_url"]
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9]\d{0,4})/v1", url)
        file = Path(config["model_catalog_json"])
        if (not match or not 1024 <= int(match[1]) <= 65535
                or file.name != "models.json" or file.parent.parent != base.root / "runtime"
                or not re.fullmatch(r"wbp-direct-[a-z0-9_]{8}", file.parent.name)
                or file.resolve(strict=True) != file or not _private_directory(file.parent)):
            profile.refuse()
        api = [a for a in actors if not a["primary"]]
        if not 1 <= len(api) <= 3 or any(a.get("transport") != "api" for a in api):
            profile.refuse()
        entries = picker_entries([{"name": a["alias"], "model": a["model"]} for a in api])
        # Only the copy sees the projected native configuration during inspection.
        probe = copy(base)
        layout = _DirectLayout(probe, workspace, entries, url, file)
        if _private_file(file, 16384) != layout.catalog:
            profile.refuse()
        after = layout.plain(text).encode()
        probe._desktop_config = layout.plain
        proof = profile.inspection(probe)
        # inspection accepts a signed forward update for inspection only. It
        # must still go through reprove() after cleanup, with no GUI launch.
        if (proof.record["version"] != (2 if personal else 3) or "workspace" not in proof.record
                or (proof.changed and proof.number <= proof.record["number"])):
            profile.refuse()
        proof.check_workspace(workspace)
        return cls(before, after, proof)

    def restore(self, base, actors):
        if self != self.inspect(base, actors) or not profile.check_window(base.root):
            profile.refuse()
        path = base.root / "codex-home/config.toml"
        profile._swap(path, self.before, self.after)
        try:
            if profile.inspection(base) != self.proof or not profile.check_window(base.root):
                profile.refuse()
        except Exception:
            # Roll back only our own exact write, never a concurrent vendor edit.
            if profile.check_window(base.root):
                profile._swap(path, self.after, self.before)
            raise
