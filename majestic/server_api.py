"""Explicit wire contract for the owner-only server API."""
from urllib.parse import urlsplit
import base64
import http.client
import json
import socket
import sqlite3
import ssl
import threading
import time

VERSION = "4.2.0-rc.13.2"
PROTOCOL = 1
CAPABILITIES = ("rc12-publications","rc12-ranks","rc12-personnel","rc12-hub","rc13-leave","rc13-voice","rc13-panels","rc13-journal","v42-checked-writes","v42-ledger-filter","v42-member-notes","v42-own-leave","v42-identity","v42-automation","v42-sections","v42-inbox")

READS = frozenset("""people_config combined_log_routes analytics directory event event_cards event_detail event_scope family_history finance_defaults
finance_events finance_history finance_overview family_rating legacy_finance_file settlement_events settlement_players settlement guild_enabled guild_ids guild_info lineup owner_id personal_paid payout_candidates recruitment_report
recruitment_row recruitment_rows registration report settings templates activity_by_actor audit_details attendance_summary statistics_period statistics_periods capt_detail capt_day capt_finish_preview capt_preview capt_sheet capt_blocking_sheets capt_statistics capt_rate_preview payout_preview payout_record payout_history""".split())
ACTIONS = frozenset("""desktop_inbox desktop_member_note desktop_work_journal desktop_custom_panels desktop_voice_audit desktop_leave_policy desktop_publish_leave desktop_leave_rows desktop_own_leave desktop_leave_action rc12_rank_catalog rc12_rank_save rc12_rank_resume rc12_personnel rc12_publication_targets rc12_publication rc12_hub_preview personnel_settings combined_logs personnel_baseline add_late_member archive_test_rows attendance_admin change_caller change_family_roles check_log_routes check_routes check_service
configure_service desktop_finance_cleanup delete_guild_history desktop_action desktop_bonus desktop_event diagnose_discord edit_family_identity edit_recruitment_identity edit_recruitment_static
export_contract inventory invitation manage_trash publish_control publish_service refresh_members review_recruitment
publish_statistics publish_family_hub statistics_reset reset_statistics_period desktop_settlement desktop_payout desktop_capt desktop_capt_sheet save_capt_settings save_rank_priorities save_log_routes save_routes service_roles set_system_owner test_embed toggle_guild update_bot_identity""".split()) - {
    "delete_guild_history",
}
WRITES = frozenset({"edit_template", "update_settings", "save_automation"})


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


class TransportError(ValueError):
    """The API could not be reached or authenticated."""

    def __init__(self, message, *, status=None):
        super().__init__(message)
        self.status = status


class TimedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port, *, loopback, context):
        super().__init__(host, port, context=context)
        self.connect_host = "127.0.0.1" if loopback else host
        self.timings = {}

    def connect(self):
        started = time.perf_counter()
        candidates = socket.getaddrinfo(self.connect_host, self.port, type=socket.SOCK_STREAM)
        resolved = time.perf_counter()
        error = OSError("TCP unavailable")
        for family, kind, protocol, _, address in candidates:
            stream = socket.socket(family, kind, protocol)
            try:
                remaining = self.timeout - (time.perf_counter()-started)
                if remaining <= 0:
                    raise TimeoutError()
                stream.settimeout(remaining)
                stream.connect(address)
                connected = time.perf_counter()
                stream.settimeout(max(.01,self.timeout-(connected-started)))
                self.sock = self._context.wrap_socket(stream, server_hostname=self.host)
            except ssl.SSLError:
                stream.close()
                raise
            except OSError as exc:
                stream.close()
                error = exc
            else:
                self.timings.update(dns=(resolved-started)*1000, tcp=(connected-resolved)*1000,
                                    tls=(time.perf_counter()-connected)*1000)
                return
        raise error


class ServerConnection:
    def __init__(self,address,key,*,loopback=False):
        parts=urlsplit(address.strip())
        if (parts.scheme!="https" or not parts.hostname or parts.username or parts.password or
                parts.path not in ("","/") or parts.query or parts.fragment):
            raise ValueError("Введите адрес HTTPS сервера без пути и учётных данных.")
        self.address=address.strip().rstrip("/")
        self.host,self.port=parts.hostname,parts.port or 443
        self.loopback=loopback
        self.key=key
        self._context=None
        self._pool=[]
        self._lock=threading.Lock()

    def _acquire(self,fresh):
        with self._lock:
            if self._context is None:
                self._context=ssl.create_default_context()
            if self._pool and not fresh:
                return self._pool.pop()
            return TimedHTTPS(self.host,self.port,loopback=self.loopback,context=self._context)

    def _request(self,endpoint,payload,timeout,*,fresh=False,retry=False):
        started=time.perf_counter()
        body=json.dumps(pack(payload),ensure_ascii=False).encode() if payload is not None else None
        headers={"Authorization":"Bearer "+self.key,"Content-Type":"application/json","X-Cramer-Version":VERSION}
        for attempt in range(2 if retry else 1):
            peer=self._acquire(fresh)
            peer.timings={}
            peer.timeout=max(.05,timeout-(time.perf_counter()-started))
            if peer.sock:
                peer.sock.settimeout(peer.timeout)
            reusable=False
            try:
                peer.request("GET" if body is None else "POST","/v1/"+endpoint,body,headers)
                response=peer.getresponse()
                # HTTP headers have arrived. The body is measured separately in total.
                headers_at=time.perf_counter()
                content=response.read(32*1024*1024+1)
                if len(content)>32*1024*1024:
                    raise TransportError("Ответ API слишком велик.")
                reusable=peer.sock is not None and not response.will_close and not fresh
                if response.status==401:
                    raise TransportError("Сервер отклонил ключ владельца.")
                if response.status==409:
                    raise ValueError(unpack(json.loads(content))["error"])
                if response.status!=200:
                    raise TransportError(f"Сервер вернул HTTP {response.status}.", status=response.status)
                timings=peer.timings|{"ttfb":(headers_at-started)*1000,"total":(time.perf_counter()-started)*1000}
                server=response.getheader("Server-Timing","")
                if server.startswith("cramer;dur="):
                    try:
                        timings["server"]=float(server.removeprefix("cramer;dur="))
                    except ValueError:
                        pass
                return unpack(json.loads(content)),timings
            except (OSError,http.client.HTTPException) as error:
                if isinstance(error,ssl.SSLError) or not retry or attempt or time.perf_counter()-started>=timeout:
                    raise TransportError("Не удалось подключиться к серверу по HTTPS.") from None
            finally:
                with self._lock:
                    if reusable and len(self._pool)<4:
                        self._pool.append(peer)
                    else:
                        peer.close()

    def request(self,endpoint,payload=None,*,timeout=8):
        return self._request(endpoint,payload,timeout,retry=payload is None)[0]

    def health(self):
        result=self.request("health")
        if result["protocol"]!=PROTOCOL:
            raise ValueError("Версии клиента и API несовместимы.")
        return result

    def probe(self,*,fresh=False):
        return self._request("probe",None,4,fresh=fresh,retry=not fresh)

    def call(self,kind,method,*args,**kwargs):
        return self._request("rpc",[PROTOCOL,kind,method,args,kwargs],4 if kind=="read" else 35,
                             retry=kind=="read")[0]
