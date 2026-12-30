"""Isolated CI only: exercise the real OpenSSH path against an ephemeral local fixture."""
from pathlib import Path
import http.server
import json
import os
import ssl
import sys
import threading

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from majestic.maintenance import Admin, EXPECTED, plan


class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        assert self.path=="/v1/probe"
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"d":{"version":"4.1.0-rc.13","protocol":1}}).encode())


def lab():
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted":
        raise RuntimeError("Disposable GitHub-hosted VM required")
    root = Path(os.environ["RUNNER_TEMP"])/"manager-lab"
    server = http.server.HTTPServer(("127.0.0.1",8443),Health)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(root/"tls.crt",root/"tls.key")
    server.socket = context.wrap_socket(server.socket,server_side=True)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    client = Admin("root@127.0.0.1",22222,root/"id")
    client.command[1:1] = ["-F","/dev/null","-o","UserKnownHostsFile="+str(root/"known_hosts")]
    tag = "v4.1.0-rc.13.1"
    data = client.call("inspect",tag)
    assert tag not in data["tags"] and data["api"]
    old,new = plan(data)
    assert new == EXPECTED
    result = client.call("install",tag,old,new)
    assert result.get("installed")==new, result
    after = client.call("inspect",tag)
    assert after["order"] and tag in after["tags"] and after["api"]
    assert plan(after,True)==(new,old)
    assert client.call("rollback",tag,new,old).get("installed")==old
    restored = client.call("inspect",tag)
    assert restored["helper"]["sha"]==old and tag not in restored["tags"]
    print("::notice::Loopback SSH: RC13 rejected patch, atomic install accepted RC13.1, rollback restored original hash.")


if __name__=="__main__":
    lab()
