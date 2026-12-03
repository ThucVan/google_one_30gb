import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import setup_env as se


class SetupEnvTests(unittest.TestCase):
    def test_frida_version_check_accepts_only_v16(self):
        self.assertTrue(se.is_frida_supported("16.5.9"))
        self.assertTrue(se.is_frida_supported("16.0.0"))
        self.assertFalse(se.is_frida_supported("15.2.2"))
        self.assertFalse(se.is_frida_supported("17.0.0"))
        self.assertFalse(se.is_frida_supported(""))
        self.assertFalse(se.is_frida_supported(None))

    def test_check_env_returns_zero_when_ready(self):
        output = io.StringIO()
        with patch.object(se, "get_installed_frida_version", return_value="16.5.9"), \
                patch.object(se, "locate_existing_adb", return_value="C:/adb/adb.exe"), \
                redirect_stdout(output):
            code = se.main(["--check-env"])
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue().strip(), "")

    def test_check_env_returns_one_when_missing_frida_or_adb(self):
        output = io.StringIO()
        with patch.object(se, "get_installed_frida_version", return_value=None), \
                patch.object(se, "locate_existing_adb", return_value=None), \
                redirect_stdout(output):
            code = se.main(["--check-env"])
        self.assertEqual(code, 1)
        self.assertIn("frida 16.x", output.getvalue())
        self.assertIn("ADB", output.getvalue())

    def test_find_adb_uses_existing_without_downloading(self):
        with patch.object(se, "locate_existing_adb", return_value="C:/fake/adb.exe"), \
                patch.object(se, "download_platform_tools") as download:
            result = se.find_adb()
        self.assertEqual(result, "C:/fake/adb.exe")
        download.assert_not_called()

    def test_find_adb_falls_back_to_download_when_missing(self):
        with patch.object(se, "locate_existing_adb", return_value=None), \
                patch.object(se, "download_platform_tools", return_value="C:/dl/adb.exe") as download:
            result = se.find_adb()
        self.assertEqual(result, "C:/dl/adb.exe")
        download.assert_called_once()


if __name__ == "__main__":
    unittest.main()
