# 只截屏，不碰游戏

本工具的运行时代码（`advisor/`、`run.py`）遵守四条硬约束：

1. **只截屏**：通过 Pillow / mss 抓取屏幕像素；没装 mss 时用 Pillow 的 ImageGrab。
2. **不连接客户端或对局接口**：运行时不发起任何网络请求，不访问 LCU（2999/2099）、
   不读 `/liveclientdata`、不读 Riot Client。
3. **不读游戏进程和内存**：不 OpenProcess、不 ReadProcessMemory、不枚举模块。
4. **不注入、不模拟按键**：不 CreateRemoteThread、不装键盘钩子、不 SendInput。
   全局快捷键用 `RegisterHotKey` 由系统通知；Tab 状态用 `GetAsyncKeyState` **只读**。

## 用到的系统调用（逐条可核对）

| API | 用途 | 性质 |
|---|---|---|
| `FindWindowW` | 按窗口类名找到游戏窗口 | 只读窗口句柄，不打开进程 |
| `GetClientRect` / `ClientToScreen` | 算客户区的屏幕坐标 | 只读 |
| `GetAsyncKeyState(VK_TAB)` | 判断 Tab 是否按下，用于区分计分板/商店 | 只读状态 |
| `RegisterHotKey` | 注册本程序自己的快捷键 | 系统通知，不 hook |
| `GetParent` / `GetWindowLongW` / `SetWindowLongW` | 设置**本程序**悬浮窗的置顶、不抢焦点、点击穿透 | 只作用于自己的窗口 |
| `SetProcessDpiAwareness` | 本进程 DPI 感知 | 只影响自己 |
| `ImageGrab` / `mss` | 截屏 | 只读屏幕 |

## 自检

```powershell
python run.py audit
```

会扫描运行时代码里的禁用 API 清单，并列出上面这些系统调用的用途；有命中会逐条报出来。
测试里也有同样的断言（`tests/test_core.py::TestAudit`）。

## 数据快照脚本（手动执行，不属于运行时）

`tools/fetch_official.py`（腾讯公开接口）和 `tools/build_*.py`（本地原始数据）需要联网或读本地文件，
它们是**一次性快照工具**，手动运行，产物是 `data/*.json`；主程序运行时只读这些本地文件。
