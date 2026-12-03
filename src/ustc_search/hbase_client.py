"""Thin HBase REST (Stargate) client for batch writes, single gets, and multiget."""

from __future__ import annotations

import base64
from typing import Iterable
from urllib.parse import quote

import httpx

DEFAULT_HBASE_REST_URL = "http://127.0.0.1:18085"


def _b64_encode(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def _b64_decode(value: str) -> str:
    return base64.b64decode(value.encode("ascii")).decode("utf-8", errors="replace")


class HBaseRestClient:
    """HTTP/JSON wrapper around HBase Stargate REST API."""

    def __init__(self, base_url: str = DEFAULT_HBASE_REST_URL, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def health_check(self) -> bool:
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.get(f"{self.base_url}/version/cluster", headers={"Accept": "application/json"})
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def put_rows(
        self,
        table: str,
        rows: Iterable[tuple[str, dict[str, str]]],
        batch_size: int = 200,
    ) -> int:
        """Batch-write rows: [(row_key, {'cf:col': 'value', ...}), ...]."""
        row_list = list(rows)
        if not row_list:
            return 0

        written = 0
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        with httpx.Client(timeout=self.timeout) as client:
            for start in range(0, len(row_list), batch_size):
                chunk = row_list[start : start + batch_size]
                payload_rows = []
                for row_key, cols in chunk:
                    if not cols:
                        continue
                    cells = [
                        {"column": _b64_encode(col_name), "$": _b64_encode(str(val))}
                        for col_name, val in cols.items()
                    ]
                    payload_rows.append({"key": _b64_encode(row_key), "Cell": cells})

                if not payload_rows:
                    continue
                url = f"{self.base_url}/{quote(table, safe='')}/fakerow"
                last_err: Exception | None = None
                for attempt in range(2):
                    try:
                        resp = client.put(url, json={"Row": payload_rows}, headers=headers)
                        resp.raise_for_status()
                        last_err = None
                        break
                    except httpx.HTTPError as exc:
                        last_err = exc
                        if attempt == 0:
                            continue
                if last_err is not None:
                    raise last_err
                written += len(payload_rows)
        return written

    def get_row(self, table: str, row_key: str) -> dict[str, str] | None:
        """Fetch all columns of a single row; returns None if not found."""
        headers = {"Accept": "application/json"}
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.base_url}/{quote(table, safe='')}/{quote(row_key, safe='')}",
                headers=headers,
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json()
            rows = data.get("Row", [])
            if not rows:
                return None
            return self._decode_cells(rows[0].get("Cell", []))

    def multi_get(self, table: str, row_keys: list[str], chunk_size: int = 50) -> dict[str, dict[str, str]]:
        """Batch-fetch multiple rows via HBase REST multiget, with single-row fallback."""
        unique_keys = list(dict.fromkeys(k for k in row_keys if k))
        if not unique_keys:
            return {}

        results: dict[str, dict[str, str]] = {}
        headers = {"Accept": "application/json"}
        with httpx.Client(timeout=self.timeout) as client:
            for start in range(0, len(unique_keys), chunk_size):
                chunk = unique_keys[start : start + chunk_size]
                params = [("row", k) for k in chunk]
                resp = client.get(
                    f"{self.base_url}/{quote(table, safe='')}/multiget",
                    params=params,
                    headers=headers,
                )
                if resp.status_code == 200:
                    for row in resp.json().get("Row", []):
                        rk = _b64_decode(row["key"])
                        results[rk] = self._decode_cells(row.get("Cell", []))
                elif resp.status_code in (400, 404, 405, 501):
                    # Fallback if a specific HBase REST build rejects multiget query format
                    for k in chunk:
                        single = client.get(
                            f"{self.base_url}/{quote(table, safe='')}/{quote(k, safe='')}",
                            headers=headers,
                        )
                        if single.status_code == 200:
                            for row in single.json().get("Row", []):
                                rk = _b64_decode(row["key"])
                                results[rk] = self._decode_cells(row.get("Cell", []))
                else:
                    resp.raise_for_status()
        return results

    @staticmethod
    def _decode_cells(cells: list[dict]) -> dict[str, str]:
        decoded: dict[str, str] = {}
        for cell in cells:
            col = _b64_decode(cell["column"])
            val = _b64_decode(cell.get("$", ""))
            decoded[col] = val
        return decoded
