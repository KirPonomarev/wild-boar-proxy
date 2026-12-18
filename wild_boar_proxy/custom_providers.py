# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Desktop-owned API/CLI slots. Endpoints, credentials and identities stay server-side."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
from threading import Event, local
from time import monotonic
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

from . import actor_registry as registry
from .api_transport_adapter import ApiTransportAdapter
from .custom_agent_bindings import (
    _has_forbidden_text_codepoint, _has_mixed_confusable_alias_scripts,
    _normalize_visible_text, default_agent_bindings,
)
from .custom_local import check_text, directory, read_record, write_record
from .deepseek_route_profile import build_deepseek_route_definition
from .desktop_metrics import DesktopMetrics, NativeObservation
from .desktop_connections import Connections, address_for
from .external_models import credentials, routes
from .external_models.contracts import ROUTE_SCHEMA_VERSION
from .external_models.http_client import request_json
from .external_models.paths import ExternalModelsPaths
from .external_models.validate import _provider_headers
from .kimi_glm_provider_slices import build_glm_route_definition, build_kimi_route_definition
from .qwen_provider_slice import build_qwen_route_definition
from .workflow_companion import MAX_EXTERNAL_ACTORS, CompanionError, _blocked


@dataclass(frozen=True)
class Provider:
    label: str
    builder: Callable
    models: tuple[str, ...]
    regions: dict[str, str]
    listing: str = "/models"
    supports_thinking: bool = True


def _compatible(key: str, label: str, base: str, example: str) -> Provider:
    """Fixed OpenAI-compatible endpoints, each with a separate broker reference."""
    def build(*, route_id: str = f"wbp-{key}-primary", upstream_model: str = example, enabled: bool = False):
        return {
            "schema_version": ROUTE_SCHEMA_VERSION,
            "route_id": route_id, "display_name": label, "provider": key,
            "base_url": base, "endpoint_path": "/chat/completions",
            "upstream_model": upstream_model, "compatibility": "openai_chat_completions",
            "auth": {"type": "bearer", "secret_ref": ("WBP_BOUND_SERVICE" if key == "compatible"
                                                       else credentials.native_credential_ref(key))},
            "cost_class": "paid_direct", "lane_role": f"{key}_api_lane",
            "fallback_eligible": False, "enabled": enabled,
            "transform_profile": "openai_chat_passthrough",
            "response_profile": "openai_chat_choices_message", "check_max_tokens": 4096,
        }

    return Provider(label, build, (example,), {"Global": base}, supports_thinking=False)


PROVIDERS = {
    "deepseek": Provider("DeepSeek", build_deepseek_route_definition,
                         ("deepseek-flash", "deepseek-v4-pro"), {"Global": "https://api.deepseek.com"}),
    "kimi": Provider("Kimi", build_kimi_route_definition, ("kimi-k3", "kimi-k2.7-code-highspeed", "kimi-k2.6"),
                     {"Global": "https://api.moonshot.ai/v1", "China": "https://api.moonshot.cn/v1"}),
    "glm": Provider("GLM", build_glm_route_definition, ("glm-4.6", "glm-4.7", "glm-5"),
                    {"Global": "https://api.z.ai/api/paas/v4"}),
    "qwen": Provider("Qwen", build_qwen_route_definition, ("qwen-plus", "qwen-max", "qwen3-max"),
                     {"Singapore": "https://dashscope-intl.aliyuncs.com", "Beijing": "https://dashscope.aliyuncs.com"},
                     "/api/v1/models"),
    "openrouter": _compatible("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "deepseek/deepseek-chat"),
    "mistral": _compatible("mistral", "Mistral", "https://api.mistral.ai/v1", "mistral-small-latest"),
    "groq": _compatible("groq", "Groq", "https://api.groq.com/openai/v1", "openai/gpt-oss-20b"),
    "cerebras": _compatible("cerebras", "Cerebras", "https://api.cerebras.ai/v1", "gpt-oss-120b"),
    "gemini": _compatible("gemini", "Gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
                          "gemini-2.5-flash"),
    "vercel": _compatible("vercel", "Vercel AI Gateway", "https://ai-gateway.vercel.sh/v1", "moonshotai/kimi-k2.6"),
}
CLI = ("kimi", "qwen")
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:+-]{0,143}")
_SLOT = {"provider", "alias", "transport", "region", "workspace", "model", "thinking"}
_FACADE_TOOLS = {"kimi": "kimi-cli", "qwen": "qwen-cli"}
_RESERVED = {"дип": "deepseek", "дипсик": "deepseek", "кими": "kimi", "квен": "qwen", "dip": "deepseek"}
_SHORTHAND = {"deep": "deepseek", "дипа": "deepseek", "дипу": "deepseek",
              "дипсика": "deepseek", "дипсику": "deepseek", "глм": "glm",
              "квена": "qwen", "квену": "qwen"}
_GATEWAY_FAMILIES = {"moonshotai/kimi-": "kimi", "google/gemini-": "gemini",
                     "qwen/qwen": "qwen", "z-ai/glm-": "glm", "zai/glm-": "glm"}


def gateway_family(provider: str, model: str) -> str:
    """Allow only explicitly chosen family spellings. Never select a route by model name."""
    if provider in ("vercel", "openrouter"):
        for prefix, owner in _GATEWAY_FAMILIES.items():
            if model.startswith(prefix) and len(model) > len(prefix) and "/" not in model[len(prefix):]:
                return owner
    return ""


def _base(provider: str, region: str, workspace: str) -> str:
    if (not all(isinstance(value, str) for value in (provider, region, workspace))
            or provider not in PROVIDERS or region not in PROVIDERS[provider].regions):
        raise ValueError("Invalid provider or region")
    if workspace:
        if provider != "qwen" or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,58}", workspace):
            raise CompanionError("WBP_CUSTOM_WORKSPACE", "Проверьте идентификатор рабочего пространства Qwen.")
        # A workspace becomes part of a public DNS name. Reject accidental
        # pastes before displaying, persisting or resolving that destination.
        check_text(workspace, 59)
        suffix = "ap-southeast-1" if region == "Singapore" else "cn-beijing"
        return f"https://{workspace}.{suffix}.maas.aliyuncs.com"
    return PROVIDERS[provider].regions[region]


def catalogue_domains(provider: str) -> dict:
    """Only public destination names for display. Routing stays in _base."""
    regions = PROVIDERS[provider].regions
    fields = {"domains": {region: urlsplit(_base(provider, region, "")).hostname for region in regions}}
    if provider == "qwen":
        fields["workspaceDomains"] = {
            region: urlsplit(_base(provider, region, "workspace")).hostname.removeprefix("workspace.")
            for region in regions
        }
    return fields


def _valid_model(model: Any) -> bool:
    return isinstance(model, str) and bool(_MODEL_ID.fullmatch(model)) and ".." not in model and "://" not in model


def _gateway_id(model: Any) -> bool:
    return (_valid_model(model) and model.count("/") == 1
            and all(part[0:1].isalnum() for part in model.split("/")))


def _chat_model(provider: str, row: dict) -> bool:
    """An ID alone is a suggestion. Never offer an explicitly incompatible model."""
    if provider == "groq":
        return row.get("active", True) is True
    if provider == "mistral":
        capabilities = row.get("capabilities", {})
        return (not row.get("archived") and isinstance(capabilities, dict)
                and capabilities.get("completion_chat", True) is True)
    if provider == "vercel":
        if row.get("type") != "language" or not _gateway_id(row.get("id")):
            return False
        info, fields = row.get("modalities", {}), ("input", "output")
    elif provider == "openrouter":
        info, fields = row.get("architecture", {}), ("input_modalities", "output_modalities")
    elif provider == "qwen":
        if "capabilities" in row:
            capabilities = row["capabilities"]
            if not isinstance(capabilities, list) or "TG" not in capabilities:
                return False
        info, fields = row.get("inference_metadata", {}), ("request_modality", "response_modality")
    else:
        return True
    if not isinstance(info, dict):
        return False
    for field in fields:
        if field in info:
            values = info[field]
            if not isinstance(values, list) or not any(isinstance(v, str) and v.casefold() == "text" for v in values):
                return False
    return True


def _catalogue_hint(status: int, *, authenticated: bool) -> str:
    if status in {401, 403} and authenticated:
        return "Проверьте API-ключ, права и регион."
    if status in {402, 429} and authenticated:
        return "Проверьте баланс и лимит запросов в кабинете сервиса."
    if status == 408 or status >= 500:
        return "Проверьте сеть и состояние сервиса."
    return "Проверьте адрес сервиса или введите ID модели вручную."


def _catalogue_page(url: str, headers: dict, deadline: float, limit: int, *, public_only=False) -> dict:
    try:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        response = request_json(url=url, method="GET", headers=headers, **({"public_only":True} if public_only else {}),
                                timeout_seconds=remaining, max_body_bytes=limit)
        if monotonic() >= deadline:
            raise TimeoutError
    except Exception:
        raise CompanionError("WBP_CUSTOM_NETWORK", "Каталог недоступен. Проверьте сеть и регион.") from None
    status = response.status_code
    if type(status) is not int or not 100 <= status <= 599:
        raise CompanionError("WBP_CUSTOM_CATALOG", "Некорректный ответ каталога провайдера.")
    if status != 200:
        hint = _catalogue_hint(status, authenticated="Authorization" in headers)
        raise CompanionError("WBP_CUSTOM_CATALOG", f"Каталог недоступен (HTTP {status}). {hint}")
    data = response.payload
    if not isinstance(data, dict) or data.get("success", True) is not True or data.get("error"):
        raise CompanionError("WBP_CUSTOM_CATALOG", "Каталог не распознан. Введите ID модели вручную.")
    return data


def _incomplete_page() -> CompanionError:
    return CompanionError("WBP_CUSTOM_CATALOG", "Список Qwen неполный. Обновите каталог или введите ID вручную.")


def _catalogue_rows(provider: str, endpoint: str, headers: dict) -> Iterator[dict]:
    # Only advance by validated page numbers on the same endpoint. One time
    # budget for the entire lookup. Never follow a server-supplied link.
    deadline = monotonic() + 18
    size, total, max_pages = 100, None, 20
    for page in range(1, max_pages + 1):
        suffix = f"?capabilities=TG&page_no={page}&page_size={size}" if provider == "qwen" else ""
        payload = _catalogue_page(endpoint + suffix, headers, deadline, 1_000_000 if suffix else 8_000_000,
                                  public_only=provider == "compatible")
        data = payload.get("output") if provider == "qwen" else None
        data = data or payload.get("data") or payload.get("output") or payload.get("models")
        rows = (data.get("models") or data.get("model_list", [])) if isinstance(data, dict) else data
        paging = provider == "qwen" and isinstance(data, dict) and any(
            key in data for key in ("total", "page_no", "page_size"))
        if paging or page > 1:
            if not paging or not isinstance(rows, list):
                raise _incomplete_page()
            number, count, limit = data.get("page_no"), data.get("total"), data.get("page_size")
            if (not all(type(v) is int for v in (number, count, limit))
                    or number != page or not 1 <= limit <= 100 or not 0 <= count <= min(1500, limit * max_pages)
                    or (total is not None and (limit != size or count != total))
                    or len(rows) != min(limit, count - (page - 1) * limit)):
                raise _incomplete_page()
            size, total = limit, count
        if isinstance(rows, list):
            yield from (row for row in rows if isinstance(row, dict))
        if total is None or page * size >= total:
            return
    raise _incomplete_page()


def _route(slot: dict, index: int) -> dict:
    key, model = slot["provider"], slot["model"]
    address = address_for(key, slot["region"], slot["workspace"], slot.get("service"))
    base = address["base"]
    provider = (_compatible(key, "Chat Completions", base, "") if key == "compatible" else PROVIDERS[key])
    if (not _valid_model(model) or (key == "vercel" and not _gateway_id(model)) or
            slot["thinking"] not in ("off", "high", "max") or
            (slot["thinking"] != "off" and (not provider.supports_thinking
                or (key == "kimi" and not model.startswith(("kimi-k3", "kimi-k2.6")))
                or (key == "qwen" and model != "qwen3-max")))):
        raise CompanionError("WBP_CUSTOM_MODEL", "Проверьте название модели и режим рассуждения.")
    check_text(model, 144)
    identity = f"{key}|{base}|{model}|{slot['thinking']}"
    if "name" in address:
        identity += "|service=" + address["name"]
    if "gatewayOnly" in slot:
        identity += "|only=" + slot["gatewayOnly"]
    digest = hashlib.sha256(identity.encode()).hexdigest()[:12]
    record = provider.builder(route_id=f"wbp-custom-{index}-{key}-{digest}", upstream_model=model, enabled=True)
    record.update(provider=key, base_url=base, display_name=provider.label, lane_role=f"{key}_api_lane")
    if slot["thinking"] != "off":
        record["thinking"] = {"type": "enabled", "reasoning_effort": slot["thinking"]}
    routes.validate_route_schema(record)
    return record


def normalize_chat_name(value: str) -> str:
    """Canonical public spelling for the editor and transfers, never a provider id."""
    invalid = CompanionError("WBP_CUSTOM_ALIAS", "Имя до 30 символов. Начните с буквы. Можно добавить пробел, цифры, дефис или _.")
    if (not isinstance(value, str) or len(value) > 256 or _has_forbidden_text_codepoint(value)
            or "\u2028" in value or "\u2029" in value):
        raise invalid
    name = _normalize_visible_text(value).removeprefix("@").strip()
    if (not 1 <= len(name) <= 30 or not name[0].isalpha()
            or not re.fullmatch(r"[\w-]+(?: [\w-]+)*", name)
            or _has_mixed_confusable_alias_scripts(name)):
        raise invalid
    return check_text(name, 30)


def _normalize_slot_names(slots: list) -> None:
    """Only modify freshly read or copied slots. Never rewrite storage on read."""
    if not isinstance(slots, list) or not all(isinstance(s, dict) for s in slots):
        raise ValueError("Invalid desktop roster")
    for slot in slots:
        slot["alias"] = normalize_chat_name(slot.get("alias"))
        if isinstance(slot.get("nicknames"), list):
            slot["nicknames"] = [normalize_chat_name(name) for name in slot["nicknames"]]


def _configuration(slots: list, revision: int, timestamp: str, *, editing: bool = False,
                   named: bool = False) -> tuple[dict, list[dict]]:
    if (not isinstance(slots, list) or len(slots) > MAX_EXTERNAL_ACTORS or type(revision) is not int
            or revision < 1 or not isinstance(timestamp, str) or not timestamp):
        raise ValueError("Invalid desktop roster")
    records, bindings = [], []
    names = {"codex", "кодекс", "luna", "луна", "sol", "сол", "agent 1", "1"}
    for index, slot in enumerate(slots, 1):
        if (not isinstance(slot, dict) or set(slot) - {"nicknames", "gatewayOnly", "service"} != _SLOT
                or not all(isinstance(slot[field], str) for field in _SLOT)
                or (slot["provider"] not in PROVIDERS and slot["provider"] != "compatible")
                or ("service" in slot and (not named or not isinstance(slot["service"], dict)
                                          or slot["transport"] != "api"))
                or slot["transport"] not in ("api", "cli")):
            raise ValueError("Invalid desktop slot")
        key, alias = slot["provider"], slot["alias"]
        allowed_names = {key, gateway_family(key, slot["model"])}
        if "gatewayOnly" in slot:
            only = slot["gatewayOnly"]
            if (key != "vercel" or not isinstance(only, str)
                    or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", only)):
                raise CompanionError("WBP_GATEWAY_PROVIDER", "Укажите один ID исполнителя Vercel или оставьте поле пустым.")
            check_text(only, 63)
        extra = slot.get("nicknames", [])
        if not isinstance(extra, list) or len(extra) > 3 or not all(isinstance(v, str) for v in extra):
            raise CompanionError("WBP_CUSTOM_ALIAS", "Можно добавить до трёх коротких имён для участника.")
        for position, name in enumerate([alias, *extra]):
            folded = name.casefold()
            if (normalize_chat_name(name) != name
                    or folded in names or _RESERVED.get(folded, key) not in allowed_names
                    or (folded in PROVIDERS and folded not in allowed_names and (editing or folded != "vercel"))):
                raise CompanionError("WBP_CUSTOM_ALIAS", "Укажите разные имена и проверьте соответствие модели.")
            # Keep older rosters readable. New names cannot shadow a profile address or slot.
            numbered = r"(?:agent|агент)[ _-]?\d+" if editing else r"agent_\d+"
            if (editing or position) and (folded in {"primary", "gpt", "гпт"} or folded.startswith("gpt-")
                    or re.fullmatch(numbered, folded) or _SHORTHAND.get(folded, key) not in allowed_names):
                raise CompanionError("WBP_CUSTOM_ALIAS", "Имя занято адресом участника. Выберите другое имя.")
            names.add(folded)
        if slot["transport"] == "cli":
            if key not in CLI or any(slot[field] for field in ("region", "workspace", "model", "thinking")):
                raise ValueError("Invalid desktop CLI slot")
            record = {"provider": key, "route_id": f"wbp-cli-{index}-{key}"}
        else:
            record = _route(slot, index)
            records.append(record)
        bindings.append({"display_name": alias, "aliases": [alias, f"Agent {index + 1}", str(index + 1), *extra],
                         "route_id": record["route_id"]})
    # This overlay owns external bindings only. The profile-bound thread
    # selects the primary model after the account has been verified.
    raw = default_agent_bindings(primary_model_id="", api_route_id=bindings[0]["route_id"] if bindings else "",
                                 additional_api_routes=bindings[1:])
    if bindings:
        raw[1].update(bindings[0])
    document = registry.build_actor_registry_document(raw, route_records=records)
    document["registry_revision"] = revision
    document["updated_at_utc"] = timestamp
    for i, (binding, actor, assignment) in enumerate(zip(
            document["slot_bindings"], document["actors"], document["role_assignments"], strict=True)):
        binding.update(binding_revision=revision, created_at=timestamp, updated_at=timestamp)
        actor["revision"] = revision
        assignment["assignment_revision"] = revision
        if i and slots[i - 1]["transport"] == "cli":
            actor.update(transport_adapter_id=registry.CLI_ONE_SHOT_ADAPTER, provider_id=slots[i - 1]["provider"])
    if not registry.validate_actor_registry_document(document).get("valid"):
        raise ValueError("Rejected desktop registry")
    return document, records


def _initial_route(route: dict) -> dict:
    provider = route["provider"]
    spec = PROVIDERS[provider]
    expected = spec.builder()
    routes.validate_route_schema(route)
    if (route.get("base_url") not in spec.regions.values() or route["endpoint_path"] != expected["endpoint_path"]
            or route["auth"] != expected["auth"] or route.get("fallback_eligible") is not False
            or not _valid_model(route["upstream_model"])
            or (provider == "vercel" and not _gateway_id(route["upstream_model"]))):
        raise ValueError("Unapproved desktop route")
    check_text(route["upstream_model"], 144)
    return route


class DesktopProviders(ApiTransportAdapter):
    """Atomic slot overlay. The original owner registry and routes are left intact."""

    # Quoted code and exact replies are compared after receipt, before presentation.
    preserve_reply_whitespace = True

    @classmethod
    def for_native(cls, root: Path) -> DesktopProviders:
        """A missing initial roster needs no paid participant or default model."""
        managed = root / "managed"
        path = registry.agent_bindings_path_or_default(managed)
        # A fresh controller can build a read-only native roster. Keep its
        # timestamps stable between the displayed selection and launch.
        primary, _ = _configuration([], 1, registry.utc_now())

        def initial() -> dict:
            nonlocal primary
            try:
                path.lstat()
            except FileNotFoundError:
                return deepcopy(primary)
            # Never substitute a fresh team for a malformed or disappearing
            # registry this controller has already seen.
            primary = {}
            if path.is_symlink() or not path.is_file():
                return {}
            return registry.desktop_registry(managed)

        return cls(root, initial, allow_primary_only=True)

    def __init__(self, root: Path, initial_registry: Callable[[], dict], *, allow_primary_only: bool = False):
        self.allow_primary_only = allow_primary_only
        self.keys: Connections | None = None
        self._turn = local()
        self.metrics = DesktopMetrics(root)
        self.root = root
        self.initial_registry = initial_registry
        self.path = directory(root, "custom-desktop") / "actors.json"
        self.paths = ExternalModelsPaths.from_root(root / "managed" / "external-models")
        if self.paths.root_dir != root / "managed" / "external-models":
            raise ValueError("Invalid desktop store")
        super().__init__(routes_file=self.paths.routes_file, external_models_dir=self.paths.root_dir,
                         managed_dir=root / "managed")

    @contextmanager
    def native_turn(self, cancel: Event, *, dialogue: tuple[str, ...] = (), require_team: bool = False):
        # Only the synchronous native worker sees this event. Panel probes,
        # browser workflows and a later submission cannot inherit it.
        if hasattr(self._turn, "cancel"):
            raise RuntimeError("Nested native submission")
        observer = self.metrics.turn(cancel, require_team=require_team)
        self._turn.observer = observer
        self._turn.cancel = cancel
        self._turn.dialogue = dialogue
        try:
            yield observer
        finally:
            del self._turn.observer
            del self._turn.dialogue
            del self._turn.cancel
            observer.close()

    def _completion_observer(self) -> NativeObservation | None:
        return getattr(self._turn, "observer", None)

    def _completion_options(self) -> dict[str, Any]:
        cancel = getattr(self._turn, "cancel", None)
        if cancel is None:
            return {}
        return {"timeout_seconds": 120.0, "cancel_event": cancel}

    def snapshot(self) -> tuple[dict, list[dict], list[dict]]:
        if os.path.lexists(self.path):
            data = read_record(self.path)
            if "nicknames" in data:
                # The optional array shares the atomic revision of the roster.
                # The old reader still understands every original slot on rollback.
                groups = data["nicknames"]
                if not isinstance(groups, list) or not all(isinstance(group, list) for group in groups):
                    raise ValueError("Invalid saved names")
                for slot, extra in zip(data["slots"], groups, strict=True):
                    if extra:
                        slot["nicknames"] = extra
            _normalize_slot_names(data["slots"])
            doc, records = _configuration(data["slots"], data["revision"], data["timestamp"], named=self.keys is not None)
            # Presentation metadata shares the atomic roster write but never
            # participates in routing. Treat legacy names as user choices.
            if "automatic_names" in data:
                flags = data["automatic_names"]
                if not isinstance(flags, list) or not all(type(v) is bool for v in flags):
                    raise ValueError("Invalid name preferences")
                for slot, automatic in zip(data["slots"], flags, strict=True):
                    if automatic:
                        slot["automaticName"] = True
            # Saving an alias, role or reasoning level must not re-enable a
            # target the operator disabled on the WBP API screen.
            if records and os.path.lexists(self.paths.routes_file):
                existing = routes.load_routes_file(self.paths.routes_file)["routes"]
                def target(record):
                    return tuple(record[k] for k in ("provider", "base_url", "endpoint_path", "upstream_model"))
                disabled = {target(row) for row in existing if row["enabled"] is not True}
                for record in records:
                    if target(record) in disabled:
                        record["enabled"] = False
            return doc, records, data["slots"]
        return self._defaults()

    def _defaults(self) -> tuple[dict, list[dict], list[dict]]:
        doc, records, slots = deepcopy(self.initial_registry()), [], []
        bindings = [b for b in doc.get("slot_bindings", [])
                    if b.get("slot_id") != registry.PRIMARY_SLOT_ID and b.get("enabled")]
        if len(bindings) > MAX_EXTERNAL_ACTORS:
            raise ValueError("Invalid desktop roster")
        # All slots in this snapshot must refer to the same route-file read.
        available = super()._load_routes() if bindings else {}
        changed = False
        for number, binding in enumerate(bindings, 2):
            # Keep the public connection, picker, and legacy projection in sync.
            # The source document, IDs, revisions and route bindings stay intact.
            old = binding["aliases"]
            names = [_normalize_visible_text(name) for name in old]
            if old != names:
                changed = True
                binding["aliases"] = names
                for actor in doc["actors"]:
                    if actor["actor_id"] == binding["actor_id"] and actor["display_name"] == old[0]:
                        actor["display_name"] = names[0]
            record = _initial_route(available[binding["route_id"]])
            records.append(record)
            spec = PROVIDERS[record["provider"]]
            region = next(name for name, base in spec.regions.items() if base == record["base_url"])
            slots.append({"provider": record["provider"], "alias": binding["aliases"][0], "transport": "api",
                          "model": record["upstream_model"], "workspace": "", "region": region,
                          "thinking": (record.get("thinking") or {}).get("reasoning_effort", "off")})
            # Only the canonical numbered aliases are regenerated on save.
            # Keep all other names visible, including on the first edit of a
            # team that was configured before the desktop overlay existed.
            extra = [name for name in binding["aliases"][1:]
                     if name.casefold() not in {f"agent {number}", str(number)}]
            if extra:
                slots[-1]["nicknames"] = extra
        if changed:
            doc["agent_bindings"] = registry.project_legacy_agent_bindings(doc)
            if not registry.validate_actor_registry_document(doc).get("valid"):
                raise ValueError("Invalid inherited roster")
        return doc, records, slots

    def _reset_choice(self) -> dict:
        if not os.path.lexists(self.path):
            return {}
        try:
            doc, records, slots = self._defaults()
            if not slots or not registry.validate_actor_registry_document(doc).get("valid"):
                return {}
            # The panel may change between display and confirmation.
            stamp = json.dumps([slots, [r["enabled"] for r in records]],
                               sort_keys=True, ensure_ascii=False).encode()
            return {"id": hashlib.sha256(stamp).hexdigest(),
                    "labels": [f'{s["alias"]} · {s["model"]}' for s in slots]}
        except (ValueError, KeyError, TypeError, OSError, StopIteration, CompanionError):
            return {}

    def reset(self, revision: int, defaults: str) -> None:
        """Return to the existing WBP team without touching its registry or credentials."""
        requested = self._reset_choice()
        if (type(revision) is not int or not requested or requested["id"] != defaults
                or self.registry().get("registry_revision") != revision):
            raise CompanionError("WBP_CUSTOM_REVISION", "Команда изменилась. Снова откройте настройки.")
        self.path.unlink()

    def registry(self) -> dict:
        return self.snapshot()[0]

    def _load_routes(self) -> dict[str, dict]:
        return {r["route_id"]: r for r in self.snapshot()[1]}

    def _admitted_provider(self, provider_id: str) -> bool:
        # Desktop routes are rebuilt from pinned presets or checked by
        # _initial_route. Do not expand the general transport admission list.
        return provider_id in PROVIDERS or (self.keys is not None and provider_id == "compatible")

    def use_keychain(self, base, store=None):
        if self.keys is not None or not base.custom or base.root.parent != self.root:
            raise ValueError("Invalid native connection scope")
        self.keys = Connections(base, store)

    def _slot_configured(self, slot):
        if self.keys is None:
            return self.has_key(slot["provider"])
        address = address_for(slot["provider"], slot["region"], slot["workspace"], slot.get("service"))
        return self.keys.configured(slot["provider"], address["base"], address.get("name"))

    def _bound_slot(self, route):
        _, records, slots = self.snapshot()
        api = [slot for slot in slots if slot["transport"] == "api"]
        matches = [slot for slot, record in zip(api, records, strict=True) if route == record and record["enabled"]]
        if len(matches) != 1:
            raise CompanionError("WBP_CUSTOM_REVISION", "Маршрут изменился. Обновите список подключений.")
        return matches[0]

    def _credential_presence(self, provider_id, route):
        if self.keys is not None:
            if provider_id == route.get("provider") and self._slot_configured(self._bound_slot(route)):
                return True, "macos_keychain_reference"
            return False, ""
        return (True, "external_models_broker") if self.has_key(provider_id) else (False, "")

    def _completion_headers(self, route):
        if self.keys is None:
            return super()._completion_headers(route)
        slot = self._bound_slot(route)
        return self.keys.headers(route["provider"], route["base_url"], slot.get("service", {}).get("name"))

    def has_key(self, provider: str) -> bool:
        if provider not in PROVIDERS:
            return False
        if self.keys is not None:
            return self.keys.configured(provider)
        credentials.check_native_store(self.paths)
        return credentials.credential_status(self.paths, provider=provider)["credential_present"] is True

    def build_provider_request(self, *, route, text, model_id="", stream=False):
        payload, meta = super().build_provider_request(route=route, text=text,
                                                       model_id=route["upstream_model"], stream=stream)
        dialogue = getattr(self._turn, "dialogue", ())
        if dialogue:
            # Only reframe text already admitted by the dispatcher. The
            # provider request digest covers the final alternating messages.
            if (not isinstance(dialogue, tuple) or len(dialogue) not in range(3, 14, 2)
                    or not all(isinstance(part, str) and part.strip() for part in dialogue)
                    or "\n".join(dialogue) != text
                    or payload.get("messages") != [{"role": "user", "content": text}]):
                raise ValueError("Invalid direct conversation")
            payload["messages"] = [
                {"role": "assistant" if i % 2 else "user", "content": part}
                for i, part in enumerate(dialogue)
            ]
        if route["provider"] == "openrouter":
            payload["provider"] = {"allow_fallbacks": False}
        if route["provider"] == "vercel":
            # The restriction participates in the route ID. Resolve it from the
            # same admitted roster, never from a model prefix or chat message.
            _, records, slots = self.snapshot()
            api_slots = [s for s in slots if s["transport"] == "api"]
            matched = [s for s, r in zip(api_slots, records, strict=True) if r == route]
            if len(matched) != 1:
                raise ValueError("Gateway participant has changed")
            if "gatewayOnly" in matched[0]:
                payload["providerOptions"] = {"gateway": {"only": [matched[0]["gatewayOnly"]]}}
        if route["provider"] == "kimi" and "k2.6" not in route["upstream_model"]:
            payload.pop("thinking", None)
            if route["upstream_model"].startswith("kimi-k3"):
                payload["reasoning_effort"] = route.get("thinking", {}).get("reasoning_effort", "low")
        if route["provider"] == "qwen":
            payload.pop("thinking", None)
        if route["provider"] == "deepseek" and route.get("thinking", {}).get("type") == "enabled":
            payload["reasoning_effort"] = route["thinking"]["reasoning_effort"]
        return payload, meta

    def save(self, slots: list[dict], revision: int, *, native_edit: bool = False) -> dict:
        try:
            existing, _, previous = self.snapshot()
            current = existing.get("registry_revision", 0)
        except (ValueError, KeyError, OSError):
            if os.path.lexists(self.path):
                raise
            current, previous = 0, []
        if type(revision) is not int or current != revision:
            raise CompanionError("WBP_CUSTOM_REVISION", "Настройки изменились. Обновите список перед сохранением.")
        # Only the native launcher offers an explicit "disconnect last
        # participant" action. An empty web form must never clear a roster.
        if (not isinstance(slots, list) or (not slots and not self.allow_primary_only)
                or not all(isinstance(s, dict) for s in slots)):
            raise ValueError("Invalid desktop roster")
        slots = deepcopy(slots)
        _normalize_slot_names(slots)
        data = {"slots": deepcopy(slots), "revision": current + 1, "timestamp": registry.utc_now()}
        flags = [slot.pop("automaticName", False) for slot in data["slots"]]
        if not all(type(v) is bool for v in flags):
            raise ValueError("Invalid name preferences")
        if any(flags):
            data["automatic_names"] = flags
        doc, _ = _configuration(data["slots"], data["revision"], data["timestamp"], editing=True,
                                named=self.keys is not None)
        # A unique spelling can still conflict with a generated form such as
        # «Скауту». Keep the original team if a declared name would disappear.
        from .desktop_team import roster_names
        from .web_workflow_control import chat_actors

        actors = chat_actors(doc)
        if len(actors) != len(slots) + 1:
            raise ValueError("Invalid team")
        _, ambiguous = roster_names(actors, {s["alias"]: s for s in slots})
        if any(n.casefold() in ambiguous for s in slots for n in [s["alias"], *s.get("nicknames", [])]):
            raise CompanionError("WBP_CUSTOM_ALIAS", "Имя совпадает с обращением к другому участнику. Выберите другое.")
        nicknames = [slot.pop("nicknames", []) for slot in data["slots"]]
        if any(nicknames):
            data["nicknames"] = nicknames
        # A disconnected key can leave several rows unavailable at once.
        # The single-row editor submits an exact ordered subsequence. Only
        # that edit can retain an unconfigured API slot. Readiness is still
        # checked for every remaining participant before launch or delivery.
        removal = (native_edit and self.allow_primary_only and self.keys is not None
                   and len(previous) == len(slots) + 1 and os.path.lexists(self.path)
                   and any(previous[:i] + previous[i+1:] == slots for i in range(len(previous))))
        for slot in slots:
            if slot["transport"] == "cli" and not self.cli_ready(slot["provider"]):
                raise CompanionError("WBP_CUSTOM_CLI", "Сначала подтвердите установку CLI и отдельный вход.")
            if slot["transport"] == "api" and not removal and not self._slot_configured(slot):
                raise CompanionError("WBP_CUSTOM_KEY", "Сохраните ключ выбранного провайдера перед подключением.")
        write_record(self.path, data)
        # The transfer writer may undo only this exact local revision.
        return data

    def catalogue(self) -> dict:
        try:
            doc, _, slots = self.snapshot()
        except (ValueError, OSError, KeyError):
            if os.path.lexists(self.path):
                raise
            doc, slots = {}, []
        # Preview only the saved roster, using the same address rules as the desktop tools.
        from .desktop_team import _FORMS, _NATIVE, _names
        from .web_workflow_control import chat_actors

        by_name = {s["alias"]: s for s in slots}
        addresses = [{"alias": a["alias"], "names": sorted(_names(a, by_name))}
                     for a in chat_actors(doc)] if doc else []
        owners = {key: key for key in PROVIDERS} | _RESERVED | _SHORTHAND | dict.fromkeys(_NATIVE, "primary")
        keys = self.keys.summary(slots) if self.keys is not None else {}
        named = []
        for row in keys.get("keyBindings", []):
            if "name" not in row:
                continue
            provider, region = row["provider"], row["region"]
            original = PROVIDERS.get(provider)
            label = original.label if original else "Chat Completions"
            named.append({"id":provider, "name":row["name"], "label":row["name"] + " · " + label,
                          "regions":[region], "bases":{region:row["base"]}, "workspace": row["workspace"],
                          "models":list(original.models) if original else [],
                          "key":row["enabled"], "cli":False, "cliReady":False})
        return {**keys, "revision": doc.get("registry_revision", 0), "slots": slots, "defaults": self._reset_choice(),
                "addresses": addresses, "nameOwners": owners,
                "gatewayFamilies": _GATEWAY_FAMILIES.copy(),
                "nameForms": {key: sorted(forms) for key, forms in _FORMS.items()},
                "providers": [{"id": key, "label": spec.label, "regions": list(spec.regions), **catalogue_domains(key),
                               **({"bases": spec.regions.copy()} if self.keys is not None else {}),
                               "models": list(spec.models), "key": self.has_key(key), "cli": key in CLI,
                               "cliReady": key in CLI and self.cli_ready(key)}
                              for key, spec in PROVIDERS.items()] + named}

    def named_catalogue(self, request, *, cache_allowed=True):
        if self.keys is None:
            raise ValueError("Missing connection store")
        status = self.keys.summary(self.snapshot()[2])
        target = address_for(request["provider"], request["region"], request["workspace"],
                             {"name":request["name"], "base":request["base"]})
        if (request["revision"] != status["keyRevision"]
                or not any(all(field in r and r[field] == v for field, v in target.items())
                           and r["enabled"] for r in status["keyBindings"])):
            raise CompanionError("WBP_CUSTOM_REVISION", "Подключение изменилось или отключено. Обновите настройки.")
        key, base = target["provider"], target["base"]
        if key == "vercel":
            result = self.model_catalogue(key, target["region"], "", cache_allowed=cache_allowed)
        else:
            headers = self.keys.headers(key, base, target["name"])
            result = {"available": self._models(key, base, headers, headers["Authorization"].removeprefix("Bearer "))}
        return {**result, "name":target["name"], "base":base}

    def discover(self, provider: str, region: str, workspace: str) -> list[str]:
        base = _base(provider, region, workspace)
        if provider == "vercel":
            return self._models(provider, base, {"Accept": "application/json"}, "")
        if self.keys is not None:
            headers = self.keys.headers(provider, base)
            return self._models(provider, base, headers, headers["Authorization"].removeprefix("Bearer "))
        if not self.has_key(provider):
            raise CompanionError("WBP_CUSTOM_KEY", "Сначала добавьте ключ этого провайдера.")
        try:
            headers = _provider_headers(PROVIDERS[provider].builder(), self.paths)
            bearer = headers["Authorization"].removeprefix("Bearer ")
        except Exception:
            raise CompanionError("WBP_CUSTOM_NETWORK", "Каталог недоступен. Проверьте сеть и регион.") from None
        return self._models(provider, base, headers, bearer)

    def _models(self, provider: str, base: str, headers: dict, bearer: str) -> list[str]:
        spec = PROVIDERS[provider] if provider != "compatible" else _compatible(provider, "Chat Completions", base, "")
        names = set()
        for row in _catalogue_rows(provider, base + spec.listing, headers):
            name = row.get("model") if provider == "qwen" else None
            name = name or row.get("id") or row.get("model") or row.get("model_name")
            if _valid_model(name) and (not bearer or bearer not in name) and _chat_model(provider, row):
                try:
                    names.add(check_text(name, 144))
                except CompanionError:
                    continue
        if not names:
            raise CompanionError("WBP_CUSTOM_CATALOG", "Провайдер не вернул список моделей. Проверьте ID вручную.")
        return sorted(names)[:1500]

    def model_catalogue(self, provider: str, region: str, workspace: str, *, cache_allowed: bool = True) -> dict:
        """Only public model IDs can be cached. A catalogue never proves access."""
        if provider != "vercel":
            return {"available": self.discover(provider, region, workspace)}
        _base(provider, region, workspace)
        path = self.path.with_name("vercel-models.json")
        try:
            names = self.discover(provider, region, workspace)
        except CompanionError as error:
            try:
                saved = read_record(path, 300_000)
                date, names = saved["date"], saved["available"]
                parsed = datetime.strptime(date, "%Y-%m-%d")
                if (parsed.date() > datetime.now(timezone.utc).date() or parsed.date().isoformat() != date
                        or not isinstance(names, list) or not 1 <= len(names) <= 1500
                        or not all(_gateway_id(n) and check_text(n, 144) for n in names)):
                    raise ValueError("Invalid public catalogue")
            except (OSError, ValueError, TypeError, KeyError, CompanionError):
                raise error from None
            return {"available": names, "catalogueSource": "cache", "catalogueDate": date}
        saved = {"available": names, "date": datetime.now(timezone.utc).date().isoformat()}
        if cache_allowed:
            try:
                write_record(path, saved)
            except (OSError, ValueError, CompanionError):
                pass  # A non-writable cache must not invalidate a fresh public result.
        return {"available": names, "catalogueSource": "public", "catalogueDate": saved["date"]}

    def _facade(self):
        from .one_shot_cli_runtime import default_production_facade

        facade = default_production_facade()
        private = self.root / "home" / "Library" / "Application Support" / "WildBoarProxy"
        if (facade.homes_root != private / "one-shot-homes"
                or facade.admission_root != private / "one-shot-cli-admission"
                or any(p != p.resolve() for p in (facade.homes_root, facade.admission_root))):
            return None
        return facade

    @staticmethod
    def _proved_cli(packet: dict, provider: str) -> bool:
        return (packet.get("status") == "ok" and packet.get("auth_present") is True
                and packet.get("tool_id") == _FACADE_TOOLS[provider] and packet.get("provider_id") == provider
                and packet.get("secret_value_exposed") is False and packet.get("repo_write_policy") == "denied"
                and packet.get("production_admission_revalidated") is True
                and bool(re.fullmatch(r"[a-f0-9]{64}", str(packet.get("manifest_sha256", ""))))
                and packet.get("resume_supported") is False)

    def cli_ready(self, provider: str) -> bool:
        if provider not in CLI:
            return False
        facade = self._facade()
        return bool(facade and self._proved_cli(facade.session(provider), provider))

    def dispatch_cli(self, state, document: dict, actor: dict, text: str, role: str) -> dict:
        from .kimi_one_shot_cli import _kimi_response_text

        failure = _blocked("WBP_CUSTOM_CLI", "Нет подтверждённого ответа выбранного CLI. Повтор не выполнялся.")
        key = actor.get("provider")
        if key not in CLI or state.live_dispatch_authorized is not True:
            return failure
        check_text(text, 16_384)
        check_text(role, 4096, empty=True)
        request = (f"Роль для этого сообщения. {role}\n\n" if role else "") + text
        lock = state.writer_lock.acquire("custom-cli")
        if lock.get("status") != "ok":
            return _blocked("WBP_CUSTOM_BUSY", "Исполнитель занят.")
        try:
            if (state.registry_document() != document or self.registry() != document or len(request) > 16_384):
                return failure
            ref = registry.resolve_binding_reference(document, alias=actor["alias"])
            matches = [a for a in document["actors"] if a["actor_id"] == ref.get("actor_id")
                       and a["transport_adapter_id"] == registry.CLI_ONE_SHOT_ADAPTER and a["provider_id"] == key]
            if len(matches) != 1 or ref.get("slot_id") != actor["slot"]:
                return failure
            facade = self._facade()
            if facade is None:
                return failure
            admitted = facade.session(key)
            if not self._proved_cli(admitted, key):
                return failure
            result = facade.run_prompt(_FACADE_TOOLS[key], request)
            if (not self._proved_cli(result, key) or result["manifest_sha256"] != admitted["manifest_sha256"]
                    or not re.fullmatch(r"[a-f0-9]{64}", str(result.get("binary_sha256", "")))
                    or result.get("provider_network_allowed") is not True):
                return failure
            parsed = result.get("parsed_output") or {}
            if key == "kimi":
                answer = _kimi_response_text(parsed)
            else:
                answers = [v.get("result") for v in parsed.get("document") or [] if isinstance(v, dict)
                           and v.get("type") == "result" and v.get("subtype") == "success" and v.get("is_error") is False]
                answer = answers[0] if len(answers) == 1 else ""
            return {"status": "ok", "machine_error_code": "OK", "provider": key,
                    "live_provider_proven": True, "dispatch_id": secrets.token_hex(16),
                    "output_text": check_text(answer, 65_536), "transport": "cli"}
        finally:
            state.writer_lock.release(fencing_token=str(lock["fencing_token"]))

    def connections(self) -> list[dict]:
        doc, records, slots = self.snapshot()
        ids = [b["route_id"] for b in doc["slot_bindings"]
               if b["slot_id"] != registry.PRIMARY_SLOT_ID and b["enabled"]]
        output = []
        for slot, identity in zip(slots, ids, strict=True):
            key, cli = slot["provider"], slot["transport"] == "cli"
            if cli:
                ready = self.cli_ready(key)
                state = "cli_ready" if ready else "cli_unavailable"
            else:
                record = next(r for r in records if r["route_id"] == identity)
                state = ("disabled" if record["enabled"] is not True else
                         "configured" if self._slot_configured(slot) else "key_missing")
                ready = state == "configured"
            output.append({"alias": slot["alias"], "provider": key, "transport": slot["transport"],
                           **({"serviceName":slot["service"]["name"]} if "service" in slot else {}),
                           "revision": doc["registry_revision"],
                           "model": check_text(slot["model"], 144) if not cli else "CLI",
                           "ready": ready, "state": state})
        return output

    def public_connections(self) -> list[dict]:
        try:
            return self.connections()
        except (KeyError, OSError, TypeError, CompanionError, ValueError):
            return []
