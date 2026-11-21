"""原生图片剪贴板：不依赖网页截图或手动截屏。"""
import platform
import subprocess
from pathlib import Path


def copy_image(png, bmp):
    system = platform.system()
    if system == 'Darwin':
        script = 'on run argv\nset the clipboard to (read (POSIX file (item 1 of argv)) as «class PNGf»)\nend run'
        subprocess.run(['osascript', '-e', script, str(Path(png).resolve())], check=True, capture_output=True, timeout=8)
    elif system == 'Windows':
        import ctypes
        from ctypes import wintypes
        user, kernel = ctypes.WinDLL('user32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)
        user.OpenClipboard.argtypes=[wintypes.HWND]; user.OpenClipboard.restype=wintypes.BOOL
        user.EmptyClipboard.restype=wintypes.BOOL
        user.SetClipboardData.argtypes=[wintypes.UINT,wintypes.HANDLE]; user.SetClipboardData.restype=wintypes.HANDLE
        kernel.GlobalAlloc.argtypes=[wintypes.UINT,ctypes.c_size_t]; kernel.GlobalAlloc.restype=wintypes.HGLOBAL
        kernel.GlobalLock.argtypes=[wintypes.HGLOBAL]; kernel.GlobalLock.restype=ctypes.c_void_p
        kernel.GlobalUnlock.argtypes=[wintypes.HGLOBAL]
        kernel.GlobalFree.argtypes=[wintypes.HGLOBAL]
        payload = Path(bmp).read_bytes()
        if payload[:2] != b'BM': raise ValueError('剪贴板图片格式错误')
        payload = payload[14:]
        handle = kernel.GlobalAlloc(0x0002, len(payload))
        if not handle: raise OSError('无法分配剪贴板内存')
        transferred = False
        try:
            pointer = kernel.GlobalLock(handle)
            if not pointer: raise OSError('无法锁定图片内存')
            try: ctypes.memmove(pointer, payload, len(payload))
            finally: kernel.GlobalUnlock(handle)
            if not user.OpenClipboard(None): raise OSError('剪贴板被占用，请稍后重试')
            try:
                if not user.EmptyClipboard() or not user.SetClipboardData(8, handle):
                    raise OSError('复制图片失败')
                transferred = True
            finally: user.CloseClipboard()
        finally:
            if not transferred: kernel.GlobalFree(handle)
    else:
        raise RuntimeError('当前仅支持Mac和Windows图片剪贴板，可先保存PNG')
