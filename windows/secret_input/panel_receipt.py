"""Panel-only receipt transitions. No transport, local receipts or input material."""
from dataclasses import dataclass, replace
import json
import uuid


@dataclass(frozen=True)
class Slot:
    target: str
    subject: str
    generation: str
    context: str
    namespace: str
    secret: str
    key: str
    cluster: str
    observer: str
    reader: str


@dataclass(frozen=True)
class Record:
    slot: Slot
    request_id: str
    revision: int = 0
    state: str = "RESERVED"
    uid: str = ""


def _valid(slot):
    return (type(slot) is Slot and all(type(v) is str and v and v.strip() == v
                                      and v.isprintable() for v in vars(slot).values())
            and len({slot.subject, slot.observer, slot.reader}) == 3)


def _uuid(value):
    try:
        return type(value) is str and str(uuid.UUID(value)) == value and uuid.UUID(value).int != 0
    except ValueError:
        return False


def reserve(slot):
    """Owner only. Persist via insert-if-absent before releasing this ID."""
    if not _valid(slot):
        raise ValueError("invalid binding")
    return Record(slot, str(uuid.uuid4()))


_STEPS = ("RESERVED", "ACCEPTED", "LOADED", "VERIFIED")


def _current(load, slot, request_id):
    # load MUST read the authoritative head, including tombstones, by slot.
    if not _valid(slot) or not _uuid(request_id) or uuid.UUID(request_id).version != 4:
        return None
    row = load(slot)
    if (type(row) is not Record or row.slot != slot or row.request_id != request_id
            or type(row.revision) is not int):
        return None
    if row.state == "REVOKED":
        if 1 <= row.revision <= 4 and (row.uid == "" if row.revision == 1 else _uuid(row.uid)):
            return row
    elif (row.state in _STEPS and row.revision == _STEPS.index(row.state)
          and (row.uid == "" if row.revision == 0 else _uuid(row.uid))):
        return row
    return None


def observe(load, compare_and_swap, slot, actor, evidence):
    """Trusted observer integration only. Never pass an incoming client dict here."""
    try:
        if not _valid(slot) or actor != slot.observer or type(evidence) is not dict:
            return False
        rid = evidence["request_id"]
        row = _current(load, slot, rid)
        if not row or row.state == "REVOKED":
            return False
        fields = {k: v for k, v in vars(slot).items() if k not in ("observer", "reader")}
        uid, state = evidence["uid"], evidence["state"]
        if (evidence != dict(fields, request_id=rid, uid=uid, state=state)
                or not _uuid(uid) or (row.uid and row.uid != uid)
                or state not in _STEPS or _STEPS.index(state) != row.revision + 1):
            return False
        new = replace(row, uid=uid, state=state, revision=row.revision + 1)
        return compare_and_swap(row, new) is True
    except Exception:
        return False


def revoke(load, compare_and_swap, slot, request_id):
    """Owner only. Terminal even before the create response arrives."""
    try:
        row = _current(load, slot, request_id)
        if not row:
            return False
        return row.state == "REVOKED" or compare_and_swap(
            row, replace(row, state="REVOKED", revision=row.revision + 1)) is True
    except Exception:
        return False


def status(load, slot, actor, request_id):
    """Authenticated panel view. Never consult the submitter or cached files."""
    try:
        if _valid(slot) and actor == slot.reader:
            row = _current(load, slot, request_id)
            if row and row.state != "RESERVED":
                return row.state
    except Exception:
        pass
    return "UNKNOWN"


class Journal:
    """Dedicated panel SQLite connection in autocommit mode, never a client path."""

    def __init__(self, db):
        if db.isolation_level is not None or db.in_transaction:
            raise ValueError("dedicated autocommit connection required")
        self.db = db

    def provision(self):
        """Explicit one-time migration. Never call as recovery."""
        self.db.execute("""
            CREATE TABLE panel_receipts(
                binding TEXT PRIMARY KEY NOT NULL,
                request_id TEXT UNIQUE NOT NULL,
                revision INTEGER NOT NULL,
                state TEXT NOT NULL,
                uid TEXT NOT NULL,
                object_key TEXT NOT NULL UNIQUE
            )""")

    @staticmethod
    def binding(slot):
        if not _valid(slot):
            raise ValueError("invalid slot")
        return json.dumps(vars(slot), sort_keys=True)

    def issue(self, slot):
        row = reserve(slot)
        self.db.execute("INSERT INTO panel_receipts VALUES (?,?,0,'RESERVED','',?)",
                        (self.binding(slot), row.request_id,
                         json.dumps([slot.cluster, slot.namespace, slot.secret])))
        return row.request_id

    def load(self, slot):
        result = self.db.execute(
            "SELECT request_id, revision, state, uid FROM panel_receipts WHERE binding=?",
            (self.binding(slot),)).fetchone()
        return Record(slot, *result) if result else None

    def cas(self, old, new):
        # Internal storage primitive. Only observe/revoke can supply the successor.
        return self.db.execute("""
            UPDATE panel_receipts SET revision=?, state=?, uid=?
            WHERE binding=? AND request_id=? AND revision=? AND state=? AND uid=?""",
            (new.revision, new.state, new.uid, self.binding(old.slot), old.request_id,
             old.revision, old.state, old.uid)).rowcount == 1
