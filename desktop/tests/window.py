"""Exercise the extracted GTK/WebKit application with a disposable profile.

Run with /usr/bin/python3 -IB desktop/tests/window.py APP_ROOT EVIDENCE_DIR.
No fixture logic is present in the package. The automated test substitutes
the selected paths at the Gtk.FileDialog boundary and supplies CSV bytes.
"""
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

root = Path(sys.argv[1]).resolve(strict=True)
evidence = Path(sys.argv[2]).resolve()
os.umask(0o077)
if len(sys.argv) == 3:
    evidence.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="aegis-window-") as td:
        for phase in ("create", "reopen", "restore", "pages", "preview", "dates"):
            subprocess.run([sys.executable, "-IBu", str(Path(__file__).resolve()),
                            str(root), str(evidence), td, phase], check=True, timeout=90)
    sys.exit(0)

profile, phase = Path(sys.argv[3]).resolve(strict=True), sys.argv[4]
assert profile.name.startswith("aegis-window-")
sys.path[:0] = [str(root / "vendor"), str(root / "backend"), str(root)]
from window import Aegis, GLib, Gio, WebKit, Gtk, ORIGIN
os.environ["TZ"] = "Asia/Bangkok"
time.tzset()
password = "synthetic test only – กขค"
today = date.today().isoformat()


class SelectedFile:
    def set_title(self, title): pass
    def set_filters(self, filters): pass
    def set_initial_name(self, name):
        self.path = profile / ("picked" + Path(name).suffix)

    def save(self, parent, cancel, call):
        GLib.idle_add(call, self, None)

    def open(self, parent, cancel, call):
        self.path = profile / "picked.aegis"
        GLib.idle_add(call, self, None)

    def save_finish(self, result):
        return Gio.File.new_for_path(str(self.path))

    open_finish = save_finish


Gtk.FileDialog = SelectedFile


class Check(Aegis):
    passed = False

    def do_activate(self):
        self.errors = []
        self.calls = []
        super().do_activate()
        GLib.timeout_add(40, self.exercise)

    def dispatch(self, req, chosen=None):
        self.calls.append((req.get_http_method(), req.get_path()))
        super().dispatch(req, chosen)

    def ready(self, future):
        future.result()
        super().ready(future)
        original = self.service.handle

        def audit(method, uri, *args, **kwargs):
            answer = original(method, uri, *args, **kwargs)
            if answer.status >= 400 and uri != "/desktop/unlock":
                self.errors.append((uri.split("?")[0], answer.status, answer.body[:110]))
            return answer
        self.service.handle = audit

    def tick(self, ms=100):
        loop = GLib.MainLoop()
        GLib.timeout_add(ms, loop.quit)
        loop.run()

    def wait(self, condition, label="condition", timeout=10):
        stop = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > stop:
                raise AssertionError("Timeout at " + label)
            self.tick(65)

    def js(self, expr):
        out = []
        def done(view, res):
            try:
                out.append(view.evaluate_javascript_finish(res).to_string())
            except Exception as e:
                out.append(e)
        self.view.evaluate_javascript(expr, -1, None, None, None, done)
        self.wait(lambda: out, "JS result", 4)
        if isinstance(out[0], Exception):
            raise out[0]
        return out[0]

    def until(self, condition):
        self.wait(lambda: self.view and self.js("!!(" + condition + ")") == "true", condition)

    def text(self, expected):
        self.until("document.body.innerText.includes(" + json.dumps(expected) + ")")

    def snap(self, name):
        self.tick(420)
        out = []
        def done(view, res):
            texture = view.get_snapshot_finish(res)
            out.append(texture.save_to_png(str(evidence / (name + ".png"))))
        self.view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE, None, done)
        self.wait(lambda: out, "snapshot")
        assert out[0]

    def click(self, selector):
        query = 'document.querySelector(' + json.dumps(selector) + ')'
        self.until(query + " && !" + query + ".disabled")
        self.js(query + ".click()")

    def button(self, text):
        query = "[...document.querySelectorAll('button')].find(e => e.textContent.trim() === " + json.dumps(text) + ")"
        self.until(query + " && !" + query + ".disabled")
        self.js(query + ".click()")

    def fill(self, selector, value):
        self.js("""((selector, value) => {
          const el = document.querySelector(selector);
          Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el, value);
          el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", {bubbles: true}));
        })(""" + json.dumps(selector) + "," + json.dumps(value) + ")")

    def go(self, route, label):
        self.click('.d-rail a[href="#' + route + '"]')
        self.until("document.querySelector('.d-content h1')?.innerText.includes(" + json.dumps(label) + ")")
        self.tick(360)
        assert self.js("document.querySelector('.d-content').scrollWidth-document.querySelector('.d-content').clientWidth") == "0", route
        print("screen", label)

    def sign_in(self):
        self.text("Welcome back")
        self.fill("#vault-pass", password)
        self.button("Unlock Aegis")
        self.text("Recent transactions")

    def entry(self, amount, kind, description):
        self.click(".d-overview-head a")
        self.until("document.querySelector('[role=dialog] input[type=number]')")
        self.fill("[role=dialog] input[type=number]", amount)
        self.fill("[role=dialog] select", kind)
        self.fill("[role=dialog] input[placeholder*=food]", "food")
        self.fill("[role=dialog] textarea", description)
        assert self.js("document.querySelector('[role=dialog] input[type=date]').value") == today
        self.click("[role=dialog] button[type=submit]")
        self.until("!document.querySelector('[role=dialog]')")
        self.text(description)
        self.go("/", "Overview")
        self.text(description)

    def create(self):
        self.text("Create your vault")
        self.snap("first-run")
        self.fill("#vault-pass", password)
        self.fill("[name=again]", "mismatched password")
        self.button("Create vault")
        self.text("don’t match")
        assert not self.service.vault.exists
        self.fill("[name=again]", password)
        self.button("Create vault")
        self.text("Start your ledger")
        self.snap("empty")
        self.entry("1000.00", "income", "Client payment")
        self.entry("125.25", "expense", "อาหารกลางวัน")
        self.text("874.75")
        self.snap("overview")
        self.button("Back up")
        self.wait(lambda: (profile / "picked.aegis").exists(), "backup")
        self.text("Encrypted backup saved")
        self.go("/budgets", "Budgets")
        self.button("New Budget")
        self.until("document.querySelector('[role=dialog] input[type=number]')")
        self.fill("[role=dialog] input[placeholder='e.g. Monthly Food Budget']", "Meals")
        self.fill("[role=dialog] input[placeholder='e.g. food']", "food")
        self.fill("[role=dialog] input[type=number]", "500")
        self.click("[role=dialog] button[type=submit]")
        self.until("!document.querySelector('[role=dialog]')")
        self.text("Meals")
        self.text("125.25")
        self.snap("budgets")
        self.go("/reports", "Reports")
        self.text("874.75")
        for ext in ["CSV", "PDF"]:
            self.button(ext)
            self.wait(lambda: (profile / ("picked." + ext.lower())).exists(), ext + " export")
        assert "อาหารกลางวัน" in (profile / "picked.csv").read_text()
        pdf = subprocess.check_output(["pdftotext", str(profile / "picked.pdf"), "-"], text=True)
        assert "THB 874.75" in pdf and "THB 1,000.00" in pdf and "$" not in pdf
        self.go("/transactions", "Transactions")
        csv = "date,type,amount,description,category\n" + today + ",expense,10.00,Bus fare,transit\n"
        self.js("""(() => {
          const input = document.querySelector('input[type=file]');
          const transfer = new DataTransfer();
          transfer.items.add(new File([""" + json.dumps(csv) + """], "aegis.csv", {type:"text/csv"}));
          input.files = transfer.files;
          input.dispatchEvent(new Event('change',{bubbles:true}));
        })()""")
        self.text("Import 1 Transaction")
        self.button("Import 1 Transaction")
        self.until("!document.querySelector('[role=dialog]')")
        self.text("Bus fare")
        self.go("/", "Overview")
        self.text("864.75")
        self.snap("with-import")
        print("UI create, ledger, budget, report exports and CSV import passed")

    def reopen(self):
        self.text("Welcome back")
        self.fill("#vault-pass", "incorrect value")
        self.button("Unlock Aegis")
        self.text("passphrase is incorrect")
        assert self.service.vault.user is None
        self.sign_in()
        self.text("864.75")
        self.text("Bus fare")
        for route, title in [("views", "Personal Overview"), ("savings", "Savings Goals"),
                             ("debts", "Debt Tracker"), ("investments", "Investments"),
                             ("trips", "Trips"), ("calendar", "Calendar Planner"),
                             ("plans", "Plans & Goals"), ("gantt", "Gantt Chart"),
                             ("cashflow", "See the dates"), ("settings", "Vault & backups")]:
            self.go("/" + route, title)
            if route == "views":
                self.text("864.75")
                assert "Build with AI" not in self.js("document.body.innerText")
            if route == "investments":
                self.button("Add Holding")
                self.text("Exchange and ticker")
                self.button("Cancel")
                self.until("!document.querySelector('[role=dialog]')")
        self.go("/", "Overview")
        self.click(".aegis-theme-toggle")
        self.until("document.body.classList.contains('theme-horizon-dark')")
        self.snap("dark")
        self.button("Lock")
        self.wait(lambda: self.view is not None and self.service.vault.user is None, "lock")
        self.text("Welcome back")
        self.sign_in()
        self.text("864.75")
        self.last_activity = time.clock_gettime(time.CLOCK_BOOTTIME) - 901
        self.check_idle()
        self.wait(lambda: self.view is not None and self.service.vault.user is None, "idle")
        self.text("Welcome back")
        print("UI reopen, pages, theme, wrong key, manual and idle locks passed")

    def restore(self):
        self.text("Welcome back")
        self.button("Restore from backup")
        self.text("picked.aegis")
        self.fill("#vault-pass", password)
        self.click("input[type=checkbox]")
        self.button("Restore vault")
        self.text("Restored.")
        self.sign_in()
        self.text("874.75")
        self.text("อาหารกลางวัน")
        assert "Bus fare" not in self.js("document.body.innerText")
        assert len(list((profile / "vault").glob("before-restore-*.aegis"))) == 1
        print("UI restoration and preservation of the previous vault passed")

    def pages(self):
        self.sign_in()
        self.text("874.75")
        self.js("""(() => {
          const rows = Array.from({length:501}, (_, i) => ({
            date: '""" + today + """', category:'test', type:'expense',
            description:'Large import '+i, amount:1.25
          }));
          fetch('/api/transactions/import/confirm', {
            method:'POST', body:JSON.stringify({rows}), headers:{'Content-Type':'application/json'}
          }).then(r => r.json()).then(r => window.fixtureCount=r.imported);
        })()""")
        self.until("window.fixtureCount === 501")
        self.go("/transactions", "Transactions")
        self.text("50+ shown")
        for index in range(2, 12):
            self.button("Load 50 more")
            self.text((str(index * 50) + "+ shown") if index < 11 else "503 shown")
        self.until("document.querySelectorAll('.d-content table tbody tr').length === 503")
        assert self.js("new Set([...document.querySelectorAll('.d-content table tbody tr')].map(r=>r.textContent)).size") == "503"
        print("UI pagination retained 503 distinct same-day transactions")

    def dates(self):
        # Move the client clock only. January 1 at 00:15 in Bangkok is still
        # December 31 in UTC. The system clock and existing records stay intact.
        self.text("Create your vault")
        utc = self.js("""(() => {
          const Clock = Date;
          const shift = new Clock(2027, 0, 1, 0, 15).getTime() - Clock.now();
          window.Date = class extends Clock {
            constructor(...args) { super(...(args.length ? args : [Clock.now()+shift])); }
            static now() { return Clock.now()+shift; }
          };
          return new Date().toISOString().slice(0,10);
        })()""")
        assert utc == "2026-12-31", utc
        self.fill("#vault-pass", password)
        self.fill("[name=again]", password)
        self.button("Create vault")
        self.text("January 2027")
        self.click(".d-overview-head a")
        self.until("document.querySelector('[role=dialog] input[type=date]')")
        assert self.js("document.querySelector('[role=dialog] input[type=date]').value") == "2027-01-01"
        self.button("Cancel")
        self.until("!document.querySelector('[role=dialog]')")
        for route, heading, opener, expected in [
            ("/budgets", "Budgets", "New Budget", ["2027-01-01", "2027-01-31"]),
            ("/plans", "Plans & Goals", "New Plan", ["2027-01-01"]),
            ("/calendar", "Calendar Planner", "New Plan", ["2027-01-01"]),
            ("/trips", "Trips", "Plan a Trip", ["2027-01-01", "2027-01-08"]),
        ]:
            self.go(route, heading)
            self.button(opener)
            self.until("document.querySelector('[role=dialog] input[type=date]')")
            actual = json.loads(self.js("""JSON.stringify([...document.querySelectorAll('[role=dialog] input[type=date]')].map(x=>x.value))"""))
            assert actual[:len(expected)] == expected, (route, actual, expected)
            self.button("Cancel")
            self.until("!document.querySelector('[role=dialog]')")
        self.go("/reports", "Reports")
        assert self.js("""document.querySelector('[aria-label="Report end"]').value""") == "2027-01-01"
        print("UI Bangkok midnight defaults and month end passed")

    def preview(self):
        # Separate disposable profile with representative data for handoff images.
        self.text("Create your vault")
        self.fill("#vault-pass", password)
        self.fill("[name=again]", password)
        self.button("Create vault")
        self.text("Start your ledger")
        self.go("/transactions", "Transactions")
        rows = [
            dict(description=name, type=kind, amount=amount, category=category, date=today)
            for name, kind, amount, category in [
                ("Design project", "income", 24000, "work"),
                ("Rent", "expense", 7800, "housing"),
                ("Market groceries", "expense", 1246.50, "food"),
                ("Electricity", "expense", 879.25, "utilities"),
                ("Train card", "expense", 600, "transport"),
                ("กาแฟและขนม", "expense", 155, "food"),
            ]
        ]
        self.js("""fetch('/api/transactions/import/confirm', {
          method:'POST', body: JSON.stringify({rows:""" + json.dumps(rows) + """}),
          headers:{'Content-Type':'application/json'}
        }).then(r=>r.json()).then(r=>window.fixtureCount=r.imported); true""")
        self.until("window.fixtureCount === 6")
        self.go("/", "Overview")
        net = sum(x["amount"] * (1 if x["type"] == "income" else -1) for x in rows)
        self.text(f"{net:,.2f}")
        self.text("กาแฟและขนม")
        self.snap("example")
        self.click(".aegis-theme-toggle")
        self.until("document.body.classList.contains('theme-horizon-dark')")
        self.snap("example-dark")
        self.window.set_default_size(870, 650)
        self.tick(450)
        assert self.js("document.querySelector('.d-content').scrollWidth-document.querySelector('.d-content').clientWidth") == "0"
        self.snap("compact")
        print("UI synthetic preview in both themes and compact layout passed")

    def exercise(self):
        try:
            self.wait(lambda: self.view is not None, "launch")
            getattr(self, phase)()
            assert not self.errors, self.errors
            assert self.view.get_uri().startswith(ORIGIN)
            print("PASS", phase, len(self.calls), "in-process requests")
            self.passed = True
        except Exception:
            traceback.print_exc()
            print("Last calls", self.calls[-6:], "errors", self.errors)
            if self.view:
                print(self.js("document.body.innerText.slice(-900)"))
                self.snap("failure-" + phase)
        finally:
            self.quit()


test = Check(root, profile / (phase if phase in ("preview", "dates") else "vault"), flags=Gio.ApplicationFlags.NON_UNIQUE)
test.run([])
sys.exit(0 if test.passed else 1)
