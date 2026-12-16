"""Measurements keep network, HTTPS request and Gateway timing separate."""
import math
import platform
import re
import socket
import subprocess
import time
from statistics import median

from .manager_protocol import silent_process_options


def network_sample(host,port):
    if not host or host.startswith("-"):
        return {}
    windows=platform.system()=="Windows"
    try:
        command=["ping","-n","1","-w","1200",host] if windows else ["ping","-n","-c","1","-W","1",host]
        result=subprocess.run(command,capture_output=True,timeout=2,check=False,**silent_process_options())
        output=result.stdout
        value=re.search(rb"(?:time|tiempo|temps|\xa2\xe0\xa5\xac\xef)[=<]\s*(\d+(?:[.,]\d+)?)\s*ms",
                        output,re.I) or re.search(rb"[=<]\s*(\d+(?:[.,]\d+)?)\s*(?:ms|\xac\xe1)",output,re.I)
        if result.returncode==0 and value:
            return {"icmp":float(value[1].replace(b",",b".")),"icmp_attempt":True}
        attempted=result.returncode==1 and (not windows or bool(output))
    except (OSError,subprocess.TimeoutExpired):
        attempted=False
    try:
        started=time.perf_counter()
        with socket.create_connection((host,port),timeout=1.5):
            elapsed=(time.perf_counter()-started)*1000
        return {"network_tcp":elapsed,"icmp_attempt":attempted}
    except OSError:
        return {"icmp_attempt":attempted}


def summary(samples):
    values=sorted(samples)
    if not values:
        return None
    return {"count":len(values),"min":round(values[0],2),"median":round(median(values),2),
            "p95":round(values[math.ceil(.95*len(values))-1],2),"max":round(values[-1],2)}


def diagnose(connection,network_host,network_port,*,count=15,cancel=lambda:False):
    count=min(20,max(10,count))
    rows=[]
    errors=0
    for _ in range(count):
        if cancel():
            break
        row=network_sample(network_host,network_port)
        try:
            status,times=connection.probe(fresh=True)
            row.update(times)
            if status["gateway_ms"] is not None:
                row["gateway"]=status["gateway_ms"]
        except ValueError:
            errors+=1
        rows.append(row)
    names=("icmp","network_tcp","dns","tcp","tls","ttfb","total","server","gateway")
    attempts=sum(bool(row.get("icmp_attempt")) for row in rows)
    return {"samples":len(rows),"https_errors":errors,"measurements":{
        name:summary([row[name] for row in rows if name in row]) for name in names},
        "icmp_loss_pct":round(100*(1-sum("icmp" in row for row in rows)/attempts),2) if attempts else None}
