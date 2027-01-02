"""Check local release assets with the desktop and SSH parsers, without publishing."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from majestic.manager_release import API, verify_release
from scripts.manager_helper import Manager, REPO, ZIP_PACKAGE, ZIP_SUMS, WINDOWS_ZIP


def check(folder, tag, commit):
    prefix = f"https://github.com/{REPO}/releases/download/{tag}/"
    # Only the HTTP envelope is simulated. Sizes, hashes and both archives are real.
    assets = []
    for name in (ZIP_PACKAGE, WINDOWS_ZIP, ZIP_SUMS):
        path = folder/name
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream,"sha256").hexdigest()
        assets.append(dict(name=name, size=path.stat().st_size, state="uploaded",
                           browser_download_url=prefix+name, digest="sha256:"+digest))
    responses = {
        f"{API}/releases/tags/{tag}": dict(tag_name=tag,draft=False,published_at="local fixture",assets=assets),
        f"{API}/git/ref/tags/{tag}": dict(ref=f"refs/tags/{tag}",object=dict(type="commit",sha=commit)),
    }

    def read(url, limit):
        if url in responses:
            return json.dumps(responses[url]).encode()
        if url not in (prefix+ZIP_PACKAGE,prefix+ZIP_SUMS):
            raise RuntimeError("Unexpected download")
        data = (folder/url.split("/")[-1]).read_bytes()
        if len(data)>limit:
            raise RuntimeError("Asset too large")
        return data

    with TemporaryDirectory() as tmp, patch.object(Manager,"public",staticmethod(read)):
        desktop = verify_release(tag)
        helper = Manager(config=Path(tmp),workspace=Path(tmp))
        metadata = helper.release(tag)
        _, inner = helper.verified_package(metadata)
        if desktop.missing or desktop.inner != inner or desktop.outer != metadata["sha256"]:
            raise RuntimeError("Desktop and SSH checks disagree")
        print(json.dumps(dict(source="local fixture",tag=tag,zip=desktop.outer,tar=inner)))


if __name__=="__main__":
    check(Path.cwd(),sys.argv[1],sys.argv[2])
