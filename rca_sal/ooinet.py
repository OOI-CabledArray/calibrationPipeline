"""ooinet m2m asynchronous requests."""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

M2M = "https://ooinet.oceanobservatories.org/api/m2m/12576/sensor/inv"
THREDDS_HOST = "https://opendap.oceanobservatories.org"


class OoinetError(RuntimeError):
    pass


def _auth_header() -> dict:
    u, t = os.environ.get("OOI_API_USERNAME"), os.environ.get("OOI_API_TOKEN")
    if not (u and t):
        raise OoinetError("OOI_API_USERNAME / OOI_API_TOKEN are not set in the environment")
    return {"Authorization": "Basic " + base64.b64encode(f"{u}:{t}".encode()).decode()}


def _get(url: str, auth: bool = False, timeout: float = 60) -> bytes:
    req = urllib.request.Request(url, headers=_auth_header() if auth else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _get_or_none(url: str, what: str, **kw) -> bytes | None:
    """url body, none on 404."""
    try:
        return _get(url, **kw)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise OoinetError(f"{what} failed: HTTP {e.code}") from None


def _metadata(ref_des: str, what: str) -> list:
    """inventory metadata of an instrument."""
    return json.loads(_get_or_none(f"{M2M}/{ref_des.replace('-', '/', 2)}/metadata/{what}", "OOINet inventory query", auth=True) or "[]")


def stream_times(ref_des: str) -> list[dict]:
    """streams with method and count."""
    return _metadata(ref_des, "times")


def stream_parameters(ref_des: str) -> dict[str, list[str]]:
    """parameter names per stream."""
    out: dict[str, list[str]] = {}
    for p in _metadata(ref_des, "parameters"):
        out.setdefault(p["stream"], []).append(p["particleKey"])
    return out


def submit(ref_des: str, method: str, stream: str, begin: str, end: str) -> dict:
    """submit an async netcdf request."""
    url = (f"{M2M}/{ref_des.replace('-', '/', 2)}/{method}/{stream}?beginDT={begin}&endDT={end}"
           "&format=application/netcdf&include_provenance=true&include_annotations=true")
    try:
        return json.loads(_get(url, auth=True))
    except urllib.error.HTTPError as e:
        raise OoinetError(f"OOINet request failed: HTTP {e.code}") from None


def status_once(async_url: str) -> dict | None:
    """status.json if produced, else none."""
    return json.loads(_get_or_none(async_url.rstrip("/") + "/status.json", "status check") or "null")


def final_once(async_url: str) -> bool:
    """true once status.txt says complete."""
    return (_get_or_none(async_url.rstrip("/") + "/status.txt", "status check") or b"").strip().lower() == b"complete"


def _finished(status: dict | None) -> bool:
    vals = list((status or {}).values())
    return bool(vals) and all(v == "complete" or isinstance(v, dict) for v in vals)


def wait_complete(async_url: str, poll_s: float = 20, timeout_s: float = 3600) -> dict:
    """poll until every sub-request completes."""
    t0 = time.time()
    while True:
        status = status_once(async_url)
        if _finished(status) and final_once(async_url):
            return status
        if time.time() - t0 >= timeout_s:
            raise OoinetError("OOINet has not completed the request yet")
        time.sleep(min(poll_s, max(timeout_s - (time.time() - t0), 0)))


def async_user(response: dict) -> str:
    """account folder of a request."""
    m = re.search(r"/async_results/([^/]+)/", response["allURLs"][1])
    if not m:
        raise OoinetError("cannot find the async-results account folder in the OOINet response")
    return m.group(1)


def request_urls(ref_des: str, method: str, stream: str, stamp: str, user: str) -> list[str]:
    """urls of an earlier request."""
    name = f"{stamp}-{ref_des}-{method}-{stream}"
    return [f"{THREDDS_HOST}/thredds/catalog/ooi/{user}/{name}/catalog.html",
            f"https://downloads.oceanobservatories.org/async_results/{user}/{name}"]


def _thredds_files(catalog_url: str) -> list[str]:
    root = ET.fromstring(_get(catalog_url.replace("catalog.html", "catalog.xml")))
    tag = "{http://www.unidata.ucar.edu/namespaces/thredds/InvCatalog/v1.0}dataset"
    return [d.attrib["urlPath"] for d in root.iter(tag) if "urlPath" in d.attrib]


def without_annotators(data: bytes) -> bytes:
    """annotations json minus annotator e-mail field."""
    d = json.loads(data)
    for a in d.get("annotations", []) if isinstance(d, dict) else d:
        a.pop("source", None)
    return (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode("utf8")


def download(response: dict, out_root: str | Path, stamp: str, wait_timeout_s: float = 3600) -> Path:
    """wait, then save every file."""
    thredds_cat, async_url = response["allURLs"][0], response["allURLs"][1]
    status = wait_complete(async_url, timeout_s=wait_timeout_s)
    out = Path(out_root) / stamp
    out.mkdir(parents=True, exist_ok=False)
    (out / "status.json").write_text(json.dumps(status, indent=2), encoding="utf8")
    for url_path in _thredds_files(thredds_cat):
        name = url_path.rsplit("/", 1)[-1]
        if re.search(r"\.(nc|json)$", name) and name != "status.json":
            data = _get(f"{THREDDS_HOST}/thredds/fileServer/{url_path}", timeout=600)
            (out / name).write_bytes(without_annotators(data) if name.endswith("_annotations.json") else data)
    return out


def fetch(ref_des: str, method: str, stream: str, begin: str, end: str, out_root: str | Path, wait_timeout_s: float) -> tuple[str, Path] | None:
    """submit, wait and save one request."""
    try:
        resp = submit(ref_des, method, stream, begin, end)
    except OoinetError as e:
        if "HTTP 404" not in str(e):
            raise
        print(f"{ref_des} {begin} .. {end}: no data (HTTP 404)", flush=True)
        return None
    stamp = re.search(r"/(\d{8}T\d{9}Z)-", resp["allURLs"][1]).group(1)
    print(f"{ref_des} {begin} .. {end}: request {stamp}", flush=True)
    return stamp, download(resp, out_root, stamp, wait_timeout_s=wait_timeout_s)
