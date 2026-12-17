# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exact, local WBP generic-password operations. No key enumeration or CLI."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from functools import lru_cache
import re
import sys

from .workflow_companion import CompanionError


_SERVICE = "com.kirponomarev.wildboarproxy.workflow.api.v1"
_MISSING = -25300  # errSecItemNotFound
_NO_DEFAULT = -25307  # errSecNoDefaultKeychain


def credential(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9._+/=-]{8,2048}", value):
        raise CompanionError("WBP_CUSTOM_KEY", "Проверьте ключ сервиса. Вставьте только ключ, без пробелов.")
    return value


def _check(status: int) -> None:
    if status == _NO_DEFAULT:
        raise CompanionError("WBP_KEY_ACCESS", "Связка ключей по умолчанию не найдена. Проверьте её и перезапустите WBP.")
    if status == _MISSING:
        raise CompanionError("WBP_KEY_MISSING", "Запись отсутствует в Связке ключей. Замените ключ для этого подключения.")
    if status:
        raise CompanionError("WBP_KEY_ACCESS", "Связка ключей недоступна или доступ отменён. Проверьте доступ на Mac.")


@lru_cache(maxsize=1)
def _frameworks():
    # Only the native controller needs these frameworks.
    if sys.platform != "darwin":
        raise OSError("Keychain unavailable")
    import ctypes as c
    ptr = c.c_void_p
    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    security = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    for library, name, result, args in (
        (cf, "CFStringCreateWithCString", ptr, [ptr, c.c_char_p, c.c_uint32]),
        (cf, "CFDataCreate", ptr, [ptr, c.c_char_p, c.c_long]),
        (cf, "CFGetTypeID", c.c_ulong, [ptr]),
        (cf, "CFDataGetTypeID", c.c_ulong, []),
        (cf, "CFDataGetLength", c.c_long, [ptr]),
        (cf, "CFDataGetBytePtr", ptr, [ptr]),
        (cf, "CFDictionaryCreate", ptr, [ptr, c.POINTER(ptr), c.POINTER(ptr), c.c_long, ptr, ptr]),
        (cf, "CFArrayCreate", ptr, [ptr, c.POINTER(ptr), c.c_long, ptr]),
        (cf, "CFRelease", None, [ptr]),
        (security, "SecKeychainCopyDefault", c.c_int32, [c.POINTER(ptr)]),
        (security, "SecItemAdd", c.c_int32, [ptr, c.POINTER(ptr)]),
        (security, "SecItemCopyMatching", c.c_int32, [ptr, c.POINTER(ptr)]),
        (security, "SecItemUpdate", c.c_int32, [ptr, ptr]),
        (security, "SecItemDelete", c.c_int32, [ptr]),
    ):
        fn = getattr(library, name)
        fn.restype, fn.argtypes = result, args
    return cf, security


@contextmanager
def controller_store():
    """Bind the user's default before HOME changes. Do not query any items at boot."""
    import ctypes as c

    store = MacKeychain()
    ref = c.c_void_p()
    try:
        cf, security = _frameworks()
        status = security.SecKeychainCopyDefault(c.byref(ref))
    except (OSError, AttributeError):
        # A missing system framework must not disable Codex-only mode.
        status = _NO_DEFAULT
    if not status and ref.value:
        store._default = ref.value
    else:
        store._failure = status or _NO_DEFAULT
    try:
        yield store
    finally:
        if store._default:
            store._default = None
            cf.CFRelease(ref.value)


class MacKeychain:
    """Only WBP-assigned opaque item IDs. Never accept names from a caller's query."""

    _default: int | None = None
    _failure: int = _NO_DEFAULT

    def add(self, account: str, value: str) -> None:
        self._perform(account, "add", credential(value))

    def replace(self, account: str, value: str) -> None:
        self._perform(account, "replace", credential(value))

    def delete(self, account: str) -> None:
        self._perform(account, "delete")

    def read(self, account: str) -> str:
        return credential(self._perform(account, "read"))

    def _perform(self, account: str, operation: str, value: str = "") -> str:
        if not re.fullmatch("[a-f0-9]{64}", account):
            raise ValueError("Invalid local item")
        if not self._default:
            _check(self._failure)
        import ctypes as c
        cf, security = _frameworks()
        ptr = c.c_void_p

        with ExitStack() as stack:
            def own(ref):
                if not ref:
                    raise OSError("Allocation failed")
                stack.callback(cf.CFRelease, ref)
                return ref

            def symbol(key):
                ref = ptr.in_dll(cf if key.startswith("kCF") else security, key).value
                if not ref:
                    raise OSError("Missing system constant")
                return ref

            def string(text):
                return own(cf.CFStringCreateWithCString(None, text.encode("ascii"), 0x08000100))

            def dictionary(entries):
                # NULL callbacks borrow the entries. ExitStack releases each
                # created dictionary before its backing values, including on denial.
                array = ptr * len(entries)
                keys = array(*(symbol(key) for key in entries))
                return own(cf.CFDictionaryCreate(None, keys, array(*entries.values()), len(entries), None, None))

            query = {"kSecClass": symbol("kSecClassGenericPassword"),
                     "kSecAttrService": string(_SERVICE), "kSecAttrAccount": string(account)}
            if operation == "add":
                query["kSecUseKeychain"] = self._default
            else:
                # The controller owns the reference for the entire worker lifetime.
                refs = (ptr * 1)(self._default)
                query["kSecMatchSearchList"] = own(cf.CFArrayCreate(None, refs, 1, None))
            if operation == "read":
                query.update(kSecReturnData=symbol("kCFBooleanTrue"), kSecMatchLimit=symbol("kSecMatchLimitOne"))
                result = ptr()
                _check(security.SecItemCopyMatching(dictionary(query), c.byref(result)))
                data = own(result.value)
                if cf.CFGetTypeID(data) != cf.CFDataGetTypeID():
                    raise ValueError("Invalid item format")
                length = cf.CFDataGetLength(data)
                address = cf.CFDataGetBytePtr(data)
                if not address or not 8 <= length <= 2048:
                    raise ValueError("Invalid item size")
                return c.string_at(address, length).decode("ascii")
            if operation == "delete":
                status = security.SecItemDelete(dictionary(query))
                if status != _MISSING:
                    _check(status)
            elif operation in ("add", "replace"):
                payload = {"kSecValueData": own(cf.CFDataCreate(None, value.encode("ascii"), len(value)))}
                if operation == "add":
                    _check(security.SecItemAdd(dictionary({**query, **payload}), None))
                else:
                    _check(security.SecItemUpdate(dictionary(query), dictionary(payload)))
            else:
                raise ValueError("Invalid item operation")
            return ""
