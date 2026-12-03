#!/usr/bin/env python3
"""入口：
  python run.py            # 启动悬浮窗 + 登记面板
  python run.py demo       # 打印一个示例对局的推荐（不打开界面）
  python run.py selftest   # 数据与计算自检
  python run.py route 亚索 --offer 珠光护手,暴击律动,回归基本功   # 整局路线
  python run.py preview    # 弹出悬浮窗看效果（示例数据，不启动截屏）
"""
import sys


def _utf8() -> None:
    """Windows 控制台默认 cp1252，打印中文会炸；统一改 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


from advisor import cli


def main() -> None:
    _utf8()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "gui"
    if cmd == "gui":
        from advisor import app
        app.main()
    elif cmd in ("demo", "selftest", "route", "preview", "doctor", "audit"):
        cli.main(sys.argv[1:])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
