"""MongoDB indexes for every model (they replace the Postgres constraints /
indexes from the Alembic migrations). Safe to run any number of times;
the app runs it at startup.

    python -m app.db.indexes
"""
import logging

from app.db.sa.core import UUID, Boolean, Date, DateTime, Enum, Integer, Numeric, String, _tables

log = logging.getLogger(__name__)


def _bson_type(col) -> str | None:
    t = col.type
    if isinstance(t, (UUID, String, Enum, Date)):
        return "string"
    if isinstance(t, Numeric):
        return "decimal"
    if isinstance(t, Integer):
        return "number"
    if isinstance(t, DateTime):
        return "date"
    if isinstance(t, Boolean):
        return "bool"
    return None


def _not_null(cols) -> dict | None:
    """Postgres lets many rows have NULL in a unique column; MongoDB only
    indexes the rows where every column has a value."""
    flt = {}
    for c in cols:
        bt = _bson_type(c)
        if bt is None:
            return None
        flt[c.field] = {"$type": bt}
    return flt


def wanted() -> list[tuple[str, list, dict]]:
    """(collection, keys, options) for every index."""
    out = []
    for table, cls in sorted(_tables.items()):
        cols = cls.__columns__
        done = set()
        for key, col in cols.items():
            if col.primary_key:
                continue
            if col.unique:
                opts = {"unique": True, "name": f"uq_{table}_{key}"}
                if not col.not_null:
                    pf = _not_null([col])
                    if pf:
                        opts["partialFilterExpression"] = pf
                out.append((table, [(col.field, 1)], opts))
                done.add((key,))
            elif col.index or col.foreign_keys:
                out.append((table, [(col.field, 1)], {"name": f"ix_{table}_{key}"}))
                done.add((key,))
        for u in cls.__table__.uniques:
            ucols = [cols[k] for k in u.columns]
            opts = {"unique": True, "name": u.name or f"uq_{table}_{'_'.join(u.columns)}"}
            pf = _not_null([c for c in ucols if not c.not_null])
            if pf:
                opts["partialFilterExpression"] = pf
            out.append((table, [(c.field, 1) for c in ucols], opts))
        for ix in cls.__table__.indexes:
            icols = [cols[k] for k in ix.columns]
            opts = {"name": ix.name}
            if ix.unique:
                opts["unique"] = True
                pf = _not_null([c for c in icols if not c.not_null or ix.partial_not_null])
                if pf:
                    opts["partialFilterExpression"] = pf
            out.append((table, [(c.field, 1) for c in icols], opts))
    return out


def ensure_indexes(db=None) -> int:
    """Create the missing indexes. Returns how many were checked."""
    import app.models  # noqa: F401
    from app.models import _all  # noqa: F401 - loads every model

    if db is None:
        from app.db.session import get_database

        db = get_database()
    n = 0
    for table, keys, opts in wanted():
        try:
            db[table].create_index(keys, **opts)
        except Exception as exc:  # noqa: BLE001 - an old index with the same name but other options
            log.warning("index %s on %s not created: %s", opts.get("name"), table, exc)
        n += 1
    return n


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(f"{ensure_indexes()} indexes checked")
