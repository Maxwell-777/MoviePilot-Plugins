"""Use the host's p115client without updating its shared dependencies."""

from time import monotonic, sleep

from p115client import P115Client, check_response
from p115client.tool.attr import normalize_attr


class Api115:
    def __init__(self, cookie, delay=2):
        self.client = P115Client(cookie, console_qrcode=False)
        self.delay = max(2.0, float(delay))
        self.next_request = 0.0

    def _request(self, method, *args, **kwargs):
        wait = self.next_request - monotonic()
        if wait > 0:
            sleep(wait)
        try:
            return check_response(method(*args, timeout=20, **kwargs))
        finally:
            self.next_request = monotonic() + self.delay

    def directory_id(self, value):
        value = str(value or "").strip()
        if value.isascii() and value.isdecimal() and int(value) > 0:
            return str(int(value))
        path = "/" + value.strip("/")
        if not value or any(part in {"", ".", ".."} for part in path[1:].split("/")):
            raise ValueError("需要文件夹 CID 或网盘路径")
        response = self._request(self.client.fs_dir_getid, path)
        cid = str(response.get("id", ""))
        if not cid.isascii() or not cid.isdecimal() or int(cid) <= 0:
            raise ValueError("未找到指定文件夹")
        return str(int(cid))

    def list(self, cid):
        cid = int(cid)
        result = []
        seen = set()
        expected = None
        while True:
            page = self._request(
                self.client.fs_files,
                {"cid": cid, "offset": len(result), "limit": 1000, "cur": 1,
                 "show_dir": 1, "fc_mix": 1, "o": "file_name", "asc": 1,
                 "record_open_time": 0},
            )
            count = int(page["count"])
            rows = page["data"]
            path = page.get("path") or []
            returned_cid = page.get("cid")
            if returned_cid is None and path:
                returned_cid = path[-1]["cid"]
            if (
                returned_cid is None or int(returned_cid) != cid
                or not isinstance(rows, list) or count < 0
                or int(page["offset"]) != len(result)
                or (expected is not None and count != expected)
                or len(result) + len(rows) > count
                or (not rows and len(result) < count)
            ):
                raise RuntimeError("目录身份或分页异常")
            expected = count
            for raw in rows:
                attr = normalize_attr(raw)
                item_id = str(attr["id"])
                if item_id in seen or int(attr["parent_id"]) != cid:
                    raise RuntimeError("目录条目重复或不属于请求目录")
                seen.add(item_id)
                result.append({
                    "id": item_id, "name": str(attr["name"]),
                    "is_dir": bool(attr["is_dir"]), "size": int(attr["size"]),
                })
            if len(result) == count:
                return result

    def mkdir(self, parent, name):
        response = self._request(self.client.fs_mkdir, {"pid": int(parent), "cname": name})
        cid = response.get("cid") or response.get("file_id")
        if not cid:
            raise RuntimeError("创建目录响应无 CID")
        return cid

    def move(self, fid, cid):
        self._request(self.client.fs_move, int(fid), pid=int(cid))

    def rename(self, fid, name):
        self._request(self.client.fs_rename, (int(fid), name))
