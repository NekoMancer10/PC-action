"""Управление воспроизведением через системные медиа-клавиши Windows."""

import ctypes

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002


def _press(vk: int):
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)


def play_pause():
    _press(VK_MEDIA_PLAY_PAUSE)
    return "⏯ Пауза / воспроизведение."


def next_track():
    _press(VK_MEDIA_NEXT_TRACK)
    return "⏭ Следующий трек."


def previous_track():
    _press(VK_MEDIA_PREV_TRACK)
    return "⏮ Предыдущий трек."


NO_ARGS = {"type": "object", "properties": {}}

TOOLS = [
    {"name": "media_play_pause",
     "description": "Поставить музыку/видео на паузу или продолжить воспроизведение (системная кнопка Play/Pause)",
     "parameters": NO_ARGS, "run": play_pause},
    {"name": "media_next",
     "description": "Переключить на следующий трек",
     "parameters": NO_ARGS, "run": next_track},
    {"name": "media_previous",
     "description": "Переключить на предыдущий трек",
     "parameters": NO_ARGS, "run": previous_track},
]
