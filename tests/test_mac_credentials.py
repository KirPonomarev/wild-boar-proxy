# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validate the CF objects on macOS, with every SecItem entry point intercepted."""
import ctypes as c
import sys
from unittest import TestCase, mock, skipUnless

from wild_boar_proxy import mac_credentials as local
from wild_boar_proxy.workflow_companion import CompanionError


class KeychainTests(TestCase):
    def test_invalid_key_or_account_never_calls_platform(self):
        with mock.patch.object(local, "_frameworks") as factory:
            for candidate in ("", "123", " " * 34, "a\nbcdxxxx", "xx:bad:aa", "a" * 2049):
                with self.assertRaises(CompanionError):
                    local.MacKeychain().add("0" * 64, candidate)
            with self.assertRaises(ValueError):
                local.MacKeychain().read("service-from-caller")
            factory.assert_not_called()

    @skipUnless(sys.platform == "darwin", "CoreFoundation available on Mac")
    def test_system_dictionary_and_result_ownership_using_synthetic_items_only(self):
        cf, sec = local._frameworks()
        ptr = c.c_void_p
        functions = {name: self.enterContext(mock.patch.object(sec, "SecItem" + name, return_value=0))
                     for name in ("Add", "CopyMatching", "Update", "Delete")}
        cf.CFDictionaryGetValue.argtypes = [ptr, ptr]
        cf.CFDictionaryGetValue.restype = ptr
        cf.CFStringGetCString.argtypes = [ptr, ptr, c.c_long, c.c_uint32]
        cf.CFStringGetCString.restype = c.c_ubyte
        item = "a" * 64
        sample = b"fixture-unrelated-token"

        def get(obj, name):
            return cf.CFDictionaryGetValue(obj, ptr.in_dll(sec, name).value)

        def where(query):
            self.assertEqual(get(query, "kSecClass"), ptr.in_dll(sec, "kSecClassGenericPassword").value)
            for key, text in [("kSecAttrService", local._SERVICE), ("kSecAttrAccount", item)]:
                buf = c.create_string_buffer(180)
                self.assertTrue(cf.CFStringGetCString(get(query, key), buf, len(buf), 0x08000100))
                self.assertEqual(buf.value.decode("ascii"), text)

        def check_value(attributes):
            data = get(attributes, "kSecValueData")
            self.assertIsNotNone(data)
            self.assertEqual(c.string_at(cf.CFDataGetBytePtr(data), cf.CFDataGetLength(data)), sample)
            return 0

        def add(query, out):
            where(query)
            self.assertIsNone(out)
            return check_value(query)

        def update(query, attrs):
            where(query)
            self.assertIsNone(get(query, "kSecValueData"))
            self.assertIsNone(get(attrs, "kSecAttrService"))
            return check_value(attrs)

        def copy(query, out):
            where(query)
            self.assertEqual(get(query, "kSecReturnData"), ptr.in_dll(cf, "kCFBooleanTrue").value)
            self.assertEqual(get(query, "kSecMatchLimit"), ptr.in_dll(sec, "kSecMatchLimitOne").value)
            c.cast(out, c.POINTER(ptr))[0] = cf.CFDataCreate(None, sample, len(sample))
            return 0

        def delete(query):
            where(query)
            self.assertIsNone(get(query, "kSecReturnData"))
            return -25300

        functions["Add"].side_effect = add
        functions["Update"].side_effect = update
        functions["Delete"].side_effect = delete
        functions["CopyMatching"].side_effect = copy
        keychain = local.MacKeychain()
        keychain.add(item, sample.decode())
        keychain.replace(item, sample.decode())
        self.assertEqual(keychain.read(item), sample.decode())
        keychain.delete(item)
        for fn in functions.values():
            fn.assert_called_once()
        functions["CopyMatching"].side_effect = None
        for result, code in [(-128, "WBP_KEY_ACCESS"), (-25300, "WBP_KEY_MISSING"), (-25293, "WBP_KEY_ACCESS")]:
            functions["CopyMatching"].return_value = result
            with self.assertRaises(CompanionError) as raised:
                keychain.read(item)
            self.assertEqual(raised.exception.code, code)
