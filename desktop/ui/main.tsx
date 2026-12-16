import { Component, lazy, Suspense, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { ArrowRight, Eye, EyeOff, FolderOpen, KeyRound, ShieldCheck, Undo2 } from "lucide-react";
import { action, lock, type Profile } from "./bridge";
import { useAuthStore } from "@/stores/auth-store";
import { useAppStore } from "@/stores/app-store";
import { setActiveCurrency } from "@/lib/utils";
import { AegisMark } from "@/components/brand";
import "@fontsource-variable/plus-jakarta-sans";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource/ibm-plex-sans-thai/thai-400.css";
import "@fontsource/ibm-plex-sans-thai/thai-600.css";
import "@/app/globals.css";
import "@/app/horizon.css";
import "./desktop.css";

const Workspace = lazy(() => import("./workspace"));
const currencies = {
  THB: "Thai baht", USD: "US dollar", EUR: "Euro", GBP: "Pound sterling", SGD: "Singapore dollar",
  AUD: "Australian dollar", CAD: "Canadian dollar", JPY: "Japanese yen", CNY: "Chinese yuan",
  INR: "Indian rupee", MYR: "Malaysian ringgit",
};
type Status = { exists: boolean; user: Profile | null };
type Step = "create" | "unlock" | "restore";

class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div className="startup">
      <h1>This screen could not load</h1><p>Check your last entry before trying again.</p>
      <button className="d-primary" onClick={lock}>Return to lock screen</button>
    </div> : this.props.children;
  }
}

function startSession(user: Profile) {
  setActiveCurrency(user.currency);
  useAppStore.setState(state => ({
    settings: { ...state.settings, currency: user.currency, aiAutoSuggestions: false },
    settingsHydrated: true, hasSeenTour: true,
  }));
  useAuthStore.getState().login({ id: user.id, username: user.username, email: "owner@desktop.invalid",
    is_active: true, created_at: user.created_at });
}

function App() {
  const [status, setStatus] = useState<Status>();
  const [file, setFile] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [reveal, setReveal] = useState(false);

  useEffect(() => {
    action<Status>("status").then(value => {
      if (value.user) startSession(value.user);
      setStatus(value);
    }).catch(() => setError("Aegis could not open local storage. Close this window and try again."));
  }, []);

  if (!status) return <div className="startup" role="status">{error || "Opening Aegis…"}</div>;
  if (status.user) return <Suspense fallback={<div className="startup">Opening your ledger…</div>}>
    <Workspace user={status.user} />
  </Suspense>;

  const step: Step = file ? "restore" : status.exists ? "unlock" : "create";
  const create = step === "create", restoring = step === "restore";

  async function choose() {
    setError(""); setNotice("");
    try {
      const chosen = await action("choose", {});
      if (chosen.name) { setFile(chosen.name); setReveal(false); }
    } catch (e) { setError((e as Error).message); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const password = String(fields.get("password") || "");
    if (create && password !== fields.get("again")) {
      setError("The passphrases don’t match. Enter them again."); return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      if (restoring) {
        const value = await action<{ previous: string | null }>("restore", {
          password, confirm: fields.get("confirm") === "on",
        });
        form.reset();
        setFile(""); setReveal(false); setStatus({ exists: true, user: null });
        setNotice(value.previous ? "Restored. Your previous vault is saved as " + value.previous + " in the Aegis data folder."
          : "Restored. Unlock with the backup’s passphrase.");
      } else {
        const user = await action<Profile>(step, { password, currency: fields.get("currency") });
        form.reset();
        startSession(user);
        setStatus({ exists: true, user });
      }
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <main className="vault-entry">
    <section className="vault-landscape">
      <div className="vault-wordmark"><AegisMark size={38} />aegis.</div>
      <div className="vault-caption"><ShieldCheck size={20} /> Private to this device</div>
    </section>
    <div className="vault-panel">
      <form key={step} className="vault-form" onSubmit={submit}>
        <div className="vault-overline"><KeyRound size={16}/> Aegis Desktop</div>
        <h1>{create ? "Create your vault" : restoring ? "Restore a backup" : "Welcome back"}</h1>
        <p>{create ? "Keep your money records in one encrypted file on this computer. You can use Aegis offline."
          : restoring ? "Enter the passphrase used when this encrypted backup was made."
          : "Unlock your personal ledger on this computer."}</p>
        {notice && <div className="d-notice" role="status">{notice}</div>}
        {restoring && <button className="file-choice" type="button" onClick={choose}>
          <FolderOpen size={17} /><span>{file}</span></button>}
        {create && <label>Ledger currency<select name="currency" defaultValue="THB">
          {Object.entries(currencies).map(([code, name]) => <option key={code} value={code}>{code} · {name}</option>)}
        </select></label>}
        <label htmlFor="vault-pass">{restoring ? "Backup passphrase" : "Passphrase"}</label>
        <div className="vault-secret"><input id="vault-pass" name="password" type={reveal ? "text" : "password"}
          autoComplete="off" autoFocus required minLength={create ? 12 : 1} maxLength={512}
          placeholder={create ? "At least 12 characters" : "Enter your passphrase"} />
          <button type="button" aria-label={reveal ? "Hide passphrase" : "Show passphrase"}
            onClick={() => setReveal(!reveal)}>{reveal ? <EyeOff size={18}/> : <Eye size={18}/>}</button>
        </div>
        {create && <><label>Confirm passphrase<input name="again" autoComplete="off" required
          type={reveal ? "text" : "password"} maxLength={512} placeholder="Repeat your passphrase" /></label>
          <p className="vault-warning">Keep it somewhere safe. Aegis can’t reset a lost passphrase, even with a backup.</p></>}
        {restoring && status.exists && <label className="replace-check">
          <input name="confirm" type="checkbox" required/>
          <span>Use this backup in place of my current vault. Keep the existing vault as a separate recovery copy.</span>
        </label>}
        {error && <div className="vault-error" role="alert">{error}</div>}
        <button className="d-primary" type="submit" disabled={busy}>
          {busy ? "Checking vault…" : create ? "Create vault" : restoring ? "Restore vault" : "Unlock Aegis"}
          {!busy && <ArrowRight size={17}/>}
        </button>
        <button type="button" className="vault-alt" disabled={busy} onClick={restoring ?
          () => { setFile(""); setReveal(false); setError(""); } : choose}>
          {restoring ? <><Undo2 size={16}/> Cancel restore</> : <><FolderOpen size={16}/> Restore from backup</>}
        </button>
      </form>
    </div>
  </main>;
}

createRoot(document.getElementById("app")!).render(<Boundary><App /></Boundary>);
