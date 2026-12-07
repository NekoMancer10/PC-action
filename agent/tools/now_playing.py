"""Что сейчас играет — через системные медиа-элементы Windows (то же, что в виджете на панели задач)."""

import asyncio

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as MediaManager,
)

PLAYING, PAUSED = 4, 5


def _fmt(td) -> str:
    sec = int(td.total_seconds()) if td else 0
    return f"{sec // 60}:{sec % 60:02d}"


async def _now_playing():
    manager = await MediaManager.request_async()
    session = manager.get_current_session()
    if session is None:
        return None
    props = await session.try_get_media_properties_async()
    status = int(session.get_playback_info().playback_status)
    timeline = session.get_timeline_properties()
    return {
        "title": props.title,
        "artist": props.artist,
        "status": status,
        "position": _fmt(timeline.position),
        "end": _fmt(timeline.end_time),
        "app": session.source_app_user_model_id,
    }


def now_playing():
    info = asyncio.run(_now_playing())
    if not info or not info["title"]:
        return "Сейчас ничего не играет."
    icon = "▶" if info["status"] == PLAYING else "⏸" if info["status"] == PAUSED else "🎵"
    artist = f" — {info['artist']}" if info["artist"] else ""
    time = f" ({info['position']} / {info['end']})" if info["end"] != "0:00" else ""
    return f"{icon} {info['title']}{artist}{time}"


TOOLS = [
    {"name": "now_playing",
     "description": "Узнать, какой трек сейчас играет (название, исполнитель, на паузе или нет)",
     "parameters": {"type": "object", "properties": {}},
     "run": now_playing},
]
