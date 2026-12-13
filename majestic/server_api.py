"""Explicit wire contract for the owner-only server API."""
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
import http.client
import ssl
import base64
import json
import sqlite3

VERSION = "4.0.0-rc.6"
PROTOCOL = 1

READS = frozenset("""analytics directory event event_cards event_detail event_scope family_history finance_defaults
finance_events guild_enabled guild_ids guild_info lineup owner_id payout_candidates recruitment_report
recruitment_row recruitment_rows registration report settings templates activity_by_actor audit_details attendance_summary capt_detail capt_day capt_preview capt_sheet capt_blocking_sheets capt_statistics capt_rate_preview payout_preview payout_record payout_history""".split())
ACTIONS = frozenset("""add_late_member attendance_admin change_caller change_family_roles check_routes check_service
configure_service delete_guild_history desktop_action desktop_bonus desktop_event diagnose_discord edit_family_identity
export_contract inventory invitation manage_trash publish_control publish_service refresh_members review_recruitment
desktop_payout desktop_capt desktop_capt_sheet save_capt_settings save_rank_priorities save_routes service_roles set_system_owner test_embed toggle_guild update_bot_identity""".split()) - {
    "delete_guild_history",
}
WRITES = frozenset({"edit_template", "update_settings"})


def pack(value):
    if isinstance(value, bytes):
        return {"b": base64.b64encode(value).decode("ascii")}
    if isinstance(value, (sqlite3.Row, dict)):
        return {"d": [[pack(key), pack(value[key])] for key in value.keys()]}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [pack(item) for item in value]
    return value


def unpack(value):
    if isinstance(value, list):
        return [unpack(item) for item in value]
    if isinstance(value, dict):
        if "b" in value:
            return base64.b64decode(value["b"], validate=True)
        if set(value) == {"d"}:
            return {unpack(key): unpack(item) for key, item in value["d"]}
        raise ValueError("Неверный формат объекта.")
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TransportError(ValueError):
    """The API could not be reached or authenticated."""


class LoopbackHTTPS(HTTPSHandler):
    def https_open(self, request):
        class Connection(http.client.HTTPSConnection):
            def __init__(self, host, **kwargs):
                super().__init__(host, **kwargs)
                connect = self._create_connection
                self._create_connection = lambda address, *options: connect(("127.0.0.1",address[1]),*options)
        return self.do_open(Connection, request, context=ssl.create_default_context())


class ServerConnection:
    def __init__(self, address, key, *, loopback=False):
        parts = urlsplit(address.strip())
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password or
                parts.path not in ("", "/") or parts.query or parts.fragment):
            raise ValueError("Введите адрес HTTPS сервера без пути и учётных данных.")
        self.address = address.strip().rstrip("/")
        self.key = key
        self.opener = (build_opener(ProxyHandler({}),LoopbackHTTPS(),NoRedirect())
                       if loopback else build_opener(NoRedirect()))

    def request(self, endpoint, payload=None, *, timeout=8):
        body = json.dumps(pack(payload), ensure_ascii=False).encode() if payload is not None else None
        request = Request(self.address + "/v1/" + endpoint, data=body,
                          headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=timeout) as response:
                return unpack(json.load(response))
        except HTTPError as error:
            if error.code == 401:
                raise TransportError("Сервер отклонил ключ владельца.") from None
            if error.code == 409:
                data = unpack(json.load(error))
                raise ValueError(data["error"]) from None
            raise TransportError(f"Сервер вернул HTTP {error.code}.") from None
        except OSError:
            raise TransportError("Не удалось подключиться к серверу по HTTPS.") from None

    def health(self):
        result = self.request("health")
        if result["protocol"] != PROTOCOL:
            raise ValueError("Версии клиента и API несовместимы.")
        return result

    def call(self, kind, method, *args, **kwargs):
        return self.request("rpc", [PROTOCOL, kind, method, args, kwargs], timeout=4 if kind == "read" else 35)
