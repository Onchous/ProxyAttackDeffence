import argparse
import base64
import hmac
import html
import json
import os
import secrets
import socket
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit


CONFIG_PATH = "config/config.json"
RULES_PATH = "config/rules.json"
REQUIRED_UI_PORT = 10005
MAX_FORM_BYTES = 16 * 1024
MAX_PATTERN_LENGTH = 1024


class RuleRepository:
    def __init__(self, config_path=CONFIG_PATH, rules_path=RULES_PATH):
        self.config_path = config_path
        self.rules_path = rules_path
        self._lock = threading.RLock()

    def config(self):
        with open(self.config_path, "r", encoding="utf-8") as file:
            return json.load(file)

    def services(self):
        services = self.config().get("services", [])
        return [
            service
            for service in services
            if isinstance(service, dict)
            and isinstance(service.get("name"), str)
            and service["name"]
        ]

    def ui_settings(self):
        ui = self.config().get("global_config", {}).get("ui", {})
        username = ui.get("username")
        password = ui.get("password")
        port = ui.get("listen_port")
        host = ui.get("listen_host", "0.0.0.0")
        if not isinstance(username, str) or not username:
            raise ValueError("global_config.ui.username must be set")
        if not isinstance(password, str) or not password:
            raise ValueError("global_config.ui.password must be set")
        if port != REQUIRED_UI_PORT:
            raise ValueError(
                f"global_config.ui.listen_port must be {REQUIRED_UI_PORT}"
            )
        if not isinstance(host, str) or not host:
            raise ValueError("global_config.ui.listen_host must be set")
        return {"username": username, "password": password, "port": port, "host": host}

    def _read_unlocked(self):
        try:
            with open(self.rules_path, "r", encoding="utf-8") as file:
                payload = json.load(file)
        except FileNotFoundError:
            payload = {"version": 1, "services": {}}
        if not isinstance(payload, dict):
            raise ValueError("rules file must contain an object")
        services = payload.setdefault("services", {})
        if not isinstance(services, dict):
            raise ValueError("rules.services must be an object")
        payload["version"] = 1
        return payload

    def read(self):
        with self._lock:
            return self._read_unlocked()

    def _write_unlocked(self, payload):
        directory = os.path.dirname(os.path.abspath(self.rules_path))
        os.makedirs(directory, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=".rules-", suffix=".json", dir=directory, text=True
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(payload, file, indent=2, ensure_ascii=False)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.rules_path)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise

    def _ensure_service(self, service):
        names = {entry["name"] for entry in self.services()}
        if service not in names:
            raise ValueError("unknown service")

    def add(self, service, pattern):
        pattern = pattern.strip()
        self._ensure_service(service)
        if not pattern:
            raise ValueError("pattern must not be empty")
        if len(pattern) > MAX_PATTERN_LENGTH:
            raise ValueError(f"pattern is longer than {MAX_PATTERN_LENGTH} characters")
        if "\r" in pattern or "\n" in pattern:
            raise ValueError("pattern must fit on one line")
        with self._lock:
            payload = self._read_unlocked()
            entries = payload["services"].setdefault(service, [])
            if any(entry.get("pattern", "").casefold() == pattern.casefold() for entry in entries):
                raise ValueError("this pattern already exists")
            rule = {"id": secrets.token_hex(8), "pattern": pattern, "enabled": True}
            entries.append(rule)
            self._write_unlocked(payload)
            return rule

    def toggle(self, service, rule_id):
        self._ensure_service(service)
        with self._lock:
            payload = self._read_unlocked()
            for rule in payload["services"].get(service, []):
                if rule.get("id") == rule_id:
                    rule["enabled"] = not bool(rule.get("enabled", True))
                    self._write_unlocked(payload)
                    return rule
        raise ValueError("rule not found")

    def delete(self, service, rule_id):
        self._ensure_service(service)
        with self._lock:
            payload = self._read_unlocked()
            entries = payload["services"].get(service, [])
            remaining = [entry for entry in entries if entry.get("id") != rule_id]
            if len(remaining) == len(entries):
                raise ValueError("rule not found")
            payload["services"][service] = remaining
            self._write_unlocked(payload)


NOTICES = {
    "added": "Правило добавлено и уже применяется.",
    "toggled": "Состояние правила изменено.",
    "deleted": "Правило удалено.",
}


def route_status(service):
    def reachable(host, port):
        try:
            with socket.create_connection((host, int(port)), timeout=0.35):
                return True
        except (OSError, TypeError, ValueError):
            return False

    listen_port = service.get("listen_port")
    target_port = service.get("target_port")
    target_ip = service.get("target_ip")
    status = {
        "target": reachable(target_ip, target_port),
        "proxy": reachable("proxy", listen_port),
        "nginx": reachable("nginx", listen_port),
    }
    status["ready"] = all(status.values())
    return status


def render_page(repository, selected, csrf_token, notice=None, error=None):
    services = repository.services()
    names = [service["name"] for service in services]
    if selected not in names:
        selected = names[0] if names else ""
    rules = repository.read().get("services", {}).get(selected, [])

    statuses = {service["name"]: route_status(service) for service in services}
    service_links = []
    for service in services:
        status = statuses[service["name"]]
        readiness = "защищён" if status["ready"] else "маршрут не готов"
        readiness_class = "ready" if status["ready"] else "not-ready"
        service_links.append(
            f'<a class="service {"active" if service["name"] == selected else ""}" '
            f'href="/?service={quote(service["name"])}">'
            f'<span>{html.escape(service["name"])}<em class="{readiness_class}">● {readiness}</em></span>'
            f'<small>{"HTTP" if service.get("http") else "TCP"} · :{int(service.get("listen_port", 0))}</small>'
            "</a>"
        )
    service_links = "".join(service_links)

    rows = []
    for rule in rules:
        rule_id = html.escape(str(rule.get("id", "")), quote=True)
        pattern = html.escape(str(rule.get("pattern", "")))
        enabled = bool(rule.get("enabled", True))
        state = "Включено" if enabled else "Выключено"
        rows.append(
            f'<article class="rule {"" if enabled else "disabled"}">'
            f'<div><code>{pattern}</code><span class="state">{state}</span></div>'
            '<div class="actions">'
            '<form method="post" action="/rules/toggle">'
            f'<input type="hidden" name="csrf" value="{csrf_token}">'
            f'<input type="hidden" name="service" value="{html.escape(selected, quote=True)}">'
            f'<input type="hidden" name="rule_id" value="{rule_id}">'
            f'<button class="secondary" type="submit">{"Выключить" if enabled else "Включить"}</button>'
            '</form>'
            '<form method="post" action="/rules/delete">'
            f'<input type="hidden" name="csrf" value="{csrf_token}">'
            f'<input type="hidden" name="service" value="{html.escape(selected, quote=True)}">'
            f'<input type="hidden" name="rule_id" value="{rule_id}">'
            '<button class="danger" type="submit">Удалить</button>'
            '</form></div></article>'
        )

    if not rows:
        rows.append('<div class="empty">Для этого сервиса пока нет правил.</div>')

    alert = ""
    if notice in NOTICES:
        alert = f'<div class="alert success">{NOTICES[notice]}</div>'
    elif error:
        alert = f'<div class="alert error">{html.escape(error)}</div>'

    disabled = "" if selected else "disabled"
    selected_escaped = html.escape(selected, quote=True)
    return f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CTF Proxy Rules</title>
  <style>
    :root {{ color-scheme: dark; --bg:#0b0d12; --panel:#151922; --line:#2a3040; --text:#edf1f7; --muted:#99a3b5; --accent:#7c5cff; --danger:#ff5d73; --ok:#38d996; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; min-height:100vh; background:radial-gradient(circle at 15% 0,#1d1738 0,transparent 35%),var(--bg); color:var(--text); font:15px/1.45 Inter,ui-sans-serif,system-ui,sans-serif; }}
    header {{ display:flex; justify-content:space-between; align-items:center; padding:24px 30px; border-bottom:1px solid var(--line); background:rgba(11,13,18,.82); backdrop-filter:blur(16px); }}
    h1 {{ margin:0; font-size:20px; letter-spacing:.02em; }}
    header p {{ margin:3px 0 0; color:var(--muted); font-size:13px; }}
    .live {{ color:var(--ok); font-weight:700; font-size:13px; }}
    .layout {{ display:grid; grid-template-columns:260px minmax(0,1fr); min-height:calc(100vh - 90px); }}
    aside {{ padding:22px 16px; border-right:1px solid var(--line); }}
    aside h2 {{ margin:0 10px 12px; color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.14em; }}
    .service {{ display:flex; justify-content:space-between; gap:12px; padding:12px; margin:4px 0; color:var(--text); text-decoration:none; border:1px solid transparent; border-radius:12px; }}
    .service:hover {{ background:#191e29; }} .service.active {{ background:#211b3c; border-color:#4e3ba1; }}
    .service span {{ display:grid; gap:3px; }} .service small {{ color:var(--muted); white-space:nowrap; }}
    .service em {{ font-size:10px; font-style:normal; font-weight:700; }} .service em.ready {{ color:var(--ok); }} .service em.not-ready {{ color:var(--danger); }}
    main {{ width:min(940px,100%); padding:34px; }}
    .title-row {{ display:flex; justify-content:space-between; gap:20px; align-items:end; margin-bottom:22px; }}
    h2 {{ margin:0; font-size:27px; }} .subtitle {{ color:var(--muted); margin:5px 0 0; }}
    .card {{ background:rgba(21,25,34,.92); border:1px solid var(--line); border-radius:18px; padding:22px; box-shadow:0 20px 70px rgba(0,0,0,.24); }}
    .add {{ display:grid; grid-template-columns:minmax(0,1fr) auto; gap:10px; }}
    input[type=text] {{ width:100%; min-height:46px; padding:0 14px; color:var(--text); background:#0f1219; border:1px solid #343b4e; border-radius:11px; outline:none; font:15px ui-monospace,SFMono-Regular,Consolas,monospace; }}
    input[type=text]:focus {{ border-color:var(--accent); box-shadow:0 0 0 3px rgba(124,92,255,.16); }}
    button {{ min-height:40px; padding:0 16px; border:0; border-radius:10px; color:white; background:var(--accent); font-weight:700; cursor:pointer; }}
    button:hover {{ filter:brightness(1.1); }} button.secondary {{ background:#2b3242; }} button.danger {{ color:#ffacb7; background:#3a1d27; }}
    .hint {{ margin:12px 2px 0; color:var(--muted); font-size:13px; }}
    .rules {{ display:grid; gap:10px; margin-top:18px; }}
    .rule {{ display:flex; justify-content:space-between; align-items:center; gap:20px; padding:15px 16px; background:#10141c; border:1px solid var(--line); border-radius:13px; }}
    .rule.disabled {{ opacity:.55; }} code {{ color:#dacfff; font-size:15px; }} .state {{ margin-left:12px; color:var(--muted); font-size:12px; }}
    .actions {{ display:flex; gap:8px; }} .actions form {{ margin:0; }}
    .empty {{ padding:30px; text-align:center; color:var(--muted); border:1px dashed #343b4e; border-radius:13px; }}
    .alert {{ margin:0 0 16px; padding:11px 14px; border-radius:10px; }} .alert.success {{ color:#aaf3d2; background:#123528; }} .alert.error {{ color:#ffc0c9; background:#431d28; }}
    @media (max-width:760px) {{ .layout {{ grid-template-columns:1fr; }} aside {{ border-right:0; border-bottom:1px solid var(--line); }} main {{ padding:22px 16px; }} .add {{ grid-template-columns:1fr; }} .rule {{ align-items:flex-start; flex-direction:column; }} }}
  </style>
</head>
<body>
  <header><div><h1>CTF Proxy Rules</h1><p>Декларативная фильтрация входящего трафика</p></div><div class="live">● применяются сразу</div></header>
  <div class="layout">
    <aside><h2>Сервисы из config.json</h2>{service_links or '<div class="empty">Нет сервисов</div>'}</aside>
    <main>
      <div class="title-row"><div><h2>{html.escape(selected) if selected else 'Правила'}</h2><p class="subtitle">Совпадение в URL, headers, cookies и body</p></div></div>
      {alert}
      <section class="card">
        <form class="add" method="post" action="/rules/add">
          <input type="hidden" name="csrf" value="{csrf_token}">
          <input type="hidden" name="service" value="{selected_escaped}">
          <input type="text" name="pattern" maxlength="{MAX_PATTERN_LENGTH}" placeholder="Например: login или ../" autocomplete="off" required {disabled}>
          <button type="submit" {disabled}>Добавить правило</button>
        </form>
        <p class="hint">Регистр не учитывается. URL-encoding раскрывается до четырёх раз. Заблокированный HTTP-запрос получает <strong>404 Error</strong>.</p>
        <div class="rules">{''.join(rows)}</div>
      </section>
    </main>
  </div>
</body>
</html>"""


class RulesHandler(BaseHTTPRequestHandler):
    repository = None
    csrf_token = ""

    def _security_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        )

    def _send(self, status, body, content_type="text/plain; charset=utf-8", extra=None):
        encoded = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self._security_headers()
        for name, value in extra or []:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(encoded)

    def _authorized(self):
        settings = self.repository.ui_settings()
        expected = "Basic " + base64.b64encode(
            f'{settings["username"]}:{settings["password"]}'.encode("utf-8")
        ).decode("ascii")
        supplied = self.headers.get("Authorization", "")
        return hmac.compare_digest(supplied, expected)

    def _require_auth(self):
        if self._authorized():
            return True
        self._send(
            401,
            "Authentication required",
            extra=[("WWW-Authenticate", 'Basic realm="ctf_proxy rules", charset="UTF-8"')],
        )
        return False

    def _form(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("invalid content length") from error
        if length <= 0 or length > MAX_FORM_BYTES:
            raise ValueError("invalid form size")
        content_type = self.headers.get("Content-Type", "")
        if not content_type.startswith("application/x-www-form-urlencoded"):
            raise ValueError("unsupported content type")
        values = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
        return {key: entries[-1] for key, entries in values.items()}

    def _redirect(self, service, notice=None, error=None):
        query = {"service": service}
        if notice:
            query["notice"] = notice
        if error:
            query["error"] = error
        self.send_response(303)
        self.send_header("Location", "/?" + urlencode(query))
        self._security_headers()
        self.end_headers()

    def do_GET(self):
        route = urlsplit(self.path)
        if route.path == "/healthz":
            self._send(200, "ok\n")
            return
        if not self._require_auth():
            return
        if route.path == "/api/state":
            services = []
            for service in self.repository.services():
                services.append(
                    {
                        "name": service["name"],
                        "http": bool(service.get("http")),
                        "listen_port": service.get("listen_port"),
                        "route": route_status(service),
                    }
                )
            payload = {"services": services, "rules": self.repository.read()}
            self._send(
                200,
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                "application/json; charset=utf-8",
            )
            return
        if route.path != "/":
            self._send(404, "Not found\n")
            return
        query = parse_qs(route.query)
        selected = query.get("service", [""])[-1]
        notice = query.get("notice", [None])[-1]
        error = query.get("error", [None])[-1]
        page = render_page(
            self.repository, selected, self.csrf_token, notice=notice, error=error
        )
        self._send(200, page, "text/html; charset=utf-8")

    def do_POST(self):
        if not self._require_auth():
            return
        route = urlsplit(self.path).path
        try:
            form = self._form()
            if not hmac.compare_digest(form.get("csrf", ""), self.csrf_token):
                raise ValueError("invalid CSRF token")
            service = form.get("service", "")
            if route == "/rules/add":
                self.repository.add(service, form.get("pattern", ""))
                self._redirect(service, notice="added")
            elif route == "/rules/toggle":
                self.repository.toggle(service, form.get("rule_id", ""))
                self._redirect(service, notice="toggled")
            elif route == "/rules/delete":
                self.repository.delete(service, form.get("rule_id", ""))
                self._redirect(service, notice="deleted")
            else:
                self._send(404, "Not found\n")
        except ValueError as error:
            self._redirect(locals().get("service", ""), error=str(error))

    def log_message(self, message, *args):
        print(f"rules-ui {self.address_string()} {message % args}")


def main():
    parser = argparse.ArgumentParser(description="Local UI for ctf_proxy string rules")
    parser.add_argument("--config", default=CONFIG_PATH)
    parser.add_argument("--rules", default=RULES_PATH)
    args = parser.parse_args()

    repository = RuleRepository(args.config, args.rules)
    settings = repository.ui_settings()
    RulesHandler.repository = repository
    RulesHandler.csrf_token = secrets.token_urlsafe(32)
    server = ThreadingHTTPServer((settings["host"], settings["port"]), RulesHandler)
    print(f'rules-ui listening on {settings["host"]}:{settings["port"]}')
    server.serve_forever()


if __name__ == "__main__":
    main()
