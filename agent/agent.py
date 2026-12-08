"""
PC Agent — локальный агент для управления ПК с телефона.

Телефон шлёт текст -> агент спрашивает локальную модель (Ollama) -> модель
выбирает инструмент из папки tools/ -> агент его выполняет и отвечает.

Если подходящего инструмента нет, модель вызывает report_missing, и запрос
сохраняется в requests/. Новые инструменты кладутся в tools_pending/ и
начинают работать только после подтверждения из приложения.
"""

import base64
import datetime as dt
import importlib.util
import json
import logging
import os
import re
import shutil
import sys
sys.dont_write_bytecode = True  # не мусорить __pycache__ в папках с инструментами
import threading
import traceback
from pathlib import Path

import requests
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent
TOOLS_DIR = BASE / "tools"
PENDING_DIR = BASE / "tools_pending"
REJECTED_DIR = BASE / "tools_rejected"
REQUESTS_DIR = BASE / "requests"
LOGS_DIR = BASE / "logs"
for d in (TOOLS_DIR, PENDING_DIR, REJECTED_DIR, REQUESTS_DIR, REQUESTS_DIR / "done", LOGS_DIR):
    d.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOGS_DIR / "agent.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("agent")

# ---------------------------------------------------------------- config

DEFAULT_CONFIG = {
    "host": "0.0.0.0",
    "port": 8765,
    "key": "",                        # случайный ключ, создаётся при первом запуске
    "ollama_url": "http://127.0.0.1:11434",
    "model": "qwen3.5:9b",
    "keep_alive": "30s",             # через сколько простоя полностью выгружать модель из памяти
    "history_turns": 4,              # сколько последних просьб помнить
}


CONFIG_PATH = BASE / "config.json"


def save_config(cfg: dict):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def new_key() -> str:
    import secrets
    return secrets.token_urlsafe(32)  # 256 бит, вводить руками не нужно — передаётся QR-кодом


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    cfg.pop("token", None)  # старый короткий код из первой версии
    if "--new-key" in sys.argv or len(cfg.get("key") or "") < 32:
        cfg["key"] = new_key()
        print("New access key created. Previously paired phones no longer work.")
    save_config(cfg)
    return cfg


CFG = load_config()

# ---------------------------------------------------------------- tools


class ToolRegistry:
    """Загружает инструменты из tools/*.py. Перечитывает файл, если он изменился.

    Формат файла инструмента:
        TOOLS = [
            {
                "name": "set_volume",
                "description": "Установить громкость в процентах",
                "parameters": {"type": "object", "properties": {...}, "required": [...]},
                "run": set_volume,   # функция, принимает аргументы из parameters
            },
        ]
    run() возвращает строку или dict {"text": ..., "image_b64": ...}.
    """

    def __init__(self, folder: Path):
        self.folder = folder
        self._cache: dict[str, tuple[float, list]] = {}
        self.errors: dict[str, str] = {}
        self._lock = threading.Lock()

    @staticmethod
    def load_file(path: Path) -> list:
        spec = importlib.util.spec_from_file_location(f"pcagent_tool_{path.stem}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tools = getattr(mod, "TOOLS", None)
        if not isinstance(tools, list):
            raise ValueError("в файле нет списка TOOLS")
        for t in tools:
            for key in ("name", "description", "parameters", "run"):
                if key not in t:
                    raise ValueError(f"у инструмента нет поля '{key}'")
            if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}", t["name"]):
                raise ValueError(f"плохое имя инструмента: {t['name']}")
        return tools

    def all(self) -> dict[str, dict]:
        with self._lock:
            found = {}
            seen = set()
            for path in sorted(self.folder.glob("*.py")):
                if path.name.startswith("_"):
                    continue
                seen.add(path.name)
                mtime = path.stat().st_mtime
                cached = self._cache.get(path.name)
                if not cached or cached[0] != mtime:
                    try:
                        self._cache[path.name] = (mtime, self.load_file(path))
                        self.errors.pop(path.name, None)
                        log.info("loaded tools from %s", path.name)
                    except Exception as e:
                        self._cache[path.name] = (mtime, [])  # не перечитывать, пока файл не изменят
                        self.errors[path.name] = f"{type(e).__name__}: {e}"
                        log.error("failed to load %s: %s", path.name, e)
                for t in self._cache[path.name][1]:
                    found[t["name"]] = {**t, "_file": path.name}
            for name in list(self._cache):
                if name not in seen:
                    self._cache.pop(name)
                    self.errors.pop(name, None)
            return found


REGISTRY = ToolRegistry(TOOLS_DIR)

REPORT_MISSING = {
    "type": "function",
    "function": {
        "name": "report_missing",
        "description": (
            "Вызови, если НИ ОДИН другой инструмент не подходит для просьбы пользователя. "
            "Опиши коротко, какая функция нужна."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "needed_function": {
                    "type": "string",
                    "description": "Какая функция нужна, одним предложением по-русски",
                }
            },
            "required": ["needed_function"],
        },
    },
}


def ollama_tool_specs(tools: dict) -> list:
    specs = [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in tools.values()
    ]
    specs.append(REPORT_MISSING)
    return specs


def save_request(user_text: str, needed: str) -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = REQUESTS_DIR / f"{stamp}.json"
    path.write_text(
        json.dumps(
            {"time": dt.datetime.now().isoformat(timespec="seconds"),
             "user_text": user_text, "needed_function": needed, "status": "new"},
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )
    log.info("saved missing-function request %s: %s", path.name, needed)
    return path.name


def run_tool(tool: dict, args: dict) -> dict:
    try:
        result = tool["run"](**(args or {}))
    except TypeError as e:
        return {"ok": False, "text": f"Неверные параметры для {tool['name']}: {e}"}
    except Exception as e:
        log.error("tool %s failed:\n%s", tool["name"], traceback.format_exc())
        return {"ok": False, "text": f"Ошибка в {tool['name']}: {e}"}
    if isinstance(result, dict):
        return {"ok": True, **result}
    return {"ok": True, "text": str(result)}


# ---------------------------------------------------------------- model

SYSTEM_PROMPT = """Ты — агент, который управляет Windows-компьютером пользователя.
Пользователь пишет с телефона короткие просьбы на русском.

Правила:
- Выполняй просьбы ТОЛЬКО через инструменты. Можно вызвать несколько инструментов за раз.
- Если ни один инструмент не подходит — ОБЯЗАТЕЛЬНО вызови report_missing (не отвечай просто
  «не могу»): так запрос попадёт разработчику и функцию добавят. Не выдумывай инструменты.
- Вызывай инструмент, только если просьба ТОЧНО совпадает с его описанием. Не подбирай
  «похожий» инструмент: если сомневаешься — report_missing или переспроси.
- Любые сведения (температура, трек, громкость, программы) ВСЕГДА получай новым вызовом
  инструмента — прошлые ответы устарели.
- КАЖДУЮ просьбу выполняй заново вызовом инструмента, даже если похожая уже была.
  Никогда не пиши «сделано» или «звук включён» без вызова инструмента — это обман пользователя.
- Если просьба непонятна, коротко переспроси (без вызова инструментов).
- Отвечай очень коротко, по-русски."""

CONFIRMS: dict[str, dict] = {}   # id -> {"tool", "args", "time"}: действия, ждущие «Да» в приложении
CONFIRM_TTL = 120  # секунд

TURNS: list[list[dict]] = []  # последние ходы: [user, assistant(tool_calls), tool, ...]
HISTORY_LOCK = threading.Lock()


# ---------------------------------------------------------------- Ollama autostart

OLLAMA_LOCK = threading.Lock()


def ollama_alive(timeout: float = 2) -> bool:
    try:
        requests.get(f"{CFG['ollama_url']}/api/tags", timeout=timeout)
        return True
    except Exception:
        return False


def start_ollama() -> bool:
    """Запустить Ollama: приложение в трее, а если его нет — `ollama serve` без окна."""
    import subprocess
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: живёт отдельно от агента
    app_exe = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama app.exe"
    try:
        if app_exe.exists():
            subprocess.Popen([str(app_exe)], creationflags=flags, close_fds=True)
        elif shutil.which("ollama"):
            subprocess.Popen([shutil.which("ollama"), "serve"], creationflags=flags, close_fds=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return False
    except Exception as e:
        log.error("could not start Ollama: %s", e)
        return False
    log.info("Ollama was not running — started it")
    return True


def ensure_ollama(wait: float = 30) -> str:
    """'running' | 'started' | 'starting' | 'missing'. wait=0 — не ждать запуска."""
    if ollama_alive():
        return "running"
    with OLLAMA_LOCK:
        if ollama_alive(timeout=1):
            return "running"
        if not start_ollama():
            return "missing"
        import time
        deadline = time.time() + wait
        while time.time() < deadline:
            time.sleep(0.5)
            if ollama_alive(timeout=1):
                return "started"
        return "starting"


def ask_model(messages: list, tools: list) -> dict:
    r = requests.post(
        f"{CFG['ollama_url']}/api/chat",
        json={
            "model": CFG["model"],
            "messages": messages,
            "tools": tools,
            "stream": False,
            "think": False,
            "keep_alive": CFG["keep_alive"],
            "options": {"temperature": 0.1},
        },
        timeout=(5, 300),  # 5 с на подключение к Ollama, до 5 мин на ответ (первая загрузка модели)
    )
    r.raise_for_status()
    return r.json()["message"]


def parse_text_tool_calls(content: str, tools: dict) -> list:
    """Иногда модель пишет вызов инструмента текстом (<tool_call>{...}</tool_call>) вместо tool_calls."""
    calls, dec, i = [], json.JSONDecoder(), 0
    known = set(tools) | {"report_missing"}
    while (i := content.find("{", i)) != -1:
        try:
            obj, end = dec.raw_decode(content, i)
        except json.JSONDecodeError:
            i += 1
            continue
        i = end
        if isinstance(obj, dict):
            fn = obj["function"] if isinstance(obj.get("function"), dict) else obj
            name = fn.get("name")
            args = fn.get("arguments", fn.get("parameters", {}))
            if name in known:
                calls.append({"function": {"name": name, "arguments": args}})
    return calls


def handle_chat(text: str) -> dict:
    tools = REGISTRY.all()
    with HISTORY_LOCK:
        history = [m for t in TURNS[-CFG["history_turns"]:] for m in t]
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history,
                {"role": "user", "content": text}]

    state = ensure_ollama(wait=30)
    if state == "missing":
        return {"reply": "Ollama не установлена: winget install Ollama.Ollama", "images": []}
    if state == "started":
        log.info("Ollama is up, continuing")
    try:
        msg = ask_model(messages, ollama_tool_specs(tools))
    except (requests.ConnectionError, requests.Timeout):
        return {"reply": "Не могу достучаться до Ollama. Она установлена и запущена?", "images": []}
    except Exception as e:
        log.error("model error: %s", e)
        return {"reply": f"Ошибка модели: {e}", "images": []}

    calls = msg.get("tool_calls") or []
    if not calls:
        calls = parse_text_tool_calls(msg.get("content") or "", tools)
        if calls:
            log.info("tool call recovered from text: %s", calls)
        elif msg.get("content"):
            log.info("model answered without tools: %s", msg["content"][:300])
            if re.search(r"нет (подходящего |такого )?(инструмента|функции)|не могу", msg["content"], re.I):
                save_request(text, f"модель ответила: {msg['content'][:200]}")
    lines, images, done, confirms = [], [], [], []
    turn = [{"role": "user", "content": text}]
    if calls:
        turn.append({"role": "assistant", "content": "",
                     "tool_calls": [{"function": c.get("function", {})} for c in calls]})

    for call in calls:
        fn = call.get("function", {})
        name = fn.get("name", "")
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if name == "report_missing":
            save_request(text, args.get("needed_function", text))
            lines.append("Увы, но такой функции нет. Записал запрос — добавлю её.")
            turn.append({"role": "tool", "content": "Функции нет, запрос записан."})
            continue
        tool = tools.get(name)
        if not tool:
            save_request(text, f"модель попросила несуществующий инструмент {name}")
            lines.append("Увы, но такой функции нет. Записал запрос — добавлю её.")
            continue
        if tool.get("confirm"):
            import secrets
            cid = secrets.token_hex(4)
            try:
                question = tool["confirm"].format(**args)
            except Exception:
                question = tool["description"] + "?"
            CONFIRMS[cid] = {"tool": name, "args": args, "time": dt.datetime.now()}
            confirms.append({"id": cid, "text": question})
            lines.append(f"❓ {question}?")
            log.info("needs confirm %s %s %s", cid, name, args)
            turn.append({"role": "tool", "content": "Ждёт подтверждения пользователя."})
            continue
        log.info("run %s %s", name, args)
        res = run_tool(tool, args)
        log.info("result %s: %s", name, res.get("text"))
        # В память кладём не сами данные, а пометку — иначе модель потом отвечает
        # устаревшими цифрами из истории вместо нового вызова.
        turn.append({"role": "tool", "content": "Выполнено, результат показан пользователю."})
        if res.get("text"):
            lines.append(res["text"])
        if res.get("image_b64"):
            images.append(res["image_b64"])
        done.append(name)
        if res.get("after"):
            threading.Timer(1.5, res["after"]).start()

    if not calls:
        reply = (msg.get("content") or "").strip() or "Не понял, повторите?"
    else:
        reply = "\n".join(dict.fromkeys(lines)) or "Готово."

    if not calls:
        turn.append({"role": "assistant", "content": reply})
    with HISTORY_LOCK:
        TURNS.append(turn)
        del TURNS[:-CFG["history_turns"]]

    log.info("reply: %s", reply[:300])
    return {"reply": reply, "images": images, "confirm": confirms}


# ---------------------------------------------------------------- API

app = FastAPI(title="PC Agent")


def check_token(x_token: str = Header(default="")):
    import hmac
    if not hmac.compare_digest(x_token.encode(), CFG["key"].encode()):
        raise HTTPException(status_code=401, detail="bad key")


class ChatIn(BaseModel):
    text: str


class RunIn(BaseModel):
    tool: str
    args: dict = {}


class ConfirmIn(BaseModel):
    id: str
    yes: bool


class FileIn(BaseModel):
    file: str


def safe_name(name: str) -> str:
    name = os.path.basename(name)
    if not re.fullmatch(r"[A-Za-z0-9_\-]+\.py", name):
        raise HTTPException(400, "bad file name")
    return name


def describe_pending() -> list:
    items = []
    for path in sorted(PENDING_DIR.glob("*.py")):
        try:
            tools = ToolRegistry.load_file(path)
            items.append({"file": path.name,
                          "tools": [{"name": t["name"], "description": t["description"]} for t in tools],
                          "error": None})
        except Exception as e:
            items.append({"file": path.name, "tools": [], "error": f"{type(e).__name__}: {e}"})
    return items


@app.get("/ping")
def ping():
    return {"ok": True}


@app.get("/status", dependencies=[Depends(check_token)])
def status():
    tools = REGISTRY.all()
    # телефон подключился — проверить Ollama и, если она не запущена, поднять её в фоне
    if ollama_alive(timeout=1):
        ollama = "running"
    else:
        threading.Thread(target=ensure_ollama, kwargs={"wait": 30}, daemon=True).start()
        ollama = "starting"
    return {
        "model": CFG["model"],
        "ollama": ollama,
        "tools": [{"name": t["name"], "description": t["description"]} for t in tools.values()],
        "broken": REGISTRY.errors,
        "pending": describe_pending(),
        "open_requests": len(list(REQUESTS_DIR.glob("*.json"))),
    }


@app.post("/chat", dependencies=[Depends(check_token)])
def chat(body: ChatIn):
    log.info("chat: %s", body.text)
    return handle_chat(body.text.strip()[:500])


@app.post("/run", dependencies=[Depends(check_token)])
def run(body: RunIn):
    """Быстрые кнопки в приложении: вызвать инструмент напрямую, без модели."""
    tool = REGISTRY.all().get(body.tool)
    if not tool:
        raise HTTPException(404, "no such tool")
    log.info("button %s %s", body.tool, body.args)
    res = run_tool(tool, body.args)
    log.info("result %s: %s", body.tool, res.get("text"))
    if res.get("after"):
        threading.Timer(1.5, res.pop("after")).start()
    return {"reply": res.get("text", "Готово."), "images": [res["image_b64"]] if res.get("image_b64") else []}


@app.post("/confirm", dependencies=[Depends(check_token)])
def confirm(body: ConfirmIn):
    item = CONFIRMS.pop(body.id, None)
    if not item or (dt.datetime.now() - item["time"]).total_seconds() > CONFIRM_TTL:
        return {"reply": "Подтверждение устарело, повторите команду.", "images": []}
    if not body.yes:
        log.info("confirm %s declined", body.id)
        return {"reply": "Отменено.", "images": []}
    tool = REGISTRY.all().get(item["tool"])
    if not tool:
        return {"reply": "Функция больше недоступна.", "images": []}
    log.info("confirmed run %s %s", item["tool"], item["args"])
    res = run_tool(tool, item["args"])
    if res.get("after"):
        threading.Timer(1.5, res.pop("after")).start()
    return {"reply": res.get("text", "Готово."), "images": [res["image_b64"]] if res.get("image_b64") else []}


@app.post("/approve", dependencies=[Depends(check_token)])
def approve(body: FileIn):
    name = safe_name(body.file)
    src = PENDING_DIR / name
    if not src.exists():
        raise HTTPException(404, "no such pending file")
    try:
        ToolRegistry.load_file(src)
    except Exception as e:
        return {"ok": False, "reply": f"Файл не загружается: {e}"}
    shutil.move(str(src), str(TOOLS_DIR / name))
    log.info("approved %s", name)
    return {"ok": True, "reply": f"Функция {name} включена."}


@app.post("/reject", dependencies=[Depends(check_token)])
def reject(body: FileIn):
    name = safe_name(body.file)
    src = PENDING_DIR / name
    if not src.exists():
        raise HTTPException(404, "no such pending file")
    shutil.move(str(src), str(REJECTED_DIR / name))
    log.info("rejected %s", name)
    return {"ok": True, "reply": f"Функция {name} отклонена."}


def local_ips() -> list[str]:
    import socket
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ips) or ["127.0.0.1"]


def print_pairing_qr():
    """QR-код для приложения: адрес агента + ключ."""
    url = f"http://{local_ips()[0]}:{CFG['port']}"
    payload = json.dumps({"app": "pcagent", "url": url, "key": CFG["key"]}, separators=(",", ":"))
    print("=" * 56)
    print(" PC Agent is running")
    print(f" Address: {url}")
    print(f" Model:   {CFG['model']}")
    print("=" * 56)
    try:
        import qrcode
        qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
        qr.add_data(payload)
        qr.make(fit=True)
        print(" Scan this in the phone app (⚙ → Scan QR):\n")
        qr.print_ascii(invert=True)
    except ImportError:
        print(" The qrcode package is missing: run setup.bat again.")
    print(" Do not show this QR to anyone: it grants access to this PC.")
    print(" To change the key and unpair all phones: new_key.bat")
    print("=" * 56)


def warm_up_model():
    """Проверить Ollama и заранее загрузить модель в память, чтобы первый запрос не висел."""
    state = ensure_ollama(wait=30)
    if state == "missing":
        print(" ⚠ Ollama is not installed: winget install Ollama.Ollama")
        return
    if state == "started":
        print(" Ollama was not running — started it.", flush=True)
    try:
        tags = requests.get(f"{CFG['ollama_url']}/api/tags", timeout=5).json()
    except Exception:
        print(" ⚠ Ollama is not responding.")
        return
    names = {m.get("name") for m in tags.get("models", [])}
    if CFG["model"] not in names and f"{CFG['model']}:latest" not in names:
        print(f" ⚠ Model {CFG['model']} is not downloaded. Run: ollama pull {CFG['model']}")
        return
    print(f" Loading model {CFG['model']} into memory…", flush=True)
    t = dt.datetime.now()
    try:
        requests.post(f"{CFG['ollama_url']}/api/generate",
                      json={"model": CFG["model"], "prompt": "", "keep_alive": CFG["keep_alive"]},
                      timeout=600)
        print(f" Model ready in {(dt.datetime.now() - t).seconds} s.")
    except Exception as e:
        print(f" ⚠ Model failed to load: {e}")


def ensure_requirements():
    """Доставить пакеты из requirements.txt, которых нет (нужно новым функциям)."""
    import importlib.metadata as md
    import subprocess
    req = BASE / "requirements.txt"
    missing = []
    for line in req.read_text(encoding="utf-8").splitlines():
        name = re.split(r"[<>=\[; ]", line.strip(), maxsplit=1)[0]
        if not name or name.startswith("#"):
            continue
        try:
            md.version(name)
        except md.PackageNotFoundError:
            missing.append(line.strip())
    if missing:
        print(f" Installing missing packages: {', '.join(missing)}", flush=True)
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", *missing])
        log.info("pip install %s -> %s", missing, r.returncode)


def watch_self_updates():
    """Если agent.py заменили (обновление), выходим с кодом 3 — start.bat перезапустит агента."""
    import time
    me = Path(__file__)
    start_mtime = me.stat().st_mtime
    while True:
        time.sleep(3)
        try:
            if me.stat().st_mtime != start_mtime:
                time.sleep(1)  # дать файлу дописаться
                compile(me.read_text(encoding="utf-8"), str(me), "exec")  # не перезапускаться на битом файле
                log.info("agent.py обновлён — перезапуск")
                print("\n*** agent.py updated, restarting ***\n", flush=True)
                os._exit(3)
        except SyntaxError as e:
            log.error("новый agent.py с ошибкой, остаюсь на старой версии: %s", e)
            start_mtime = me.stat().st_mtime
        except OSError:
            pass


def port_is_free(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


if __name__ == "__main__":
    if not port_is_free(CFG["port"]):
        msg = (f"Port {CFG['port']} is busy: another PC Agent is probably already running. "
               f"Close the other agent window (or change \"port\" in config.json).")
        log.error(msg)
        print("\n ⚠ " + msg + "\n", flush=True)
        os._exit(2)  # не 3: start.bat не должен перезапускать в цикле
    ensure_requirements()
    threading.Thread(target=watch_self_updates, daemon=True).start()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print_pairing_qr()
    log.info("start: http://%s:%s, model %s", local_ips()[0], CFG["port"], CFG["model"])
    # ошибки сервера (например, порт занят вторым агентом) — тоже в logs/agent.log
    for name in ("uvicorn.error", "uvicorn"):
        logging.getLogger(name).addHandler(logging.FileHandler(LOGS_DIR / "agent.log", encoding="utf-8"))
    threading.Thread(target=warm_up_model, daemon=True).start()
    try:
        uvicorn.run(app, host=CFG["host"], port=CFG["port"], log_level="warning")
    finally:
        sys.stdout.flush()
        os._exit(1)  # мгновенный выход: иначе Python может аварийно завершиться с кодом 3 из-за фоновых потоков
