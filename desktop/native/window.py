"""GTK and WebKit on the main loop. A single worker owns the unlocked database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit, parse_qs

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
gi.require_version("Soup", "3.0")
from gi.repository import Gtk, WebKit, GLib, Gio, Soup

from service import Desktop, Reply, MAX_BODY, error, result

ORIGIN = "aegis://app"
IDLE_SECONDS = 15 * 60
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; connect-src 'self' blob:; font-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
ASSETS = {".html": "text/html", ".css": "text/css", ".js": "text/javascript",
          ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2",
          ".woff": "font/woff", ".csv": "text/csv"}


def finish(request, reply):
    stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(reply.body))
    response = WebKit.URISchemeResponse.new(stream, len(reply.body))
    headers = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
    headers.append("Content-Security-Policy", CSP)
    headers.append("Cache-Control", "no-store")
    suffix = "; charset=utf-8" if reply.content_type.startswith("text/") else ""
    headers.append("Content-Type", reply.content_type + suffix)
    headers.append("X-Content-Type-Options", "nosniff")
    response.set_http_headers(headers)
    response.set_content_type(reply.content_type.split(";")[0])
    response.set_status(reply.status, None)
    request.finish_with_response(response)


def asset(directory, path):
    file = (directory / (path.lstrip("/") or "index.html")).resolve()
    if file.is_relative_to(directory) and file.suffix in ASSETS and file.is_file():
        return Reply(200, ASSETS[file.suffix], file.read_bytes())
    return error("Missing application resource.", 404)


def read_body(request):
    # Only the desktop adapter sends byte buffers. WebKit's scheme reader can
    # crash on file-backed multipart streams. Never ask for an unmarked body.
    if request.get_http_method() == "GET":
        return b""
    if request.get_http_headers().get_one("X-Aegis-Bytes") != "1":
        raise ValueError("Unsupported request")
    stream = request.get_http_body()
    data = bytearray()
    while stream:
        chunk = stream.read_bytes(65536, None).get_data()
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_BODY:
            raise ValueError("Request too large")
    return bytes(data)


class Aegis(Gtk.Application):
    def __init__(self, root, data, **kwargs):
        super().__init__(application_id="dev.draveniq.Aegis", **kwargs)
        self.root, self.data = root, data
        self.window = self.view = self.service = self.dialog = None
        self.selected = None
        self.unlocked = False
        self.last_activity = time.clock_gettime(time.CLOCK_BOOTTIME)
        self.worker = ThreadPoolExecutor(1, "aegis-vault")

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="Aegis")
        self.window.set_icon_name("dev.draveniq.Aegis")
        self.window.set_default_size(1240, 820)
        self.window.set_size_request(760, 540)
        self.window.set_child(Gtk.Spinner(spinning=True, width_request=30, height_request=30,
                                          halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER))
        for control, signal in [(Gtk.EventControllerMotion(), "motion"),
                                (Gtk.EventControllerKey(), "key-pressed"),
                                (Gtk.GestureClick(), "pressed"),
                                (Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES), "scroll")]:
            control.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            control.connect(signal, self.activity)
            self.window.add_controller(control)
        shortcut = Gio.SimpleAction.new("lock", None)
        shortcut.connect("activate", lambda *_: self.lock())
        self.add_action(shortcut)
        self.set_accels_for_action("app.lock", ["<Control>l"])
        self.window.present()
        GLib.timeout_add_seconds(5, self.check_idle)
        self.submit(lambda: Desktop(self.root, self.data), self.ready)

    def submit(self, function, then):
        def schedule(future):
            GLib.idle_add(then, future)
        self.worker.submit(function).add_done_callback(schedule)

    def ready(self, future):
        try:
            self.service = future.result()
        except Exception as exc:
            from vault import VaultError
            message = str(exc) if isinstance(exc, VaultError) else (
                "Aegis could not start. Check your installation and local storage permissions."
            )
            print("Aegis startup:", type(exc).__name__, file=sys.stderr)
            self.window.set_child(Gtk.Label(label=message, wrap=True))
            return
        self.new_view()

    def new_view(self):
        self.selected = None
        context = WebKit.WebContext.new()
        context.register_uri_scheme("aegis", self.request)
        security = context.get_security_manager()
        security.register_uri_scheme_as_secure("aegis")
        security.register_uri_scheme_as_cors_enabled("aegis")
        security.register_uri_scheme_as_display_isolated("aegis")
        self.view = WebKit.WebView(web_context=context,
                                   network_session=WebKit.NetworkSession.new_ephemeral())
        settings = self.view.get_settings()
        settings.set_enable_developer_extras(False)
        settings.set_enable_media(False)
        settings.set_javascript_can_open_windows_automatically(False)
        self.view.connect("decide-policy", self.policy)
        self.view.connect("permission-request", lambda _, req: (req.deny(), True)[1])
        self.view.connect("context-menu", lambda *_: True)
        self.view.connect("web-process-terminated", self.terminated)
        self.window.set_child(self.view)
        self.view.load_uri(ORIGIN + "/")
        self.view.grab_focus()

    def activity(self, *_):
        self.last_activity = time.clock_gettime(time.CLOCK_BOOTTIME)
        return False

    def check_idle(self):
        if self.unlocked and time.clock_gettime(time.CLOCK_BOOTTIME) - self.last_activity >= IDLE_SECONDS:
            self.lock()
        return True

    def terminated(self, view, reason):
        if self.view == view:
            self.lock(failed=True)

    def lock(self, failed=False):
        if not self.view:
            return
        self.unlocked = False
        self.view.stop_loading()
        self.view = self.selected = None
        if self.dialog:
            self.dialog.cancel()
            self.dialog = None
        self.window.set_child(Gtk.Label(label="Locking Aegis…"))
        # A previous request may already have committed. Drain the serial queue
        # before disposing the connection. Never replay a write on reload.
        def locked(future):
            if failed or future.exception():
                self.window.set_child(Gtk.Label(label="Aegis stopped. Reopen it and check your last entry."))
            else:
                self.new_view()
        self.submit(self.service.vault.lock, locked)

    def policy(self, view, decision, kind):
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if uri.split("#", 1)[0] == ORIGIN + "/":
                return False
        elif kind == WebKit.PolicyDecisionType.RESPONSE:
            if decision.get_response().get_uri().startswith(ORIGIN + "/"):
                return False
        decision.ignore()
        return True

    def request(self, req):
        try:
            if not self.view or req.get_web_view() != self.view or not req.get_uri().startswith(ORIGIN + "/"):
                return finish(req, error("Unsupported origin.", 403))
            parts = urlsplit(req.get_uri())
            path, method = parts.path, req.get_http_method()
            if not path.startswith(("/desktop/", "/api/")):
                return finish(req, asset(self.root / "web", path) if method == "GET" else error("Invalid method.", 405))
            if method == "POST" and path == "/desktop/lock":
                finish(req, result({}))
                return self.lock()
            if method == "POST" and path in ("/desktop/choose", "/desktop/backup", "/desktop/export"):
                return self.choose(req, path, parse_qs(parts.query).get("ext", [""])[0])
            self.dispatch(req, chosen=self.selected if path == "/desktop/restore" else None)
        except (ValueError, GLib.Error):
            finish(req, error("Invalid request or file exceeds 8 MiB.", 413))
        except Exception as exc:
            print("Aegis view:", type(exc).__name__, file=sys.stderr)
            finish(req, error("Unable to load this request.", 500))

    def dispatch(self, req, chosen=None):
        method = req.get_http_method()
        uri = req.get_uri()[len(ORIGIN):]
        headers = req.get_http_headers()
        media = headers.get_one("Content-Type") or ""
        key = headers.get_one("Idempotency-Key") or ""
        body = read_body(req)

        def complete(future):
            if req.get_web_view() != self.view or not self.view:
                return
            reply = future.result() if not future.exception() else error("Unable to finish.", 500)
            if uri in ("/desktop/create", "/desktop/unlock") and reply.status == 200:
                self.unlocked = True
                self.last_activity = time.clock_gettime(time.CLOCK_BOOTTIME)
                self.selected = None
            if uri == "/desktop/restore" and reply.status == 200:
                self.selected = None
            finish(req, reply)
        self.submit(lambda: self.service.handle(method, uri, body, media, key, chosen=chosen), complete)

    def choose(self, req, path, ext):
        opening = path == "/desktop/choose"
        if self.dialog or opening == self.unlocked:
            return finish(req, error("Close the open dialog or check the vault lock.", 409))
        backup = path == "/desktop/backup"
        if not opening and not backup and ext not in {"csv", "pdf", "yaml", "json"}:
            return finish(req, error("Unsupported export format."))
        dialog = Gtk.FileDialog()
        self.dialog = Gio.Cancellable()
        if opening:
            self.selected = None
            dialog.set_title("Choose an encrypted Aegis backup")
            filter_ = Gtk.FileFilter()
            filter_.set_name("Aegis backup")
            filter_.add_pattern("*.aegis")
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(filter_)
            dialog.set_filters(filters)
        else:
            dialog.set_title("Save encrypted backup" if backup else "Save unencrypted export")
            name = datetime.now().strftime("Aegis-%Y-%m-%d-%H%M%S")
            dialog.set_initial_name(name + (".aegis" if backup else "." + ext))

        def selection(source, task):
            if self.view != req.get_web_view() or not self.view:
                return
            self.dialog = None
            try:
                file = (source.open_finish if opening else source.save_finish)(task)
                if not file.get_path():
                    return finish(req, error("Choose a local file."))
                dest = Path(file.get_path())
                if opening:
                    self.selected = dest
                    return finish(req, result({"name": dest.name}))
                suffix = ".aegis" if backup else "." + ext
                if not dest.name.endswith(suffix):
                    dest = dest.with_name(dest.name + suffix)
                self.dispatch(req, dest)
            except GLib.Error:
                finish(req, result({"cancelled": True}))
            except ValueError:
                finish(req, error("This file exceeds the size limit."))
        (dialog.open if opening else dialog.save)(self.window, self.dialog, selection)

    def do_shutdown(self):
        if self.service:
            self.worker.submit(self.service.close)
        self.worker.shutdown(wait=True)
        Gtk.Application.do_shutdown(self)
