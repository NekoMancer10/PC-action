"""Громкость системы через Windows Core Audio (pycaw)."""

import comtypes
from pycaw.pycaw import AudioUtilities


def _endpoint():
    comtypes.CoInitialize()
    speakers = AudioUtilities.GetSpeakers()
    ep = getattr(speakers, "EndpointVolume", None)  # новые версии pycaw
    if ep is not None:
        return ep
    # старые версии pycaw
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume
    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def _get() -> int:
    return round(_endpoint().GetMasterVolumeLevelScalar() * 100)


def _set(percent: float) -> int:
    p = max(0, min(100, round(float(percent))))
    ep = _endpoint()
    ep.SetMasterVolumeLevelScalar(p / 100, None)
    if p > 0:
        ep.SetMute(0, None)
    return p


def set_volume(percent: int):
    return f"🔊 Громкость {_set(percent)}%."


def change_volume(delta: int):
    return f"🔊 Громкость {_set(_get() + int(delta))}%."


def get_volume():
    muted = bool(_endpoint().GetMute())
    return f"🔊 Громкость {_get()}%" + (" (звук выключен)" if muted else "") + "."


def mute(on: bool = True):
    _endpoint().SetMute(1 if on else 0, None)
    return "🔇 Звук выключен." if on else "🔊 Звук включён."


TOOLS = [
    {"name": "set_volume",
     "description": "Установить общую громкость компьютера в процентах (0-100)",
     "parameters": {"type": "object",
                    "properties": {"percent": {"type": "integer", "description": "Громкость 0-100"}},
                    "required": ["percent"]},
     "run": set_volume},
    {"name": "change_volume",
     "description": "Сделать громче или тише на указанное число процентов. "
                    "'Потише' = -10, 'погромче' = +10, если число не названо",
     "parameters": {"type": "object",
                    "properties": {"delta": {"type": "integer",
                                             "description": "Насколько изменить: положительное — громче, отрицательное — тише"}},
                    "required": ["delta"]},
     "run": change_volume},
    {"name": "get_volume",
     "description": "Узнать текущую громкость",
     "parameters": {"type": "object", "properties": {}},
     "run": get_volume},
    {"name": "mute",
     "description": "Выключить (on=true) или включить обратно (on=false) звук компьютера",
     "parameters": {"type": "object",
                    "properties": {"on": {"type": "boolean", "description": "true — выключить звук, false — включить"}},
                    "required": ["on"]},
     "run": mute},
]
