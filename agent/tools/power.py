"""Сон, блокировка, выключение по таймеру."""

import ctypes
import subprocess

CREATE_NO_WINDOW = 0x08000000


def _sleep_now():
    # SetSuspendState(hibernate=False, force=True, disableWakeEvents=False)
    ctypes.windll.powrprof.SetSuspendState(False, True, False)


def sleep_pc():
    # Отвечаем телефону, а через 1.5 с агент сам вызовет _sleep_now
    return {"text": "😴 Отправляю компьютер в сон.", "after": _sleep_now}


def lock_pc():
    ctypes.windll.user32.LockWorkStation()
    return "🔒 Компьютер заблокирован."


def shutdown_timer(minutes: int):
    minutes = max(0, int(minutes))
    subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=CREATE_NO_WINDOW)
    subprocess.run(["shutdown", "/s", "/t", str(minutes * 60)], check=True,
                   capture_output=True, creationflags=CREATE_NO_WINDOW)
    return f"⏻ Компьютер выключится через {minutes} мин." if minutes else "⏻ Выключаю компьютер."


def cancel_shutdown():
    r = subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=CREATE_NO_WINDOW)
    return "✅ Выключение отменено." if r.returncode == 0 else "Запланированного выключения нет."


TOOLS = [
    {"name": "sleep_pc",
     "description": "Отправить компьютер в спящий режим прямо сейчас",
     "parameters": {"type": "object", "properties": {}}, "run": sleep_pc,
     "confirm": "Отправить компьютер в сон"},
    {"name": "lock_pc",
     "description": "Заблокировать компьютер (экран блокировки Windows)",
     "parameters": {"type": "object", "properties": {}}, "run": lock_pc},
    {"name": "shutdown_timer",
     "description": "Выключить компьютер через указанное число минут (0 — сразу). "
                    "'Через час' = 60",
     "parameters": {"type": "object",
                    "properties": {"minutes": {"type": "integer", "description": "Через сколько минут выключить"}},
                    "required": ["minutes"]},
     "run": shutdown_timer,
     "confirm": "Выключить компьютер через {minutes} мин"},
    {"name": "cancel_shutdown",
     "description": "Отменить запланированное выключение компьютера",
     "parameters": {"type": "object", "properties": {}}, "run": cancel_shutdown},
]
