"""由 Windows 安全桌面验证一次当前账户。密码不转换成 Python 字符串，也不交给 Qt。"""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as w
from enum import Enum
import os


class AccountCheck(Enum):
    VERIFIED = "verified"
    CANCELLED = "cancelled"
    DENIED = "denied"
    UNAVAILABLE = "unavailable"


class _Info(ct.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hwndParent", w.HWND), ("message", w.LPCWSTR),
                ("caption", w.LPCWSTR), ("banner", w.HBITMAP)]


def _function(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = list(argtypes)
    return fn


class _System:
    def __init__(self):
        ui = ct.WinDLL("credui", use_last_error=True)
        security = ct.WinDLL("advapi32", use_last_error=True)
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        ole = ct.WinDLL("ole32", use_last_error=True)
        ptr, dword, pdword = ct.c_void_p, w.DWORD, ct.POINTER(w.DWORD)
        handle, phandle = w.HANDLE, ct.POINTER(w.HANDLE)
        self.prompt = _function(ui, "CredUIPromptForWindowsCredentialsW", dword, ct.POINTER(_Info),
                                dword, pdword, ptr, dword, ct.POINTER(ptr), pdword, ct.POINTER(w.BOOL), dword)
        self.unpack = _function(ui, "CredUnPackAuthenticationBufferW", w.BOOL,
                                dword, ptr, dword, w.LPWSTR, pdword, w.LPWSTR, pdword, w.LPWSTR, pdword)
        self.logon = _function(security, "LogonUserW", w.BOOL, w.LPCWSTR, w.LPCWSTR,
                               w.LPCWSTR, dword, dword, phandle)
        self.open_token = _function(security, "OpenProcessToken", w.BOOL, handle, dword, phandle)
        self.token_info = _function(security, "GetTokenInformation", w.BOOL, handle, ct.c_int, ptr, dword, pdword)
        self.same_sid = _function(security, "EqualSid", w.BOOL, ptr, ptr)
        self.process = _function(kernel, "GetCurrentProcess", handle)
        self.close = _function(kernel, "CloseHandle", w.BOOL, handle)
        self.free = _function(ole, "CoTaskMemFree", None, ptr)

    def _user(self, token):
        size = w.DWORD()
        self.token_info(token, 1, None, 0, ct.byref(size))  # TokenUser
        if not ct.sizeof(ct.c_void_p) <= size.value <= 65536:
            raise OSError
        user = ct.create_string_buffer(size.value)
        if not self.token_info(token, 1, user, size, ct.byref(size)):
            raise OSError
        return user

    def is_current_user(self, other):
        current = w.HANDLE()
        if not self.open_token(self.process(), 0x0008, ct.byref(current)):  # TOKEN_QUERY
            return False
        try:
            first, second = self._user(current), self._user(other)
            # TOKEN_USER 的首成员是 SID_AND_ATTRIBUTES，首字段为 SID 指针。
            one, two = ct.c_void_p.from_buffer(first).value, ct.c_void_p.from_buffer(second).value
            return bool(one and two and self.same_sid(one, two))
        finally:
            self.close(current)


def _challenge(api: _System, hwnd: int, purpose: str) -> AccountCheck:
    info = _Info(ct.sizeof(_Info), hwnd, f"请使用当前 Windows 账户的密码{purpose}个人资料。", "记忆工坊", None)
    package, length = w.DWORD(), w.DWORD()
    packed = ct.c_void_p()
    token = w.HANDLE()
    user, domain, password = (ct.create_unicode_buffer(n) for n in (514, 338, 514))
    try:
        # 只由系统凭据提供程序在安全桌面显示，不显示保存密码选项。
        result = api.prompt(ct.byref(info), 0, ct.byref(package), None, 0, ct.byref(packed),
                            ct.byref(length), None, 0x0200 | 0x1000)
        if result == 1223:  # ERROR_CANCELLED
            return AccountCheck.CANCELLED
        if result or not packed.value or not length.value:
            return AccountCheck.UNAVAILABLE
        n_user, n_domain, n_password = (w.DWORD(len(buf)) for buf in (user, domain, password))
        if not api.unpack(1, packed, length, user, ct.byref(n_user), domain, ct.byref(n_domain),
                          password, ct.byref(n_password)):  # CRED_PACK_PROTECTED_CREDENTIALS
            return AccountCheck.DENIED
        if not user.value or not ct.cast(password, ct.POINTER(ct.c_ushort))[0]:
            return AccountCheck.DENIED
        account, realm = user.value, domain.value
        if "\\" in account:
            realm, account = account.split("\\", 1)
        if not account:
            return AccountCheck.DENIED
        # LOGON32_LOGON_INTERACTIVE。只做一次系统验证，不模拟登录、不保存句柄。
        if not api.logon(account, realm or None, password, 2, 0, ct.byref(token)):
            return AccountCheck.DENIED
        return AccountCheck.VERIFIED if api.is_current_user(token) else AccountCheck.DENIED
    finally:
        for buf in (password, user, domain):
            ct.memset(ct.addressof(buf), 0, ct.sizeof(buf))
        if packed.value:
            ct.memset(packed, 0, length.value)
            api.free(packed)
        if token.value:
            api.close(token)


def verify_windows_account(hwnd: int, purpose: str) -> AccountCheck:
    if os.name != "nt" or not hwnd or purpose not in {"查看", "修改", "恢复"}:
        return AccountCheck.UNAVAILABLE
    try:
        return _challenge(_System(), hwnd, purpose)
    except Exception:
        return AccountCheck.UNAVAILABLE
