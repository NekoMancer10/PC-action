"""Температуры, вентиляторы, частоты, напряжения и мощность.

Источники:
- LibreHardwareMonitor (запущен от администратора, Options → Remote Web Server → Run,
  порт 8085) — CPU, GPU, вентиляторы, напряжения;
- nvidia-smi — видеокарта NVIDIA, если LibreHardwareMonitor не запущен;
- драйвер ASUS (ATKACPI, как в G-Helper) — температура CPU и обороты кулеров без админа;
- psutil — загрузка процессора и памяти (работает всегда).
"""

import re
import shutil
import subprocess

import psutil
import requests

LHM_URL = "http://127.0.0.1:8085/data.json"
CREATE_NO_WINDOW = 0x08000000


def _num(value: str):
    value = re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d)", "", value or "")  # «4 512,3» -> «4512,3»
    m = re.search(r"-?\d+(?:[.,]\d+)?", value)
    return float(m.group().replace(",", ".")) if m else None


def _walk(node, path, out):
    """Собрать датчики: (железо, тип, имя, число, единица)."""
    kids = node.get("Children") or []
    if node.get("SensorId") or (node.get("Type") and not kids):
        value = node.get("Value", "")
        unit = re.sub(r"^[-\d.,\s]+", "", value).strip()
        num = _num(value)
        if num is not None and len(path) >= 3:
            # path: ["Sensor", "<имя ПК>", "<железо>", "<группа>"]
            out.append((path[2], node.get("Type", ""), node.get("Text", ""), num, unit))
        return
    for k in kids:
        _walk(k, path + [node.get("Text", "")], out)


def _lhm_type(sensor_type: str, unit: str) -> str:
    """Старые версии LHM не пишут Type — угадываем по единице."""
    if sensor_type:
        return sensor_type
    return {"°C": "Temperature", "RPM": "Fan", "MHz": "Clock", "V": "Voltage", "W": "Power", "%": "Load"}.get(unit, "")


def _from_lhm() -> list[str] | None:
    try:
        data = requests.get(LHM_URL, timeout=2).json()
    except Exception:
        return None
    sensors = []
    _walk(data, [], sensors)
    hw = {}
    for hardware, stype, name, val, unit in sensors:
        hw.setdefault(hardware, []).append((_lhm_type(stype, unit), name, val))

    lines = []
    for hardware, items in hw.items():
        def pick(t, name_re=None):
            return [(n, v) for tt, n, v in items if tt == t and (not name_re or re.search(name_re, n, re.I))]

        parts = []
        temps = pick("Temperature", r"package|tctl|tdie|core|gpu core|hot ?spot|^gpu$") or pick("Temperature")
        if temps:
            parts.append(f"🌡 {max(v for _, v in temps):.0f}°C")
        clocks = pick("Clock", r"^core #|^gpu core$|^cores? \(average|^core$")
        if clocks:
            vals = [v for _, v in clocks if v > 0]
            if vals:
                parts.append(f"⚡ {max(vals):.0f} МГц" + (f" (сред. {sum(vals) / len(vals):.0f})" if len(vals) > 1 else ""))
        volts = pick("Voltage", r"core|vid|gpu")
        if volts:
            parts.append(f"🔋 {volts[0][1]:.3f} В")
        power = pick("Power", r"package|gpu (power|package)|^gpu$|cpu cores")
        if power:
            parts.append(f"🔌 {max(v for _, v in power):.0f} Вт")
        load = pick("Load", r"total|gpu core|^cpu total$")
        if load:
            parts.append(f"📈 {load[0][1]:.0f}%")
        fans = [(n, v) for n, v in pick("Fan") if v > 0]
        if fans:
            parts.append("🌀 " + ", ".join(f"{v:.0f} об/мин" for _, v in fans))
        if parts:
            lines.append(f"{hardware}: " + " · ".join(parts))
    return lines or None


def _from_nvidia_smi() -> list[str]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    q = "name,temperature.gpu,clocks.gr,power.draw,fan.speed,utilization.gpu"
    try:
        out = subprocess.run([exe, f"--query-gpu={q}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5,
                             creationflags=CREATE_NO_WINDOW).stdout.strip()
    except Exception:
        return []
    lines = []
    for row in out.splitlines():
        name, temp, clock, power, fan, util = [x.strip() for x in row.split(",")]
        parts = [f"🌡 {temp}°C", f"⚡ {clock} МГц"]
        if _num(power) is not None:
            parts.append(f"🔌 {_num(power):.0f} Вт")
        if _num(fan) is not None:
            parts.append(f"🌀 {fan}%")
        parts.append(f"📈 {util}%")
        lines.append(f"{name}: " + " · ".join(parts))
    return lines


# ---- ASUS ATKACPI: те же вызовы, что делает G-Helper
ASUS_CONTROL_CODE = 0x0022240C
ASUS_DSTS = 0x53545344
ASUS_CPU_FAN, ASUS_GPU_FAN, ASUS_MID_FAN = 0x00110013, 0x00110014, 0x00110031
ASUS_TEMP_CPU = 0x00120094


def _asus_get(handle, device_id: int):
    import ctypes
    import struct
    from ctypes import wintypes
    args = struct.pack("<I", device_id)
    inbuf = struct.pack("<II", ASUS_DSTS, len(args)) + args
    outbuf = ctypes.create_string_buffer(16)
    returned = wintypes.DWORD()
    ok = ctypes.windll.kernel32.DeviceIoControl(
        ctypes.c_void_p(handle), ASUS_CONTROL_CODE, inbuf, len(inbuf), outbuf, 16, ctypes.byref(returned), None)
    if not ok:
        return None
    raw = struct.unpack("<i", outbuf.raw[:4])[0]
    return raw - 0x10000 if raw >= 0x10000 else None  # бит 0x10000 = «значение есть»


def _from_asus() -> dict:
    import ctypes
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = ctypes.c_void_p
    handle = k32.CreateFileW("\\\\.\\ATKACPI", 0xC0000000, 3, None, 3, 0x80, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return {}
    try:
        res = {}
        t = _asus_get(handle, ASUS_TEMP_CPU)
        if t and 10 < t < 120:
            res["cpu_temp"] = t
        fans = []
        for name, dev in (("CPU", ASUS_CPU_FAN), ("GPU", ASUS_GPU_FAN), ("Mid", ASUS_MID_FAN)):
            v = _asus_get(handle, dev)
            if v is not None and 0 <= v <= 100:
                fans.append((name, v * 100))  # драйвер отдаёт сотни оборотов
        if fans:
            res["fans"] = fans
        return res
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))


def hardware_status():
    lines = _from_lhm()
    if not lines:
        lines = []
        try:
            asus = _from_asus()
        except Exception:
            asus = {}
        if "cpu_temp" in asus:
            lines.append(f"Процессор: 🌡 {asus['cpu_temp']}°C")
        lines += _from_nvidia_smi()
        if asus.get("fans"):
            lines.append("Кулеры: " + " · ".join(f"🌀 {n} {rpm} об/мин" for n, rpm in asus["fans"]))
    mem = psutil.virtual_memory()
    lines.append(f"Нагрузка: CPU {psutil.cpu_percent(interval=0.5):.0f}% · "
                 f"ОЗУ {mem.used / 2**30:.1f}/{mem.total / 2**30:.0f} ГБ ({mem.percent:.0f}%)")
    return "\n".join(lines)


TOOLS = [
    {"name": "hardware_status",
     "description": "Показать состояние железа: температуры, скорость вентиляторов (кулеров), частоты, "
                    "напряжение, мощность и загрузку процессора, видеокарты и памяти",
     "parameters": {"type": "object", "properties": {}},
     "run": hardware_status},
]
