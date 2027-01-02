"""No remote connections. Build real tar, ZIP and manifests and drive the Qt worker."""
import hashlib
import json
import tarfile
import time
import unittest
import urllib.error
import zipfile
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from majestic.manager_release import API, ReleaseFailure, SKIPPED, verify_release
from majestic.server_manager import ManagerWindow
from scripts.manager_helper import Manager, REPO, PACKAGE, SUMS, ZIP_PACKAGE, ZIP_SUMS, WINDOWS_ZIP, staging_files

TAG = "v4.2.0-rc.13.1"
RELEASE = f"{API}/releases/tags/{TAG}"
REF = f"{API}/git/ref/tags/{TAG}"
PREFIX = f"https://github.com/{REPO}/releases/download/{TAG}/"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(version=TAG[1:], *, inner_ok=True, plain=False, missing=False):
    output = BytesIO()
    with tarfile.open(fileobj=output,mode="w:gz") as tar:
        scripts = staging_files(TAG)
        for name in (*scripts[int(missing):], "majestic/server_api.py"):
            entry = tarfile.TarInfo(name)
            data = f'VERSION = "{version}"\n'.encode()
            entry.size = len(data)
            tar.addfile(entry,BytesIO(data))
    package = output.getvalue()
    manifest = f"{sha(package) if inner_ok else '0'*64}  {PACKAGE}\n".encode()
    if plain:
        files = {PACKAGE:package,SUMS:manifest}
    else:
        outer = BytesIO()
        with zipfile.ZipFile(outer,"w") as archive:
            archive.writestr(PACKAGE,package)
            archive.writestr(SUMS,manifest)
        files = {ZIP_PACKAGE:outer.getvalue(), WINDOWS_ZIP:b"windows fixture"}
        files[ZIP_SUMS] = "".join(f"{sha(v)}  {k}\r\n" for k,v in files.items()).encode()
    assets = [{"name":k, "size":len(v), "state":"uploaded", "browser_download_url":PREFIX+k,
               "digest":"sha256:"+sha(v)} for k,v in files.items()]
    info = dict(tag_name=TAG,draft=False,published_at="2026-12-01T00:00:00Z",assets=assets)
    ref = {"ref":"refs/tags/"+TAG,"object":{"type":"commit","sha":"b"*40}}
    return {RELEASE:info,REF:ref,**{PREFIX+k:v for k,v in files.items()}}


def replies(data):
    def fetch(url,limit):
        response=data[url]
        if isinstance(response,BaseException):
            raise response
        return response if isinstance(response,bytes) else json.dumps(response).encode()
    return patch.object(Manager,"public",side_effect=fetch)


class ReleaseTests(unittest.TestCase):
    def test_github_exact_ref_and_both_zip_hashes(self):
        data=fixture()
        with replies(data) as get:
            result=verify_release(TAG)
        self.assertEqual([c.args[0] for c in get.call_args_list],[RELEASE,REF,PREFIX+ZIP_SUMS,PREFIX+ZIP_PACKAGE])
        self.assertEqual(result.outer,sha(data[PREFIX+ZIP_PACKAGE]))
        with zipfile.ZipFile(BytesIO(data[PREFIX+ZIP_PACKAGE])) as archive:
            self.assertEqual(result.inner,sha(archive.read(PACKAGE)))
        self.assertFalse(result.missing)

    def test_standalone_tar_and_annotated_tag(self):
        data=fixture(plain=True)
        data[REF]["object"]["type"]="tag"
        with replies(data):
            proof=verify_release(TAG)
        self.assertEqual(proof.inner,proof.outer)

    def test_no_published_release_or_invalid_reference(self):
        for field,value in [("draft",True),("published_at",None),("tag_name","v4.1.0-rc.13.1")]:
            data=fixture()
            data[RELEASE][field]=value
            with self.subTest(field=field), replies(data) as get, self.assertRaisesRegex(ReleaseFailure,"RELEASE_INVALID"):
                verify_release(TAG)
            self.assertEqual(get.call_count,1)
        for body in (b"not JSON",[],{"ref":"refs/heads/other"},urllib.error.HTTPError(REF,404,"",None,None)):
            with replies({**fixture(),REF:body}), self.assertRaises(ReleaseFailure) as failure:
                verify_release(TAG)
            self.assertFalse(failure.exception.published)

    def test_missing_ambiguous_incomplete_and_foreign_assets(self):
        for what in ("manifest","package","duplicate","pending","wrong_url","file404"):
            data=fixture()
            assets=data[RELEASE]["assets"]
            if what=="manifest":
                assets.pop()
            elif what=="package":
                assets.pop(0)
            elif what=="duplicate":
                assets.append(assets[0])
            elif what=="pending":
                assets[0]["state"]="new"
            elif what=="wrong_url":
                assets[0]["browser_download_url"]="https://example.invalid/package"
            else:
                data[PREFIX+ZIP_PACKAGE]=urllib.error.HTTPError(PREFIX,404,"",None,None)
            with self.subTest(what=what), replies(data), self.assertRaises(ReleaseFailure) as failure:
                verify_release(TAG)
            self.assertTrue(failure.exception.published)
            self.assertEqual(failure.exception.checksum,SKIPPED)

    def test_manifest_requires_unambiguous_linux_entry(self):
        for body in (b"no matching digest\n",fixture()[PREFIX+ZIP_SUMS]*2):
            data=fixture()
            data[PREFIX+ZIP_SUMS]=body
            data[RELEASE]["assets"][-1].update(size=len(body),digest="sha256:"+sha(body))
            with replies(data), self.assertRaisesRegex(ReleaseFailure,"SHA_MANIFEST") as failure:
                verify_release(TAG)
            self.assertEqual(failure.exception.checksum,SKIPPED)

    def test_manifest_metadata_outer_and_inner_tampering(self):
        for case,code in (("manifest","SHA_METADATA"),("metadata","SHA_METADATA"),
                          ("bytes","SHA_MISMATCH"),("inner","SHA_INNER")):
            data=fixture(inner_ok=case!="inner")
            if case=="manifest":
                data[PREFIX+ZIP_SUMS]=b"X"+data[PREFIX+ZIP_SUMS][1:]
            if case=="metadata":
                data[RELEASE]["assets"][0]["digest"]="sha256:"+"0"*64
            if case=="bytes":
                data[PREFIX+ZIP_PACKAGE]=b"X"+data[PREFIX+ZIP_PACKAGE][1:]
            with self.subTest(case=case), replies(data), self.assertRaisesRegex(ReleaseFailure,code) as failure:
                verify_release(TAG)
            self.assertEqual(failure.exception.checksum,"FAIL")

    def test_relabelled_server_and_missing_staging_files(self):
        with replies(fixture("4.1.0-rc.13.1")), self.assertRaisesRegex(ReleaseFailure,"PACKAGE_VERSION") as failure:
            verify_release(TAG)
        self.assertEqual(failure.exception.checksum,"PASS")
        with replies(fixture(missing=True)):
            self.assertTrue(verify_release(TAG).missing)

    def test_tag_input_and_network_error(self):
        with replies({}) as get, self.assertRaisesRegex(ReleaseFailure,"RELEASE_TAG"):
            verify_release(TAG+"/..")
        get.assert_not_called()
        with replies({RELEASE:TimeoutError()}), self.assertRaisesRegex(ReleaseFailure,"GITHUB_NETWORK"):
            verify_release(TAG)


class UpdateWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch("majestic.server_manager.QSettings",return_value=QSettings(
                tmp.name+"/isolated.ini",QSettings.Format.IniFormat)):
            self.w=ManagerWindow(auto_connect=False)
        self.w.nav.setCurrentRow(1)
        self.w.tag.setText(TAG)
        self.w.connection_factory=Mock(side_effect=AssertionError("unexpected SSH"))
        self.w.show()
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.hide)

    def click(self,data):
        with replies(data):
            self.w.release_button.click()
            end=time.monotonic()+8
            while self.w.job and time.monotonic()<end:
                self.app.processEvents()
                time.sleep(.003)
            self.assertIsNone(self.w.job)

    def blocked(self):
        w=self.w
        self.assertFalse(w.activation_ready())
        self.assertFalse(w.confirm_update_button.isEnabled())
        self.assertFalse(w.plan_update_button.isEnabled())
        w.plan("activate")
        w.confirm_plan("activate")
        w.connection_factory.assert_not_called()

    def test_404_after_success_clears_receipts_and_blocks_ssh(self):
        w=self.w
        self.click(fixture())
        self.assertTrue(w.stage_button.isEnabled())
        w.last_plan=({"mode":"activate","tag":TAG,"valid_until":time.time()+10},("", "22"))
        w.update_checks.update({"Подключение":"PASS","Копия и восстановление":"PASS"})
        self.click({RELEASE:urllib.error.HTTPError(RELEASE,404,"",None,None)})
        self.assertEqual(w.update_checks["Подключение"],"PASS")
        self.assertEqual(w.update_checks["GitHub Release"],"FAIL")
        self.assertEqual(w.update_checks["SHA-256"],SKIPPED)
        self.assertIn(TAG,w.release_notes.toPlainText())
        self.assertIn("GITHUB_HTTP_404",w.release_notes.toPlainText())
        self.assertIsNone(w.last_plan)
        self.assertFalse(w.stage_button.isEnabled())
        w.stage()
        self.blocked()

    def test_bad_checksum_or_missing_manifest_blocks_plan_and_stage(self):
        bad=fixture()
        bad[RELEASE]["assets"].pop()
        for data,status in ((bad,SKIPPED),(fixture(inner_ok=False),"FAIL"),(fixture("4.1.0-rc.13.1"),"PASS")):
            self.click(data)
            self.assertEqual(self.w.update_checks["SHA-256"],status)
            self.assertEqual(self.w.update_checks["Пакет Ubuntu"],"FAIL")
            self.assertFalse(self.w.stage_button.isEnabled())
            self.w.stage()
            self.blocked()

    def test_stage_must_confirm_same_release_and_both_hashes(self):
        w=self.w
        self.click(fixture())
        proof=w.verified_release
        from scripts.manager_helper import RC13_STAGING_CHECKS
        receipt=dict(tag=TAG,checks=sorted(RC13_STAGING_CHECKS),staging="PASS",schema=19,sha256=proof.inner,release_sha256=proof.outer)
        for field in ("sha256","release_sha256","tag","schema","staging","checks"):
            with patch.object(w,"request",side_effect=lambda op,name,done,**kw:done(receipt|{field:None})):
                w.stage()
            self.assertEqual(w.update_checks["Staging"],"FAIL")
            self.blocked()
        with patch.object(w,"request",side_effect=lambda op,name,done,**kw:done(receipt)):
            w.stage()
        self.assertTrue(w.stage_ready())
        self.assertTrue(w.plan_update_button.isEnabled())
        self.assertFalse(w.activation_ready())
        w.tag.setText("v4.2.0-rc.13.2")
        self.assertFalse(w.stage_button.isEnabled())
        self.blocked()
