"""Local-first web assistant. Chat and memories stay in the local SQLite file."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import json
import re
import sqlite3
import time
import uuid


ROOT = Path(__file__).parent
DB_PATH = ROOT / "data" / "assistant.sqlite3"
OLLAMA_URL = "http://127.0.0.1:11434"
CONTEXT_LIMIT = 4096
HANDOFF_MARGIN = 200


def connect_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS chats (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at INTEGER NOT NULL,
          context_summary TEXT NOT NULL DEFAULT '', active_model TEXT NOT NULL DEFAULT '',
          summary_after_id INTEGER NOT NULL DEFAULT 0, context_tokens INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
          role TEXT NOT NULL, content TEXT NOT NULL, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memories (
          id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL,
          created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS artifacts (
          chat_id TEXT PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL,
          updated_at INTEGER NOT NULL
        );
    """)
    columns = {row[1] for row in db.execute("PRAGMA table_info(chats)")}
    for name, definition in (
        ("context_summary", "TEXT NOT NULL DEFAULT ''"),
        ("active_model", "TEXT NOT NULL DEFAULT ''"),
        ("summary_after_id", "INTEGER NOT NULL DEFAULT 0"),
        ("context_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in columns:
            db.execute(f"ALTER TABLE chats ADD COLUMN {name} {definition}")
    return db


def ollama(path, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    request = Request(OLLAMA_URL + path, data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        return json.loads(response.read())


def ollama_stream(payload):
    payload = dict(payload)
    payload["stream"] = True
    body = json.dumps(payload).encode()
    request = Request(OLLAMA_URL + "/api/chat", data=body, headers={"Content-Type": "application/json"})
    return urlopen(request, timeout=300)


def clean_user_request(value):
    value = re.sub(r"```[\s\S]*?(?:```|$)", " [código omitido] ", value)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()[:220]


def continuity_note(db, chat_id):
    chat = db.execute("SELECT title FROM chats WHERE id=?", (chat_id,)).fetchone()
    prompts = db.execute("SELECT content FROM messages WHERE chat_id=? AND role='user' ORDER BY id DESC LIMIT 10",
                         (chat_id,)).fetchall()
    recent = [clean_user_request(row["content"]) for row in reversed(prompts)]
    recent = [item for item in recent if item]
    title = clean_user_request(chat["title"] if chat else "Conversación")
    note = "Objetivo del hilo: " + title + "."
    if recent:
        note += " Solicitudes recientes de la persona: " + " | ".join(recent)
    return note[:1800]


def invalid_continuity_note(value):
    return (not value or len(value) > 1800 or
            bool(re.search(r"```|<\s*/?\s*(?:html|style|script)\b|(?:^|\n)\s*[.#]?[a-z][\w-]*\s*\{", value, re.I)))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass  # Do not write chat content or request details to terminal logs.

    def send_json(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def read_json(self):
        size = int(self.headers.get("Content-Length", "0"))
        if size > 1_000_000:
            raise ValueError("El contenido es demasiado grande.")
        return json.loads(self.rfile.read(size) or b"{}")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        db = connect_db()
        try:
            if path == "/api/health":
                try:
                    models = ollama("/api/tags").get("models", [])
                except (URLError, TimeoutError, OSError):
                    models = None
                return self.send_json(200, {"models": models})
            if path == "/api/chats":
                rows = db.execute("SELECT id,title,created_at FROM chats ORDER BY created_at DESC").fetchall()
                return self.send_json(200, [dict(row) for row in rows])
            if path == "/api/memories":
                rows = db.execute("SELECT id,content,created_at FROM memories ORDER BY id DESC").fetchall()
                return self.send_json(200, [dict(row) for row in rows])
            if path.startswith("/api/chats/") and path.endswith("/messages"):
                chat_id = path.removeprefix("/api/chats/").removesuffix("/messages").strip("/")
                rows = db.execute("SELECT role,content,created_at FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)).fetchall()
                return self.send_json(200, [dict(row) for row in rows])
            if path.startswith("/api/chats/") and path.endswith("/status"):
                chat_id = path.removeprefix("/api/chats/").removesuffix("/status").strip("/")
                row = db.execute("SELECT active_model,context_tokens,(context_summary!='') AS has_summary FROM chats WHERE id=?", (chat_id,)).fetchone()
                return self.send_json(200, dict(row) if row else {})
            if path.startswith("/api/chats/") and path.endswith("/artifact"):
                chat_id = path.removeprefix("/api/chats/").removesuffix("/artifact").strip("/")
                row = db.execute("SELECT title,content,updated_at FROM artifacts WHERE chat_id=?", (chat_id,)).fetchone()
                return self.send_json(200, dict(row) if row else {"title": "", "content": ""})
            static_files = {
                "/static/bootstrap.min.css": ("bootstrap.min.css", "text/css; charset=utf-8"),
                "/static/bootstrap.bundle.min.js": ("bootstrap.bundle.min.js", "text/javascript; charset=utf-8"),
                "/static/artifact_templates.js": ("artifact_templates.js", "text/javascript; charset=utf-8"),
            }
            if path in static_files:
                filename, content_type = static_files[path]
                data = (ROOT / "static" / filename).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                self.end_headers()
                return self.wfile.write(data)
            if path == "/" or path == "/index.html":
                data = (ROOT / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            return self.send_json(404, {"error": "No encontrado"})
        finally:
            db.close()

    def do_POST(self):
        try:
            body = self.read_json()
        except (ValueError, json.JSONDecodeError) as error:
            return self.send_json(400, {"error": str(error)})
        db = connect_db()
        try:
            if self.path == "/api/chats":
                chat_id = uuid.uuid4().hex
                db.execute("INSERT INTO chats(id,title,created_at) VALUES (?,?,?)", (chat_id, "Nueva conversación", int(time.time())))
                db.commit()
                return self.send_json(201, {"id": chat_id, "title": "Nueva conversación"})
            if self.path == "/api/memories":
                content = str(body.get("content", "")).strip()
                if not content:
                    return self.send_json(400, {"error": "Escribe un recuerdo primero."})
                cursor = db.execute("INSERT INTO memories(content,created_at) VALUES (?,?)", (content, int(time.time())))
                db.commit()
                return self.send_json(201, {"id": cursor.lastrowid, "content": content})
            if self.path.startswith("/api/chats/") and self.path.endswith("/artifact"):
                chat_id = self.path.removeprefix("/api/chats/").removesuffix("/artifact").strip("/")
                title = str(body.get("title", "Artefacto")).strip()[:100] or "Artefacto"
                content = str(body.get("content", ""))
                if len(content) > 1_000_000:
                    return self.send_json(400, {"error": "El artefacto supera 1 MB."})
                if not db.execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone():
                    return self.send_json(404, {"error": "Conversación no encontrada."})
                db.execute("INSERT INTO artifacts(chat_id,title,content,updated_at) VALUES (?,?,?,?) "
                           "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title,content=excluded.content,updated_at=excluded.updated_at",
                           (chat_id, title, content, int(time.time())))
                db.commit()
                return self.send_json(200, {"ok": True, "title": title})
            if self.path.startswith("/api/chats/") and self.path.endswith("/messages"):
                chat_id = self.path.removeprefix("/api/chats/").removesuffix("/messages").strip("/")
                prompt = str(body.get("content", "")).strip()
                requested_model = str(body.get("model", "")).strip()
                if not prompt or not requested_model:
                    return self.send_json(400, {"error": "Falta el mensaje o el modelo local."})
                chat = db.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
                if not chat:
                    return self.send_json(404, {"error": "Conversación no encontrada."})
                if chat["summary_after_id"] and invalid_continuity_note(chat["context_summary"]):
                    repaired_note = continuity_note(db, chat_id)
                    db.execute("UPDATE chats SET context_summary=? WHERE id=?", (repaired_note, chat_id))
                    db.commit()
                    chat = db.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
                model = chat["active_model"] if chat["active_model"] and chat["active_model"] == requested_model else requested_model
                now = int(time.time())
                db.execute("INSERT INTO messages(chat_id,role,content,created_at) VALUES (?,?,?,?)", (chat_id, "user", prompt, now))
                count = db.execute("SELECT COUNT(*) FROM messages WHERE chat_id=?", (chat_id,)).fetchone()[0]
                if count == 1:
                    db.execute("UPDATE chats SET title=? WHERE id=?", (prompt[:48] + ("…" if len(prompt) > 48 else ""), chat_id))
                memories = db.execute("SELECT content FROM memories ORDER BY id DESC LIMIT 12").fetchall()
                history = db.execute("SELECT id,role,content FROM messages WHERE chat_id=? AND id>? ORDER BY id", (chat_id, chat["summary_after_id"])).fetchall()
                db.commit()
                # Keep oversized conversations and saved memories from overwhelming a small local model.
                compacted_history = []
                history_chars = 0
                for row in reversed(history):
                    content = row["content"]
                    if row["role"] == "assistant":
                        content = re.sub(r"```[\s\S]*?(?:```|$)", "[código anterior omitido]", content)
                    content = content[-1800:]
                    if history_chars + len(content) > 8500:
                        remaining_chars = 8500 - history_chars
                        if remaining_chars >= 300:
                            content = content[-remaining_chars:]
                        else:
                            break
                    compacted_history.append({"role": row["role"], "content": content})
                    history_chars += len(content)
                    if len(compacted_history) >= 12:
                        break
                compacted_history.reverse()
                memory_text = "\n".join(f"- {row['content'][:300]}" for row in reversed(memories))
                system = ("Eres un asistente útil y versátil. Responde en español salvo que te pidan otro idioma. "
                          "Cuando la persona pida crear una página, herramienta o app web, entrega un artefacto completo y funcional en un único bloque ```html. "
                          "Incluye el documento entero. OBLIGATORIO: añade dentro del HTML un bloque <style> con CSS propio, atractivo, responsive y completo; nunca dejes la interfaz con estilos por defecto. "
                          "Diseña una interfaz con identidad visual clara: fondo trabajado, paleta coherente, jerarquía tipográfica, espacios generosos, tarjetas y botones personalizados, bordes redondeados y sombras sutiles. Usa CSS Grid o Flexbox; evita el aspecto de HTML sin formato, los botones nativos y los fondos blancos vacíos. "
                          "Incluye el JavaScript en el mismo archivo; usa clases Bootstrap 5 cuando ayuden; el panel añade Bootstrap localmente. "
                          "No dividas el resultado en varios archivos ni uses CDN, enlaces externos o recursos remotos. "
                          "Ve directo al artefacto y añade solo una explicación breve fuera del bloque.")
                if memory_text:
                    system += "Recuerdos guardados por la persona (úsalos como contexto y no inventes otros):\n" + memory_text
                if chat["context_summary"]:
                    system += "\n\nResumen de continuidad de mensajes anteriores (sigue el mismo hilo):\n" + chat["context_summary"]
                messages = [{"role": "system", "content": system}] + compacted_history
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                client_open = True
                def emit(event):
                    nonlocal client_open
                    if not client_open:
                        return
                    try:
                        self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        client_open = False
                emit({"type": "activity", "message": f"Preparando conversación y recuerdos en este iMac… · {model}"})
                answer_parts = []
                result = {}
                try:
                    emit({"type": "activity", "message": "Qwen3 está preparando la respuesta local…"})
                    with ollama_stream({"model": model, "messages": messages,
                                        "think": False,
                                        "options": {"num_ctx": CONTEXT_LIMIT, "num_predict": 1400}}) as stream:
                        for line in stream:
                            if not line.strip():
                                continue
                            chunk = json.loads(line)
                            piece = chunk.get("message", {}).get("content", "")
                            if piece:
                                answer_parts.append(piece)
                                emit({"type": "delta", "content": piece})
                            if chunk.get("done"):
                                result = chunk
                    answer = "".join(answer_parts).strip()
                    if not answer:
                        raise ValueError("El modelo no devolvió una respuesta.")
                except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
                    emit({"type": "error", "error": "No pude contactar el modelo local. Comprueba que Ollama esté abierto y que el modelo esté descargado. " + str(error)})
                    return
                db.execute("INSERT INTO messages(chat_id,role,content,created_at) VALUES (?,?,?,?)", (chat_id, "assistant", answer, int(time.time())))
                used_tokens = int(result.get("prompt_eval_count", 0)) + int(result.get("eval_count", 0))
                db.execute("UPDATE chats SET active_model=?,context_tokens=? WHERE id=?", (model, used_tokens, chat_id))
                db.commit()
                remaining = max(0, CONTEXT_LIMIT - used_tokens)
                next_model = None
                if remaining <= HANDOFF_MARGIN:
                    source_note = continuity_note(db, chat_id)
                    try:
                        available = ollama("/api/tags").get("models", [])
                        available_names = [item["name"] for item in available]
                        if model != "qwen3:4b" and "qwen3:4b" in available_names:
                            next_model = "qwen3:4b"
                    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
                        pass
                    if next_model:
                        emit({"type": "activity", "message": f"Pasando el hilo a {next_model} y conservando el contexto…"})
                        try:
                            summary_messages = [
                                {"role": "system", "content": (
                                    "Resume solo las solicitudes de la persona para dar continuidad a otro modelo. "
                                    "No escribas código, HTML, CSS ni agregues hechos. Devuelve texto breve, máximo 120 tokens."
                                )},
                                {"role": "user", "content": source_note}
                            ]
                            transfer = ollama("/api/chat", {
                                "model": next_model, "messages": summary_messages, "stream": False,
                                "options": {"num_ctx": CONTEXT_LIMIT, "num_predict": 150}, "keep_alive": "5m"
                            })
                            summary = transfer.get("message", {}).get("content", "").strip()
                            if invalid_continuity_note(summary):
                                summary = source_note
                        except (HTTPError, URLError, TimeoutError, OSError, ValueError, IndexError, KeyError):
                            next_model = None
                    else:
                        emit({"type": "activity", "message": "Compactando el hilo y manteniendo el modelo actual…"})
                    summary = summary if next_model else source_note
                    last_id = db.execute("SELECT MAX(id) FROM messages WHERE chat_id=?", (chat_id,)).fetchone()[0]
                    db.execute("UPDATE chats SET context_summary=?,active_model=?,summary_after_id=?,context_tokens=0 WHERE id=?",
                               (summary, next_model or model, last_id, chat_id))
                    db.commit()
                emit({"type": "done", "content": answer, "model": model, "used_tokens": used_tokens,
                      "remaining_tokens": remaining, "next_model": next_model, "handed_off": bool(next_model),
                      "context_reset": remaining <= HANDOFF_MARGIN})
                return
            return self.send_json(404, {"error": "No encontrado"})
        finally:
            db.close()

    def do_DELETE(self):
        if not self.path.startswith("/api/memories/"):
            return self.send_json(404, {"error": "No encontrado"})
        memory_id = self.path.removeprefix("/api/memories/")
        db = connect_db()
        try:
            db.execute("DELETE FROM memories WHERE id=?", (memory_id,))
            db.commit()
            return self.send_json(200, {"ok": True})
        finally:
            db.close()


if __name__ == "__main__":
    print("Asistente local listo en http://127.0.0.1:8000")
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
