# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validate the CF objects on macOS, with every SecItem entry point intercepted."""
import ctypes as c
import sys
from unittest import TestCase, mock, skipUnless

from wild_boar_proxy import mac_credentials as local
from wild_boar_proxy.workflow_companion import CompanionError


class KeychainTests(TestCase):
    def test_missing_user_default_never_uses_an_implicit_store_or_blocks_startup(self):
        cf, sec = mock.Mock(), mock.Mock()
        sec.SecKeychainCopyDefault.return_value = -25307
        with mock.patch.object(local, "_frameworks", return_value=(cf, sec)):
            with local.controller_store() as store:
                with self.assertRaises(CompanionError) as error:
                    store.add("a" * 64, "local-test-value")
                self.assertEqual(error.exception.code, "WBP_KEY_ACCESS")
                self.assertIn("по умолчанию", str(error.exception))
            sec.SecItemAdd.assert_not_called()
            cf.CFRelease.assert_not_called()

    def test_reference_released_once_and_invalidated_on_controller_error(self):
        cf, sec = mock.Mock(), mock.Mock()
        def capture(ptr):
            c.cast(ptr, c.POINTER(c.c_void_p))[0] = 123
            return 0
        sec.SecKeychainCopyDefault.side_effect = capture
        with mock.patch.object(local, "_frameworks", return_value=(cf, sec)):
            with self.assertRaises(TimeoutError):
                with local.controller_store() as store:
                    raise TimeoutError
            cf.CFRelease.assert_called_once_with(123)
            with self.assertRaises(CompanionError):
                store.read("a" * 64)
            sec.SecItemCopyMatching.assert_not_called()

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
        cf.CFArrayGetCount.argtypes, cf.CFArrayGetCount.restype = [ptr], c.c_long
        cf.CFArrayGetValueAtIndex.argtypes, cf.CFArrayGetValueAtIndex.restype = [ptr, c.c_long], ptr
        cf.CFStringGetCString.argtypes = [ptr, ptr, c.c_long, c.c_uint32]
        cf.CFStringGetCString.restype = c.c_ubyte
        item = "a" * 64
        sample = b"fixture-unrelated-token"

        def get(obj, name):
            return cf.CFDictionaryGetValue(obj, ptr.in_dll(sec, name).value)

        # A synthetic CF object stands in for the retained user keychain.
        sentinel = cf.CFStringCreateWithCString(None, b"sentinel", 0x08000100)
        def capture(out):
            c.cast(out, c.POINTER(ptr))[0] = sentinel
            return 0
        self.enterContext(mock.patch.object(sec, "SecKeychainCopyDefault", side_effect=capture))

        def where(query, adding=False):
            target = get(query, "kSecUseKeychain")
            search = get(query, "kSecMatchSearchList")
            if adding:
                self.assertEqual(target, sentinel)
                self.assertIsNone(search)
            else:
                self.assertIsNone(target)
                self.assertIsNotNone(search)
                self.assertEqual(cf.CFArrayGetCount(search), 1)
                self.assertEqual(cf.CFArrayGetValueAtIndex(search, 0), sentinel)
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
            where(query, adding=True)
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
        keychain = self.enterContext(local.controller_store())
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
