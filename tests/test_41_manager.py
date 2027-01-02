from contextlib import closing
from io import BytesIO
from pathlib import Path
import hashlib
import json
import zipfile
import os
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from majestic.manager_protocol import ManagerConnection, ssh_arguments
from scripts.manager_helper import Manager, KnownError, arguments


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        app,state,config=(self.root/part for part in ("app","state","config"))
        for path in (app,state,config):
            path.mkdir()
        self.manager=Manager(app,state,config,app/"manager")
        self.manager.releases.mkdir()
        self.old=self.make_version("v4.0.0-rc.6")
        self.new=self.make_version("v4.1.0-rc.1")
        if os.name=="posix":
            self.manager.current.symlink_to(self.old,target_is_directory=True)
        with closing(sqlite3.connect(self.manager.database)) as db:
            db.executescript("PRAGMA user_version=19; CREATE TABLE history(id INTEGER PRIMARY KEY); INSERT INTO history VALUES(42)")
        (config/"manager-enable-switch").touch()
        self.manager.service_access=Mock()
        self.manager.service_state=Mock(return_value="active")
        self.manager.service=Mock()

    def make_version(self, tag):
        folder=self.manager.releases/tag
        folder.mkdir()
        (folder/".cramer-manager.json").write_text(json.dumps({"tag":tag,"staging":"PASS","schema":19}))
        return folder

    def test_release_order_and_staging_contract(self):
        from scripts.manager_helper import version_key, release_generation, staging_files, RC13_STAGING_FILES

        ordered = ["v4.0.0-rc.6", "v4.1.0-beta.1", "v4.1.0-beta.10", "v4.1.0-rc.9",
                   "v4.1.0-rc.13", "v4.1.0-rc.13.0", "v4.1.0-rc.13.1", "v4.1.0-rc.13.2",
                   "v4.1.0-rc.13.10", "v4.1.0-rc.14", "v4.1.0", "v4.1.1-beta.1", "v4.2.0-rc.13.1", "v4.2.0-rc.13.2", "v4.10.0"]
        self.assertEqual(sorted(reversed(ordered), key=version_key), ordered)
        for tag in ordered:
            modern = ordered.index(tag) >= ordered.index("v4.1.0-rc.13")
            self.assertEqual(staging_files(tag), RC13_STAGING_FILES if modern else ("scripts/check_headless_rc5.py",))
            self.assertEqual(release_generation(tag), 8 if modern or tag == "v4.1.0-rc.9" else 3)

    def test_client_server_release_and_confirmation_formats(self):
        from scripts.manager_helper import PACKAGE, REPO, SUMS

        client = ManagerConnection("operator@test.example")
        for tag in ("v4.1.0", "v4.1.0-beta.1", "v4.1.0-rc.13", "v4.1.0-rc.13.1",
                    "v4.1.0-rc.13.2", "v4.1.0-rc.14", "v4.2.0-rc.13.1", "v4.2.0-rc.13.2", "v4.0.0-rc.6"):
            with self.subTest(tag=tag):
                prefix = f"https://github.com/{REPO}/releases/download/{tag}/"
                info = {"tag_name":tag, "draft":False, "assets":[
                    {"name":name, "browser_download_url":prefix+name, "size":1} for name in (PACKAGE,SUMS)]}
                manifest = ("a"*64 + "  " + PACKAGE + "\n").encode()
                self.manager.public = Mock(side_effect=[json.dumps(info).encode(), manifest])
                self.assertEqual(self.manager.release(tag)["tag"], tag)
                self.assertEqual([call.args[0] for call in self.manager.public.call_args_list],
                                 [f"https://api.github.com/repos/{REPO}/releases/tags/{tag}", prefix+SUMS])
                for op, params in (("release", {"tag":tag}), ("stage", {"tag":tag}),
                                   ("plan", {"tag":tag, "backup":"20261230T123456.123456Z.tar.gz", "mode":"activate"}),
                                   ("activate", {"receipt":"a"*48, "confirm":tag}),
                                   ("rollback", {"receipt":"a"*48, "confirm":tag})):
                    with patch("majestic.manager_protocol.subprocess.run") as ssh:
                        ssh.return_value = Mock(returncode=0, stdout=b'{"protocol":1,"result":{}}')
                        client.request(op, **params)
                        self.assertEqual(arguments(json.loads(ssh.call_args.kwargs["input"])), (op,params))

    def test_bad_versions_rejected_before_network(self):
        client = ManagerConnection("operator@test.example")
        self.manager.public = Mock()
        for tag in ("v4.1.0-rc.01", "v4.01.0", "v4.1.0-beta.1.2", "v4.1.0-rc.١",
                    "v4.1.0-rc.13.01", "v4.1.0-rc.-1", "v4.1.0-rc.13.1?x", "v4.1.0/..",
                    "v4.1.0-rc.13.1\n", "v4.1.0-alpha.1", "v4.1.0+" , None):
            with self.subTest(tag=tag), patch("majestic.manager_protocol.subprocess.run") as ssh:
                with self.assertRaises(KnownError):
                    client.request("stage", tag=tag)
                ssh.assert_not_called()
                with self.assertRaises(KnownError):
                    arguments({"protocol":1, "operation":"stage", "arguments":{"tag":tag}})
                with self.assertRaises(KnownError):
                    self.manager.release(tag)
        self.manager.public.assert_not_called()

    @unittest.skipUnless(os.name=="posix", "Linux release symlinks")
    def test_rc_patch_plan_confirm_and_stable_direction(self):
        self.manager.wait_health = Mock()
        archive = self.manager.backup()["file"]
        for tag in ("v4.1.0-rc.13", "v4.1.0-rc.13.1", "v4.1.0-rc.13.2", "v4.1.0-rc.14", "v4.1.0"):
            self.make_version(tag)
            plan = self.manager.plan(tag, archive, "activate")
            with self.assertRaises(KnownError):
                self.manager.activate(plan["receipt"], "v4.1.0-rc.12")
            self.assertEqual(self.manager.activate(plan["receipt"], tag)["active"], tag)
        with self.assertRaisesRegex(KnownError, "более новую"):
            self.manager.plan("v4.1.0-rc.14", archive, "activate")
        self.assertEqual(self.manager.plan("v4.1.0-rc.14", archive, "rollback")["mode"], "rollback")

    def test_ssh_tag_validation_accepts_rc_patch_and_rejects_invalid_paths(self):
        for tag in ("v4.1.0-rc.13", "v4.1.0-rc.13.1", "v4.2.0-rc.25.17"):
            self.assertEqual(arguments({"protocol":1,"operation":"stage","arguments":{"tag":tag}}),
                             ("stage", {"tag":tag}))
        for tag in ("v4.1.0-rc.13.", "v4.1.0-rc.13.1.2", "../v4.1.0-rc.13.1",
                    "v4.1.0-rc.13.1\n", "v4.1.0-rc.13.1/../../", "4.1.0-rc.13.1"):
            with self.subTest(tag=tag), self.assertRaises(KnownError):
                arguments({"protocol":1,"operation":"stage","arguments":{"tag":tag}})

    def test_rc13_zip_requires_both_integrity_checks(self):
        from scripts.manager_helper import PACKAGE, SUMS, ZIP_PACKAGE

        package = b"synthetic Ubuntu tar"
        expected = hashlib.sha256(package).hexdigest()

        def make_archive(inner):
            output = BytesIO()
            with zipfile.ZipFile(output, "w") as archive:
                archive.writestr(PACKAGE, inner)
                archive.writestr(SUMS, f"{expected}  {PACKAGE}\n")
            return output.getvalue()

        good = make_archive(package)
        meta = {"tag": "v4.1.0-rc.13", "package": ZIP_PACKAGE,
                "bytes": len(good), "sha256": hashlib.sha256(good).hexdigest()}
        self.manager.public = Mock(return_value=good)
        self.assertEqual(self.manager.verified_package(meta), (package, expected))
        bad = make_archive(b"damaged tar")
        self.manager.public.return_value = bad
        with self.assertRaisesRegex(KnownError, "SHA_MISMATCH"):
            self.manager.verified_package(meta)
        new_meta = meta | {"bytes": len(bad), "sha256": hashlib.sha256(bad).hexdigest()}
        with self.assertRaisesRegex(KnownError, "SHA_INNER"):
            self.manager.verified_package(new_meta)

    def test_rc13_reports_specific_missing_zip_member(self):
        from scripts.manager_helper import PACKAGE, SUMS, ZIP_PACKAGE

        output = BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr(PACKAGE, b"archive with missing manifest")
        raw = output.getvalue()
        self.manager.public = Mock(return_value=raw)
        metadata = {"tag":"v4.1.0-rc.13", "package":ZIP_PACKAGE, "bytes":len(raw),
                    "sha256":hashlib.sha256(raw).hexdigest()}
        with self.assertRaisesRegex(KnownError, "ZIP_MISSING") as caught:
            self.manager.verified_package(metadata)
        self.assertIn(SUMS, str(caught.exception))

    def test_rc13_staging_rejects_each_missing_file_before_execution(self):
        from scripts.manager_helper import RC13_STAGING_FILES

        root = self.root / "candidate"
        (root / "scripts").mkdir(parents=True)
        self.manager.run = Mock()
        for filename in RC13_STAGING_FILES:
            (root / filename).touch()
        for filename in RC13_STAGING_FILES:
            with self.subTest(filename=filename):
                (root / filename).unlink()
                with self.assertRaisesRegex(KnownError, "STAGING_SCRIPT_MISSING") as caught:
                    self.manager.stage_health(root, "v4.1.0-rc.13.1")
                self.assertIn(filename, str(caught.exception))
                (root / filename).touch()
        self.manager.run.assert_not_called()

    def test_rc13_staging_runs_real_synthetic_probe_and_requires_complete_report(self):
        import subprocess
        import sys
        from scripts.manager_helper import RC13_STAGING_CHECKS

        root = Path(__file__).resolve().parents[1]

        def local_runner(*args, timeout):
            self.assertIn("--property=PrivateNetwork=yes", args)
            self.assertIn(f"--property=InaccessiblePaths={self.manager.state} {self.manager.config}", args)
            return subprocess.run([sys.executable, args[-1]], check=True, capture_output=True, timeout=timeout)

        self.manager.run = Mock(side_effect=local_runner)
        from majestic.server_api import VERSION
        self.assertEqual(VERSION, "4.2.0-rc.13.2")
        with self.assertRaisesRegex(KnownError, "версию и схему"):
            self.manager.stage_health(root, "v4.1.0-rc.13.1")
        report = self.manager.stage_health(root, "v4.2.0-rc.13.2")
        self.assertEqual(report, {"schema":19, "staging":"PASS", "checks":sorted(RC13_STAGING_CHECKS)})
        self.manager.run = Mock(return_value=Mock(stdout=json.dumps(
            {"version":"4.2.0-rc.13.2", "schema":19, "contract":"rc13-staging-v1", "checks":["local_https"],
             "discord_gateway_connected":False})))
        with self.assertRaisesRegex(KnownError, "STAGING_CONTRACT"):
            self.manager.stage_health(root, "v4.2.0-rc.13.2")

    def test_old_and_new_backup_status_persists(self):
        from scripts.server_backup import bundle
        old=bundle(self.manager.database,self.manager.backup_dir)
        self.assertIsNone(self.manager.backups()[0].get("restore"))
        self.manager.verify(old.name)
        new=self.manager.backup()
        rows={item["file"]:item for item in self.manager.backups()}
        self.assertEqual(rows[old.name]["restore"],"PASS")
        self.assertEqual(rows[new["file"]]["restore"],"PASS")

    def test_operation_allowlist_and_ssh_host_key(self):
        cmd=ssh_arguments("operator@example.test",22)
        self.assertIn("StrictHostKeyChecking=yes",cmd)
        self.assertIn("ForwardAgent=no",cmd)
        self.assertEqual(cmd[-1],"sudo -n /usr/local/sbin/cramer-manager")
        for target in ("root@example.test","x@-ProxyCommand","x@host;whoami"):
            with self.assertRaises(ValueError):
                ssh_arguments(target,22)
        self.assertRaises(ValueError,ManagerConnection("x@host").request,"exec",command="anything")
        for op,extra in (("logs",{"minutes":True,"level":6}),("stage",{"tag":"../../host"}),
                         ("download",{"backup":"../../../main.sqlite3","recipient":"x"}),
                         ("overview",{"command":"arbitrary"})):
            with self.subTest(op=op), self.assertRaises(KnownError):
                arguments({"protocol":1,"operation":op,"arguments":extra})

    def test_archive_rejects_symlink_traversal_and_special_files(self):
        for name, kind in (("../evil",tarfile.REGTYPE),("majestic/link",tarfile.SYMTYPE),
                           ("majestic/socket",tarfile.FIFOTYPE)):
            with self.subTest(name=name):
                archive=self.root/"input.tar.gz"
                with tarfile.open(archive,"w:gz") as output:
                    item=tarfile.TarInfo(name)
                    item.type=kind
                    output.addfile(item,BytesIO())
                with self.assertRaises(KnownError):
                    self.manager.extract(archive,self.root/"target")

    def test_log_response_lists_time_and_levels_without_raw_message(self):
        hidden="discord bot token secret Authorization Bearer PASSWORD"
        row={"PRIORITY":"3","__REALTIME_TIMESTAMP":"120000000","MESSAGE":hidden,"_PID":"250"}
        self.manager.run=Mock(return_value=Mock(stdout=json.dumps(row).encode()))
        result=self.manager.logs(60,6)
        self.assertNotIn(hidden,str(result))
        self.assertEqual(result,[{"timestamp":120,"level":3,"message":"Неизвестный формат журнала · исходный текст защищён"}])

    def test_log_exposes_known_status_and_error_type_only(self):
        rows = [
            {"PRIORITY":"3","__REALTIME_TIMESTAMP":"120000000","_PID":"1",
             "MESSAGE":"cramer.service: Main process exited, code=exited, status=1/FAILURE"},
            {"PRIORITY":"3","__REALTIME_TIMESTAMP":"121000000","_PID":"200",
             "MESSAGE":"2026-12-23 11:00:00,000 ERROR __main__ Сервер остановлен (RuntimeError)"},
        ]
        self.manager.run = Mock(return_value=Mock(stdout="\n".join(map(json.dumps, rows)).encode()))
        self.assertEqual([item["message"] for item in self.manager.logs(60, 6)],
                         [rows[0]["MESSAGE"], "Сервер остановлен (RuntimeError)"])

    @unittest.skipUnless(os.name=="posix","File switch tested on Ubuntu/Linux")
    def test_activate_requires_plan_and_reverts_on_failed_health(self):
        snapshot=self.manager.backup()
        self.assertEqual(snapshot["schema"],19)
        (self.manager.config/"manager-enable-switch").unlink()
        with self.assertRaisesRegex(KnownError,"отключено"):
            self.manager.plan(self.new.name,snapshot["file"],"activate")
        (self.manager.config/"manager-enable-switch").touch()
        plan=self.manager.plan(self.new.name,snapshot["file"],"activate")
        with self.assertRaisesRegex(KnownError,"План устарел"):
            self.manager.activate(plan["receipt"],self.old.name)
        self.assertEqual(self.manager.current.resolve(),self.old)
        self.manager.wait_health=Mock(side_effect=[KnownError("FAILED"),None])
        with patch("pwd.getpwnam",return_value=Mock(pw_uid=os.getuid(),pw_gid=os.getgid())):
            with self.assertRaisesRegex(KnownError,"Восстановлена версия"):
                self.manager.activate(plan["receipt"],self.new.name)
        self.assertEqual(self.manager.current.resolve(),self.old)
        with closing(sqlite3.connect(self.manager.database)) as db:
            self.assertEqual(db.execute("select id from history").fetchall(),[(42,)])
        with self.assertRaisesRegex(KnownError,"недоступен"):
            self.manager.activate(plan["receipt"],self.new.name)

    @unittest.skipUnless(os.name=="posix","File switch tested on Ubuntu/Linux")
    def test_success_and_explicit_rollback_restore_selected_snapshot(self):
        (self.manager.state/"attachments").mkdir()
        attachment=self.manager.state/"attachments"/"image.txt"
        attachment.write_text("old")
        first=self.manager.backup()
        self.manager.wait_health=Mock()
        plan=self.manager.plan(self.new.name,first["file"],"activate")
        self.assertEqual(self.manager.activate(plan["receipt"],self.new.name)["active"],self.new.name)
        with closing(sqlite3.connect(self.manager.database)) as db:
            db.execute("INSERT INTO history VALUES(99)")
            db.commit()
        attachment.write_text("new")
        plan=self.manager.plan(self.old.name,first["file"],"rollback")
        with patch("pwd.getpwnam",return_value=Mock(pw_uid=os.getuid(),pw_gid=os.getgid())):
            rolled=self.manager.rollback(plan["receipt"],self.old.name)
        self.assertEqual(self.manager.current.resolve(),self.old)
        self.assertEqual(attachment.read_text(),"old")
        with closing(sqlite3.connect(self.manager.database)) as db:
            self.assertEqual(db.execute("select id from history").fetchall(),[(42,)])
        self.assertEqual(self.manager.verify(rolled["final_backup"]["file"])["schema"],19)
