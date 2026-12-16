"""A single-owner SQLCipher file. All calls run on the serial desktop worker."""
import fcntl
import hashlib
import os
import secrets
import stat
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlcipher3 import dbapi2 as cipher
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session

from app.models import User, UserPreferences

APP_ID = 0x41454753
FORMAT = 1
MAX_FILE = 512 * 1024 * 1024
CURRENCIES = {"THB", "USD", "EUR", "GBP", "SGD", "AUD", "CAD", "JPY", "CNY", "INR", "MYR"}
BAD_KEY = "The passphrase is incorrect or this vault is damaged. No data was replaced."


class VaultError(Exception):
    """Only these fixed, user-facing messages may cross the WebKit boundary."""


def _sync_dir(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _candidate(parent):
    # Use a fresh directory so SQLite journal files never cross database identities.
    with tempfile.TemporaryDirectory(dir=parent, prefix=".aegis-") as directory:
        yield Path(directory) / "candidate.aegis"


def _regular(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise VaultError("Choose a regular local vault file, not a link or device.")


def _copy_verified(src, target):
    _regular(src)
    if not 0 < src.stat().st_size <= MAX_FILE:
        raise VaultError("The vault is empty or exceeds the 512 MiB copy limit.")
    sent = hashlib.sha256()
    with src.open("rb") as source, target.open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        while buf := source.read(1024 * 1024):
            if out.tell() + len(buf) > MAX_FILE:
                raise VaultError("The vault exceeds the 512 MiB copy limit.")
            sent.update(buf)
            out.write(buf)
        out.flush()
        os.fsync(out.fileno())
    with target.open("rb") as check:
        if hashlib.file_digest(check, "sha256").digest() != sent.digest():
            raise VaultError("The saved copy could not be verified.")


def save_new(path, write):
    """Publish a complete new file without replacing even an existing symlink."""
    with _candidate(path.parent) as staged:
        write(staged)
        os.chmod(staged, 0o600)
        os.link(staged, path)
        _sync_dir(path.parent)


def save_export(path, data):
    def write(dest):
        with dest.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
    save_new(path, write)


def _connect(path, password, *, create=False):
    if not isinstance(password, str) or not password or "\0" in password or len(password) > 512:
        raise VaultError("Enter a valid passphrase of up to 512 characters.")
    if not create:
        _regular(path)
        if path.stat().st_size == 0:
            raise VaultError(BAD_KEY)
    # set_key binds UTF-8 bytes directly. No password in SQL, URLs, environment or logs.
    conn = cipher.connect(path.as_uri() + ("?mode=rwc" if create else "?mode=rw"),
                          uri=True, check_same_thread=False, timeout=1)
    try:
        conn.set_key(password.encode("utf-8"))
        conn.execute("PRAGMA cipher_log_level = NONE")
        if not conn.execute("PRAGMA cipher_version").fetchone():
            raise VaultError("The encrypted database engine is unavailable.")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA trusted_schema = OFF")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        if conn.execute("PRAGMA journal_mode").fetchone() != ("delete",):
            raise VaultError("This file has an unsupported journal mode.")
        return conn
    except Exception:
        conn.close()
        raise


def _engine(conn):
    # A single keyed connection lives for the unlocked session. The worker
    # serializes requests, including the synchronous FastAPI handlers.
    return create_engine("sqlite://", module=cipher, creator=lambda: conn, poolclass=StaticPool)


def _check(conn, revision):
    if (conn.execute("PRAGMA application_id").fetchone() != (APP_ID,) or
            conn.execute("PRAGMA user_version").fetchone() != (FORMAT,)):
        raise VaultError("This is not a supported Aegis Desktop vault.")
    if conn.execute("SELECT version_num FROM alembic_version LIMIT 2").fetchall() != [(revision,)]:
        raise VaultError("This vault needs a different Aegis version. Keep the original file.")
    if (conn.execute("PRAGMA cipher_integrity_check").fetchone() or
            conn.execute("PRAGMA quick_check").fetchone() != ("ok",) or
            conn.execute("PRAGMA foreign_key_check").fetchone()):
        raise VaultError("The vault did not pass its integrity check. Keep the original file.")
    owners = conn.execute(
        "SELECT u.id, u.username, p.currency, u.created_at FROM users u JOIN user_preferences p "
        "ON p.user_id = u.id WHERE u.is_active = 1 LIMIT 2"
    ).fetchall()
    if len(owners) != 1 or conn.execute("SELECT count(*) FROM users").fetchone() != (1,):
        raise VaultError("This file does not contain one desktop profile.")
    return dict(zip(("id", "username", "currency", "created_at"), owners[0]))


class Vault:
    def __init__(self, directory, migrations):
        self.root = directory
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if (directory.is_symlink() or directory.stat().st_uid != os.getuid() or
                directory.stat().st_mode & 0o077):
            raise VaultError("The Aegis directory must be private to your Linux account (mode 700).")
        self.path = directory / "personal.aegis"
        self._lock = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(self._lock)
            raise VaultError("Close the other Aegis window before opening this vault.") from exc
        self.config = Config()
        self.config.set_main_option("script_location", str(migrations).replace("%", "%%"))
        self.head = ScriptDirectory.from_config(self.config).get_current_head()
        self.engine = self.conn = self.user = None

    @property
    def exists(self):
        return os.path.lexists(self.path)

    def _locked(self):
        if self.conn is not None:
            raise VaultError("Lock the current vault first.")

    def _no_journal(self):
        if any(os.path.lexists(str(self.path) + ext) for ext in ("-journal", "-wal", "-shm")):
            raise VaultError("The vault has a pending journal. Reopen the original before restoring.")

    def create(self, password, currency="THB"):
        self._locked()
        if self.exists:
            raise VaultError("A vault already exists. Unlock it to continue.")
        self._no_journal()
        if not isinstance(password, str) or len(password.strip()) < 12:
            raise VaultError("Choose a passphrase with at least 12 characters.")
        if currency not in CURRENCIES:
            raise VaultError("Choose a supported currency.")
        with _candidate(self.root) as staged:
            conn = _connect(staged, password, create=True)
            engine = _engine(conn)
            try:
                with engine.begin() as db:
                    self.config.attributes["connection"] = db
                    command.upgrade(self.config, "head")
                    db.exec_driver_sql(f"PRAGMA application_id = {APP_ID}")
                    db.exec_driver_sql(f"PRAGMA user_version = {FORMAT}")
                with Session(engine) as db, db.begin():
                    # This profile has no external identity or reachable password-login router.
                    import bcrypt
                    owner = User(username="Personal", email="owner@desktop.invalid",
                                 hashed_password=bcrypt.hashpw(secrets.token_bytes(32), bcrypt.gensalt()).decode(),
                                 onboarded_at=datetime.now())
                    db.add(owner)
                    db.flush()
                    db.add(UserPreferences(user_id=owner.id, currency=currency,
                                           ai_auto_suggestions=False))
            finally:
                self.config.attributes.pop("connection", None)
                engine.dispose()
            with closing(_connect(staged, password)) as test:
                _check(test, self.head)
            os.link(staged, self.path)
            _sync_dir(self.root)
        return self.unlock(password)

    def unlock(self, password):
        self._locked()
        if not self.exists:
            raise VaultError("No local vault was found. Create one or restore a backup.")
        if self.path.lstat().st_mode & 0o077:
            raise VaultError("The vault must be private to your Linux account (mode 600).")
        try:
            with closing_if_error(_connect(self.path, password)) as conn:
                user = _check(conn, self.head)
                self.engine = _engine(conn)
                self.conn, self.user = conn, user
                return user
        except cipher.DatabaseError as exc:
            raise VaultError(BAD_KEY) from exc

    def backup(self, path):
        if self.conn is None:
            raise VaultError("Unlock your vault before saving a backup.")
        if self.conn.in_transaction:
            raise VaultError("A change is still in progress. Wait for it to finish.")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            _check(self.conn, self.head)
            save_new(path, lambda staged: _copy_verified(self.path, staged))
        finally:
            self.conn.rollback()

    def restore(self, src, password, confirm=False):
        self._locked()
        self._no_journal()
        if self.exists and confirm is not True:
            raise VaultError("Confirm that the selected backup should become the current vault.")
        if self.exists and self.path.samefile(src):
            raise VaultError("Choose a separate backup file.")
        if any(os.path.lexists(str(src) + ext) for ext in ("-journal", "-wal", "-shm")):
            raise VaultError("This file is in use. Choose a completed backup.")
        previous = None
        with _candidate(self.root) as staged:
            _copy_verified(src, staged)
            try:
                with closing(_connect(staged, password)) as test:
                    _check(test, self.head)
            except cipher.DatabaseError as exc:
                raise VaultError(BAD_KEY) from exc
            if self.exists:
                _regular(self.path)
                previous = "before-restore-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".aegis"
                os.link(self.path, self.root / previous)
                _sync_dir(self.root)
            os.replace(staged, self.path)
            _sync_dir(self.root)
        return previous

    def lock(self):
        if self.engine is not None:
            self.engine.dispose()
        if self.conn is not None:
            # The raw connection can exist before the pool's first checkout.
            self.conn.close()
        self.conn = self.engine = self.user = None

    def close(self):
        self.lock()
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None


@contextmanager
def closing_if_error(conn):
    try:
        yield conn
    except Exception:
        conn.close()
        raise
