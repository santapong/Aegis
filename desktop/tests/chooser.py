import os,sys,traceback,tempfile,time
from pathlib import Path
root=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(root/'vendor'),str(root/'backend'),str(root)]
from window import Aegis,GLib, Gio,Gtk
class Probe(Aegis):
    success=False
    def do_activate(self):
        super().do_activate()
        GLib.timeout_add(150, self.test)
    def tick(self,ms=180):
        loop=GLib.MainLoop()
        GLib.timeout_add(ms,loop.quit);loop.run()
    def wait(self, condition, timeout=8):
        stop=time.monotonic()+timeout
        while not condition():
            if time.monotonic()>stop:raise RuntimeError("window check timed out")
            self.tick(90)
    def js(self, source):
        out=[]
        def done(v,r):
            try:out.append(v.evaluate_javascript_finish(r).to_string())
            except Exception as e:out.append(str(e))
        self.view.evaluate_javascript(source,-1,None,None,None,done)
        self.wait(lambda:out)
        return out[0]
    def pick(self, name, cancel=False, opening=False):
        self.tick(480)
        dialogs = [w for w in Gtk.Window.get_toplevels() if isinstance(w,Gtk.FileChooserDialog) and w.get_visible()]
        print("File chooser", [(w.__class__.__name__,w.get_visible()) for w in Gtk.Window.get_toplevels()])
        if not dialogs:
            if self.dialog:self.dialog.cancel()
            raise RuntimeError("no in-process chooser")
        dialog=dialogs[0]
        if cancel:
            dialog.response(Gtk.ResponseType.CANCEL)
        else:
            folder = Gio.File.new_for_path(str(self.data.parent))
            dialog.set_current_folder(folder)
            self.tick(350)
            assert dialog.get_current_folder().equal(folder)
            if opening:
                dialog.set_file(folder.get_child(name))
            else:
                dialog.set_current_name(name)
            self.tick(220)
            assert dialog.get_file().get_path()==str(self.data.parent/name)
            dialog.response(Gtk.ResponseType.ACCEPT)
        self.wait(lambda:self.dialog is None)
        self.tick()
    def test(self):
        try:
            self.wait(lambda:self.view)
            self.wait(lambda:self.js('!!document.querySelector("#vault-pass")')=='true')
            self.js("""document.querySelectorAll('input[type=password]').forEach(e=>e.value='offline dialog fixture');document.querySelector('button[type=submit]').click()""")
            self.wait(lambda:self.unlocked)
            self.wait(lambda:self.js("!!document.querySelector('button[title*=backup]')")=='true')
            target=self.data.parent/'sample.aegis'
            self.js("document.querySelector('button[title*=backup]').click()")
            self.pick(target.name, cancel=True)
            assert not target.exists()
            self.js("document.querySelector('button[title*=backup]').click()")
            self.pick(target.name)
            self.wait(target.exists)
            assert target.read_bytes()==self.service.vault.path.read_bytes()
            print("PASS native cancel and save, exact backup bytes")
            self.lock()
            self.wait(lambda:self.view and self.service.vault.user is None)
            self.wait(lambda:self.js('!!document.querySelector(".vault-alt")')=='true')
            self.js("document.querySelector('.vault-alt').click()")
            self.pick(target.name, opening=True)
            self.wait(lambda:self.js('document.body.innerText.includes("sample.aegis")')=='true')
            assert self.selected==target
            print("PASS native choose backup")
            self.success=True
        except Exception:
            traceback.print_exc()
        self.quit()
with tempfile.TemporaryDirectory(prefix='aegis-chooser-') as td:
    app=Probe(root,Path(td)/"data",flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.run([])
sys.exit(0 if app.success else 1)
