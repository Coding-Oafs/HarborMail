"""Windows user-scoped data protection; no plaintext credential fallback."""
import ctypes
from ctypes import wintypes
import json
import os
import threading
from pathlib import Path


class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def protect(data: bytes, decrypt=False) -> bytes:
    if os.name != 'nt':
        raise RuntimeError('Harbor Mail requires Windows data protection (DPAPI).')
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    dst = Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    # CRYPTPROTECT_UI_FORBIDDEN; user scope is the default.
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise OSError('Windows could not unlock/protect the mail vault.')
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(dst.pbData, ctypes.c_void_p))


class Vault:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / 'vault.dpapi'
        self.lock = threading.RLock()
        if self.path.exists():
            self.data = json.loads(protect(self.path.read_bytes(), True))
        else:
            self.data = {'accounts': {}, 'cache': {}, 'demo': False}

    def save(self):
        with self.lock:
            encoded = json.dumps(self.data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            encrypted = protect(encoded)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_bytes(encrypted)
            os.replace(tmp, self.path)
