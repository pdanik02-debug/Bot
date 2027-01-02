"""Read-only desktop validation using the same package verifier as the pinned SSH helper."""
import ast
from dataclasses import dataclass
from io import BytesIO
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import urllib.error

from scripts.manager_helper import (KnownError, Manager, PACKAGE, REPO, SUMS, ZIP_SUMS,
                                    ZIP_PACKAGE, WINDOWS_ZIP, staging_files, version_key,
                                    RC13_STAGING_CHECKS, RC13_STAGING_FILES)


API = f"https://api.github.com/repos/{REPO}"
SKIPPED = "Не проверено"


@dataclass(frozen=True)
class VerifiedRelease:
    tag: str
    outer: str
    inner: str
    metadata: dict
    missing: tuple

    def matches_stage(self, reply):
        return (not self.missing and isinstance(reply, dict) and reply.get("tag") == self.tag
                and reply.get("staging") == "PASS" and type(reply.get("schema")) is int
                and reply["schema"] > 0
                and (staging_files(self.tag) != RC13_STAGING_FILES or
                     (reply["schema"] == 19 and reply.get("checks") == sorted(RC13_STAGING_CHECKS)))
                and reply.get("sha256") == self.inner and reply.get("release_sha256") == self.outer)


class ReleaseFailure(KnownError):
    def __init__(self, detail, *, published=False, checksum=SKIPPED):
        super().__init__(detail)
        self.published = published
        self.checksum = checksum


def _object(raw):
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise KnownError("GITHUB_RESPONSE: GitHub вернул некорректный JSON.") from exc
    if not isinstance(body, dict):
        raise KnownError("GITHUB_RESPONSE: неверный формат ответа GitHub.")
    return body


class _DesktopVerifier(Manager):
    """Validate the release envelope before the helper consumes its manifest and assets."""

    def inspect(self, tag):
        self.published = self.hash_ok = False
        self.tag = tag
        self.expected = {}
        metadata = self.release(tag)
        package, inner = self.verified_package(metadata)
        self.hash_ok = True
        missing = _inspect_tar(package, tag)
        return VerifiedRelease(tag, metadata["sha256"], inner, metadata, missing)

    def public(self, url, limit):
        raw = super().public(url, limit)
        if url == f"{API}/releases/tags/{self.tag}":
            info = _object(raw)
            if (info.get("tag_name") != self.tag or info.get("draft") is not False
                    or not isinstance(info.get("published_at"), str) or not info["published_at"]):
                raise KnownError("RELEASE_INVALID: не подтверждён опубликованный релиз с указанным тегом.")
            try:
                ref = _object(super().public(f"{API}/git/ref/tags/{self.tag}", 32768))
            except urllib.error.HTTPError as exc:
                raise KnownError(f"GITHUB_REF_HTTP_{exc.code}: GitHub не подтвердил Git-тег {self.tag}.") from None
            target = ref.get("object")
            if (ref.get("ref") != "refs/tags/" + self.tag or not isinstance(target, dict)
                    or target.get("type") not in ("commit", "tag")
                    or not isinstance(target.get("sha"), str) or not re.fullmatch("[0-9a-f]{40}", target["sha"])):
                raise KnownError("GITHUB_REF_INVALID: не удалось подтвердить точный Git-тег.")
            self.published = True
            assets = info.get("assets")
            if not isinstance(assets, list):
                raise KnownError("ASSET_INVALID: отсутствует список файлов релиза.")
            for item in assets:
                if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                        or not item["name"] or item["name"] in self.expected
                        or type(item.get("size")) is not int or item["size"] < 0):
                    raise KnownError("ASSET_INVALID: неверные данные или повторяющееся имя файла.")
                self.expected[item["name"]] = item
            required = (PACKAGE, SUMS) if PACKAGE in self.expected else (ZIP_PACKAGE, ZIP_SUMS, WINDOWS_ZIP)
            for name in required:
                asset = self.expected.get(name)
                if not asset or asset.get("state") != "uploaded" or not asset["size"]:
                    raise KnownError(f"ASSET_MISSING: в релизе нет готового файла {name}.")
        else:
            name = url.rsplit("/", 1)[-1]
            if name in (SUMS, ZIP_SUMS):
                item = self.expected[name]
                if len(raw) != item["size"]:
                    raise KnownError(f"MANIFEST_SIZE: получен неполный файл {name}.")
                if item.get("digest") is not None and item["digest"] != "sha256:" + hashlib.sha256(raw).hexdigest():
                    raise KnownError(f"SHA_METADATA: сумма {name} не совпала с метаданными GitHub.")
        return raw


def _inspect_tar(package, tag):
    # Never execute code from a downloaded archive during the desktop check.
    try:
        with tarfile.open(fileobj=BytesIO(package), mode="r:gz") as archive:
            files = {}
            seen = set()
            size = 0
            for item in archive:
                path = PurePosixPath(item.name)
                size += item.size
                if (not path.parts or path.is_absolute() or ".." in path.parts or path in seen
                        or len(seen) >= 5000 or size > 128 * 1024**2
                        or path.parts[0] not in ("majestic", "deploy", "docs", "scripts")
                        or not (item.isfile() or item.isdir())):
                    raise KnownError("TAR_INVALID: недопустимый путь, тип или размер файла Ubuntu.")
                seen.add(path)
                if item.isfile():
                    files[str(path)] = item
            missing = tuple(name for name in staging_files(tag) if name not in files)
            if version_key(tag) >= version_key("v4.2.0-beta.0"):
                source = files.get("majestic/server_api.py")
                if not source or source.size > 1024**2:
                    raise KnownError("PACKAGE_VERSION: версия сервера не подтверждена.")
                with archive.extractfile(source) as stream:
                    tree = ast.parse(stream.read())
                versions = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
                            and isinstance(node.value, ast.Constant)
                            and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets)]
                if versions != [tag[1:]]:
                    raise KnownError(f"PACKAGE_VERSION: версия сервера в архиве не соответствует {tag}.")
            return missing
    except KnownError:
        raise
    except (tarfile.TarError, OSError, EOFError, SyntaxError, ValueError) as exc:
        raise KnownError("TAR_INVALID: не удалось прочитать пакет Ubuntu.") from exc


def verify_release(tag):
    with TemporaryDirectory() as folder:
        root = Path(folder)
        probe = _DesktopVerifier(config=root, workspace=root)
        try:
            return probe.inspect(tag)
        except (KnownError, subprocess.SubprocessError, OSError) as exc:
            message = str(exc) if isinstance(exc, KnownError) else "RELEASE_CHECK: не удалось проверить файлы релиза."
            code = message.partition(":")[0]
            if code == "GITHUB_HTTP_404" and not probe.published:
                message = (f"GITHUB_HTTP_404: опубликованный релиз {tag} не найден или недоступен. "
                           "Проверьте тег на странице GitHub Releases. Сборка Actions не является релизом.")
            checksum = "PASS" if probe.hash_ok else SKIPPED
            if code in ("SHA_MISMATCH", "SHA_INNER", "SHA_METADATA"):
                checksum = "FAIL"
            raise ReleaseFailure(message, published=probe.published, checksum=checksum) from exc
