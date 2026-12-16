"""RinNET 用户绑定的本地持久化存储。"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from threading import RLock


class RinBindStore:
    # 同进程多个实例也不能并发执行读-改-写。
    _lock = RLock()

    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "rinnet_binds.json"

    @staticmethod
    def normalize_card_id(raw: str) -> str:
        text = str(raw).strip()
        value = re.sub(r"[\s-]", "", text)
        if text.startswith("-") or not re.fullmatch(r"[0-9]{1,20}", value) or not value.strip("0"):
            raise ValueError("卡号格式无效，请输入 1 至 20 位非全零的数字卡号或 ExtId")
        if len(value) <= 10 and int(value) > 0xFFFFFFFF:
            raise ValueError("卡号格式无效：RinNET ExtId 必须为有效的 32 位正整数")
        return value

    def _load(self) -> dict:
        try:
            with self.path.open(encoding="utf-8") as fp:
                return json.load(fp)
        except FileNotFoundError:
            return {}

    def _save(self, records: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=".rinnet_binds-",
                                             suffix=".tmp", mode="w", encoding="utf-8", delete=False) as fp:
                tmp = Path(fp.name)
                json.dump(records, fp, ensure_ascii=False, indent=2)
            tmp.replace(self.path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)

    def _update(self, user_id: str, **fields) -> dict:
        with self._lock:
            records = self._load()
            record = records.setdefault(str(user_id), {})
            record.update(fields)
            self._save(records)
            return record

    def bind(self, user_id: str, card_id: str, ext_id: str = "") -> dict:
        return self._update(user_id, card_id=self.normalize_card_id(card_id),
                            ext_id=self.normalize_card_id(ext_id) if ext_id else "")

    def set_user_tokens(self, user_id: str, access_token: str, refresh_token: str = "") -> dict:
        return self._update(user_id, access_token=access_token or "", refresh_token=refresh_token or "")

    def get(self, user_id: str) -> dict | None:
        with self._lock:
            return self._load().get(str(user_id))

    def get_card_id(self, user_id: str) -> str:
        return (self.get(user_id) or {}).get("card_id", "")

    def unbind(self, user_id: str) -> bool:
        with self._lock:
            records = self._load()
            if str(user_id) not in records:
                return False
            del records[str(user_id)]
            self._save(records)
            return True
