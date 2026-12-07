"""Список открытых программ и закрытие программ."""

import psutil

# Системные процессы, которые нельзя закрывать
PROTECTED = {
    "explorer.exe", "system", "csrss.exe", "winlogon.exe", "wininit.exe", "services.exe",
    "lsass.exe", "svchost.exe", "dwm.exe", "smss.exe", "python.exe", "pythonw.exe",
    "ollama.exe", "ollama app.exe", "claude.exe", "fontdrvhost.exe", "sihost.exe",
}

# Как люди называют программы -> часть имени процесса
ALIASES = {
    "edge": "msedge", "эдж": "msedge", "браузер": "msedge",
    "хром": "chrome", "chrome": "chrome",
    "стим": "steam", "steam": "steam",
    "дискорд": "discord", "discord": "discord",
    "телеграм": "telegram", "telegram": "telegram",
    "спотифай": "spotify", "spotify": "spotify",
    "блокнот": "notepad", "торрент": "utweb",
}


def _visible_apps() -> dict[str, int]:
    """Процессы с окнами (примерно — те, что видны в панели задач)."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    pids = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(pid.value)
        return True

    user32.EnumWindows(cb, 0)
    apps = {}
    for pid in pids:
        try:
            name = psutil.Process(pid).name()
        except psutil.Error:
            continue
        if name.lower() not in PROTECTED:
            apps[name] = apps.get(name, 0) + 1
    return apps


def list_apps():
    apps = _visible_apps()
    if not apps:
        return "Открытых программ не вижу."
    return "Открыто: " + ", ".join(sorted(n.removesuffix(".exe") for n in apps))


def close_app(name: str):
    key = name.strip().lower()
    key = ALIASES.get(key, key).removesuffix(".exe")
    if not key:
        return "Не понял, какую программу закрыть."
    killed = set()
    for p in psutil.process_iter(["name"]):
        pname = (p.info["name"] or "").lower()
        if key in pname and pname not in PROTECTED:
            try:
                p.terminate()
                killed.add(p.info["name"])
            except psutil.Error:
                pass
    if not killed:
        return f"Программу «{name}» не нашёл. {list_apps()}"
    return "❌ Закрыл: " + ", ".join(sorted(killed))


TOOLS = [
    {"name": "list_apps",
     "description": "Показать, какие программы сейчас открыты",
     "parameters": {"type": "object", "properties": {}}, "run": list_apps},
    {"name": "close_app",
     "description": "Закрыть программу по названию (например edge, steam, discord, или имя процесса)",
     "parameters": {"type": "object",
                    "properties": {"name": {"type": "string", "description": "Название программы"}},
                    "required": ["name"]},
     "run": close_app,
     "confirm": "Закрыть программу «{name}»"},
]
