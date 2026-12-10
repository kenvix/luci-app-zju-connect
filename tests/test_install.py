import importlib.util
import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer = load_module("zju_connect_installer", ROOT / "tools" / "install.py")
packager = load_module("zju_connect_packager", ROOT / "tools" / "package.py")


def temporary_directory(prefix):
    return Path(tempfile.mkdtemp(prefix=prefix))


def write_archive(path, extra_members=()):
    members = {
        "etc/config/zju-connect": b"config client 'main'\noption enabled '0'\n",
        "etc/init.d/zju-connect": b"#!/bin/sh\n",
        "usr/libexec/zju-connect-manager": b"#!/usr/bin/python3\n",
    }
    with tarfile.open(path, "w:gz") as archive:
        for name, data in members.items():
            item = tarfile.TarInfo(name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
        for name, data in extra_members:
            item = tarfile.TarInfo(name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))


class InstallerTests(unittest.TestCase):
    def build_archive(self, case_dir):
        archive = case_dir / "application.tar.gz"
        packager.build(ROOT, archive)
        return archive

    def test_build_archive_installs_application_payload_into_temp_root(self):
        case_dir = temporary_directory("zju-install-roundtrip-")
        archive = self.build_archive(case_dir)
        target_root = case_dir / "target"
        target_root.mkdir()

        result = installer.install_archive(archive, target_root, finalize=False)

        self.assertTrue(result["installed"])
        self.assertFalse(result["client_started"])
        self.assertEqual(
            (target_root / "etc/config/zju-connect").read_bytes(),
            (ROOT / "root/etc/config/zju-connect").read_bytes(),
        )
        self.assertEqual(
            (target_root / "usr/libexec/zju-connect-manager").read_bytes(),
            (ROOT / "root/usr/libexec/zju-connect-manager").read_bytes(),
        )
        self.assertEqual(
            (target_root / "www/luci-static/resources/view/zju-connect/settings.js").read_bytes(),
            (ROOT / "htdocs/luci-static/resources/view/zju-connect/settings.js").read_bytes(),
        )
        self.assertTrue((target_root / "etc/zju-connect").is_dir())

    def test_existing_uci_is_preserved_and_second_install_creates_backup(self):
        case_dir = temporary_directory("zju-install-backup-")
        archive = self.build_archive(case_dir)
        target_root = case_dir / "target"
        target_root.mkdir()
        installer.install_archive(archive, target_root, finalize=False)

        config_path = target_root / "etc/config/zju-connect"
        local_config = "config client 'main'\noption username 'router-owner'\n"
        config_path.write_text(local_config, encoding="utf-8")
        manager_path = target_root / "usr/libexec/zju-connect-manager"
        old_manager = b"local router manager version\n"
        manager_path.write_bytes(old_manager)

        result = installer.install_archive(archive, target_root, finalize=False)

        backup = Path(result["backup"])
        self.assertTrue(backup.is_dir())
        self.assertEqual(config_path.read_text(encoding="utf-8"), local_config)
        self.assertEqual((backup / "usr/libexec/zju-connect-manager").read_bytes(), old_manager)
        self.assertEqual(
            manager_path.read_bytes(),
            (ROOT / "root/usr/libexec/zju-connect-manager").read_bytes(),
        )
        self.assertFalse((backup / "etc/config/zju-connect").exists())

    def assert_rejected_before_writes(self, extra_members):
        case_dir = temporary_directory("zju-install-reject-")
        archive = case_dir / "malicious.tar.gz"
        write_archive(archive, extra_members)
        target_root = case_dir / "target"
        target_root.mkdir()

        with self.assertRaises(ValueError):
            installer.install_archive(archive, target_root, finalize=False)

        self.assertEqual(list(target_root.iterdir()), [])
        self.assertFalse((target_root / "root/.local/share/Trash/files").exists())
        return case_dir

    def test_path_traversal_member_is_rejected_before_writes(self):
        case_dir = self.assert_rejected_before_writes([("../outside", b"unexpected")])
        self.assertFalse((case_dir / "outside").exists())

    def test_duplicate_member_is_rejected_before_writes(self):
        self.assert_rejected_before_writes([
            ("usr/libexec/zju-connect-manager", b"duplicate manager\n")
        ])

    def test_unknown_file_is_rejected_before_writes(self):
        self.assert_rejected_before_writes([("usr/share/unapproved/file", b"unexpected")])

    @unittest.skipUnless(os.name == "posix", "POSIX package mode checks only")
    def test_package_archive_marks_runtime_binary_executable(self):
        case_dir = temporary_directory("zju-package-modes-")
        source_root = case_dir / "source"
        binary = source_root / "root/usr/bin/zju-connect"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"runtime binary placeholder")
        archive = case_dir / "application.tar.gz"

        packager.build(source_root, archive)

        with tarfile.open(archive) as package:
            self.assertEqual(package.getmember("usr/bin/zju-connect").mode, 0o755)

    @unittest.skipUnless(os.name == "posix", "POSIX file mode checks only")
    def test_installed_file_and_directory_permissions(self):
        case_dir = temporary_directory("zju-install-modes-")
        archive = self.build_archive(case_dir)
        target_root = case_dir / "target"
        target_root.mkdir()

        result = installer.install_archive(archive, target_root, finalize=False)

        mode = lambda path: Path(path).stat().st_mode & 0o777
        self.assertEqual(mode(target_root / "etc/config/zju-connect"), 0o600)
        self.assertEqual(mode(target_root / "usr/libexec/zju-connect-manager"), 0o755)
        self.assertEqual(mode(target_root / "etc/init.d/zju-connect"), 0o755)
        self.assertEqual(mode(target_root / "www/luci-static/resources/view/zju-connect/settings.js"), 0o644)
        self.assertEqual(mode(target_root / "etc/zju-connect"), 0o700)
        self.assertEqual(mode(result["backup"]), 0o700)


if __name__ == "__main__":
    unittest.main(verbosity=2)
