# PyInstaller 打包（Windows one-folder，双击即用，无需 Python）
#   pyinstaller packaging/advisor.spec --noconfirm
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "data"), "data")]
binaries = []
hidden = ["numpy", "PIL", "matplotlib"]

# OCR 装了就把模型和 dll 全打进去（网吧机器不能离线装依赖）
for pkg in ("rapidocr_onnxruntime", "onnxruntime"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hidden += h
    except Exception:
        pass

a = Analysis([str(ROOT / "run.py")], pathex=[str(ROOT)], binaries=binaries, datas=datas,
             hiddenimports=hidden, hookspath=[], runtime_hooks=[],
             excludes=["PyQt5", "PySide6", "torch", "tensorflow", "scipy"], noarchive=False)
pyz = PYZ(a.pure, a.zipped_data)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="HextechAdvisor",
          debug=False, strip=False, upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="HextechAdvisor")
