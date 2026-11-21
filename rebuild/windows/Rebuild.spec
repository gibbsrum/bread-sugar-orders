from pathlib import Path
import os
import sys
from PyInstaller.utils.hooks import copy_metadata
if sys.platform != 'win32':
    raise RuntimeError('Windows x64 build required')
# Resolve native dependencies from Python, the wheels and Windows, not unrelated tools.
windows = Path(os.environ['SystemRoot'])
os.environ['PATH'] = os.pathsep.join(map(str, (Path(sys.base_prefix), windows/'System32', windows)))
root = Path(SPECPATH).parents[1]
metadata = copy_metadata('keyring')
icon = root/'rebuild/windows/bread.ico'
gui = Analysis([str(root/'rebuild/windows/gui_entry.py')], pathex=[str(root)],
    datas=metadata+[(str(root/'rebuild/voice.ps1'),'rebuild'),(str(icon),'rebuild/windows')], binaries=[],
    hiddenimports=['keyring.backends.Windows','win32ctypes.pywin32.win32cred','win32ctypes.pywin32.win32api','rebuild.windows.self_test'],
    excludes=['PySide6','pytest'])
receipt = Analysis([str(root/'rebuild/windows/receipt_entry.py')], pathex=[str(root)],
    datas=[], binaries=[], hiddenimports=[],
    excludes=['tkinter','PySide6.QtWebEngineCore','PySide6.QtWebEngineWidgets','pytest'])
g = EXE(PYZ(gui.pure),gui.scripts,[],exclude_binaries=True,name='BreadSugarRebuild',console=False,upx=False,icon=str(icon))
# Keep Qt and its native DLLs in the image helper's own extraction directory.
r = EXE(PYZ(receipt.pure),receipt.scripts,receipt.binaries,receipt.datas,name='BreadSugarReceipt',console=False,upx=False,icon=str(icon))
COLLECT(g,r,gui.binaries,gui.datas,name='BreadSugarRebuild',upx=False)
