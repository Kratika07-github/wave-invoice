"""A small SQLAlchemy-style ORM on top of MongoDB (pymongo).

The app was written against SQLAlchemy 2.0. This module gives the same
names and the same behaviour for the parts the app uses, so the business
code stays as it was and only the imports change:

    from app.db.sa import String, ForeignKey, func, or_ ...
    from app.db.sa.orm import Session, Mapped, mapped_column, relationship ...

How it maps:
  * one model = one collection (named like the old table); the primary key
    `id` is the document's `_id` (UUID as a string)
  * UUID -> string, Numeric -> Decimal128 (rounded to the column's scale,
    like Postgres), Date -> "YYYY-MM-DD", DateTime -> BSON date (UTC),
    Enum -> member NAME, JSON/JSONB -> embedded document / array
  * queries: the simple conditions (business_id == x, status IN ...) go to
    MongoDB; everything else (joins, ilike, json paths, group by, order by)
    is checked in Python on the documents that came back
  * transactions: writes go to MongoDB at flush; rollback()/close() undo
    them (before-images are kept), so an error or a missing commit leaves
    the data as it was
  * foreign keys: ondelete CASCADE / SET NULL are applied on delete; a
    delete that would leave rows pointing at a removed row raises
    IntegrityError (like Postgres)
  * unique constraints are MongoDB unique indexes (see indexes.py); a
    duplicate raises IntegrityError
"""

from __future__ import annotations

import contextlib
import copy
import enum as _pyenum
import functools
import inspect as _pyinspect
import json
import logging
import re
import types as _types
import typing
import uuid as _uuid
from collections import OrderedDict
from datetime import date, datetime, time, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

try:  # pragma: no cover - always there with pymongo
    from bson.decimal128 import Decimal128
except ImportError:  # self-tests without pymongo
    Decimal128 = None
try:  # pragma: no cover
    from pymongo import ReturnDocument
    from pymongo.errors import BulkWriteError, DuplicateKeyError
except ImportError:
    ReturnDocument = None

    class DuplicateKeyError(Exception):
        pass

    class BulkWriteError(Exception):
        details: dict = {}

log = logging.getLogger("app.db")


# =========================================================== errors


class SQLAlchemyError(Exception):
    pass


class IntegrityError(SQLAlchemyError):
    def __init__(self, message: str = "", orig: Exception | None = None):
        super().__init__(message)
        self.orig = orig


class InvalidRequestError(SQLAlchemyError):
    pass


class NoResultFound(InvalidRequestError):
    pass


class MultipleResultsFound(InvalidRequestError):
    pass


class ObjectDeletedError(InvalidRequestError):
    pass


# =========================================================== value helpers


def _as_text(v):
    """A value as Postgres would print it (CAST(x AS TEXT))."""
    if v is None:
        return None
    if isinstance(v, _pyenum.Enum):
        return v.name
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, (date, _uuid.UUID, int, float)):
        return str(v) if not isinstance(v, date) else v.isoformat()
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=str)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "\\x" + bytes(v).hex()
    return str(v)


def _json_text(v):
    """jsonb ->> key: strings as they are, everything else as JSON text."""
    if v is None:
        return None
    if isinstance(v, str):
        return v
    return json.dumps(v, default=str)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo is not None else d.replace(tzinfo=timezone.utc)


def _norm_pair(a, b):
    """Make two values comparable the way Postgres would compare them."""
    if isinstance(a, _pyenum.Enum) and not isinstance(b, _pyenum.Enum) and isinstance(b, str):
        a = a.name if b in type(a).__members__ else a.value
    elif isinstance(b, _pyenum.Enum) and not isinstance(a, _pyenum.Enum) and isinstance(a, str):
        b = b.name if a in type(b).__members__ else b.value
    if isinstance(a, _uuid.UUID) and isinstance(b, str):
        try:
            b = _uuid.UUID(b)
        except ValueError:
            a = str(a)
    elif isinstance(b, _uuid.UUID) and isinstance(a, str):
        try:
            a = _uuid.UUID(a)
        except ValueError:
            b = str(b)
    if isinstance(a, datetime) or isinstance(b, datetime):
        if isinstance(a, date) and not isinstance(a, datetime):
            a = datetime.combine(a, time())
        if isinstance(b, date) and not isinstance(b, datetime):
            b = datetime.combine(b, time())
        if isinstance(a, datetime) and isinstance(b, datetime) and (a.tzinfo is None) != (b.tzinfo is None):
            a, b = _aware(a), _aware(b)
    if isinstance(a, float) and isinstance(b, Decimal):
        a = Decimal(str(a))
    elif isinstance(b, float) and isinstance(a, Decimal):
        b = Decimal(str(b))
    if isinstance(a, str) and isinstance(b, (int, Decimal)) and not isinstance(b, bool):
        try:
            a = Decimal(a)
        except InvalidOperation:
            b = str(b)
    elif isinstance(b, str) and isinstance(a, (int, Decimal)) and not isinstance(a, bool):
        try:
            b = Decimal(b)
        except InvalidOperation:
            a = str(a)
    return a, b


def _hashable(v):
    if isinstance(v, dict):
        return ("__d", tuple(sorted((k, _hashable(x)) for k, x in v.items())))
    if isinstance(v, list):
        return ("__l", tuple(_hashable(x) for x in v))
    if isinstance(v, DeclarativeBase):
        return ("__o", id(v))
    return v


def _json_contains(a, b) -> bool:
    """Postgres jsonb @> ."""
    if isinstance(b, dict):
        return isinstance(a, dict) and all(k in a and _json_contains(a[k], v) for k, v in b.items())
    if isinstance(b, list):
        if not isinstance(a, list):
            return False
        return all(any(_json_contains(x, y) for x in a) for y in b)
    if isinstance(a, list):
        return any(_json_contains(x, b) for x in a)
    return a == b


def _like_regex(pattern: str, escape: str | None, flags: int) -> re.Pattern:
    esc = "\\" if escape is None else escape
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if esc and ch == esc and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
        i += 1
    return re.compile("".join(out), flags | re.S)


_like_cache: dict = {}


def _like(value, pattern, escape, ci) -> bool | None:
    if value is None or pattern is None:
        return None
    key = (pattern, escape, ci)
    rx = _like_cache.get(key)
    if rx is None:
        rx = _like_cache[key] = _like_regex(str(pattern), escape, re.I if ci else 0)
    return rx.fullmatch(_as_text(value)) is not None


# =========================================================== column types


class TypeEngine:
    bson_type: str | None = None
    sortable_in_db = True  # MongoDB orders it like Postgres

    def __init__(self, *args, **kw):
        pass

    def coerce(self, v):
        return v

    def to_db(self, v):
        return v

    def from_db(self, v):
        return v


class String(TypeEngine):
    bson_type = "string"
    sortable_in_db = False  # Postgres collation differs from MongoDB's binary order

    def __init__(self, length=None, **kw):
        self.length = length


class Text(String):
    pass


class Unicode(String):
    pass


class Integer(TypeEngine):
    bson_type = "number"

    def coerce(self, v):
        if isinstance(v, str) and v.strip().lstrip("-").isdigit():
            return int(v)
        return v

    def from_db(self, v):
        return int(v) if v is not None and not isinstance(v, bool) else v


class BigInteger(Integer):
    pass


class SmallInteger(Integer):
    pass


class Float(TypeEngine):
    bson_type = "number"


class Boolean(TypeEngine):
    bson_type = "bool"

    def coerce(self, v):
        return v if v is None or isinstance(v, bool) else bool(v)


class Numeric(TypeEngine):
    bson_type = "decimal"

    def __init__(self, precision=None, scale=None, asdecimal=True, **kw):
        self.precision, self.scale = precision, scale

    def coerce(self, v):
        if v is None or isinstance(v, Decimal) or isinstance(v, bool):
            return v
        if Decimal128 is not None and isinstance(v, Decimal128):
            return v.to_decimal()
        if isinstance(v, (int, float, str)):
            try:
                return Decimal(str(v))
            except InvalidOperation:
                return v
        return v

    def to_db(self, v):
        v = self.coerce(v)
        if v is None:
            return None
        if not isinstance(v, Decimal):
            raise IntegrityError(f"not a number: {v!r}")
        if self.scale is not None and v.is_finite():
            try:
                v = v.quantize(Decimal(1).scaleb(-self.scale), rounding=ROUND_HALF_UP)
            except InvalidOperation:
                pass
        return Decimal128(v) if Decimal128 is not None else v

    def from_db(self, v):
        if v is None:
            return None
        if Decimal128 is not None and isinstance(v, Decimal128):
            return v.to_decimal()
        if isinstance(v, Decimal):
            return v
        return Decimal(str(v))


class Date(TypeEngine):
    bson_type = "string"

    def coerce(self, v):
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, str):
            try:
                return date.fromisoformat(v[:10])
            except ValueError:
                return v
        return v

    def to_db(self, v):
        v = self.coerce(v)
        return v.isoformat() if isinstance(v, date) else v

    def from_db(self, v):
        if isinstance(v, str):
            return date.fromisoformat(v[:10])
        if isinstance(v, datetime):
            return v.date()
        return v


class DateTime(TypeEngine):
    bson_type = "date"

    def __init__(self, timezone=False, **kw):  # noqa: A002 - SQLAlchemy's name
        self.timezone = timezone

    def coerce(self, v):
        if isinstance(v, str):
            try:
                v = datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                return v
        if isinstance(v, date) and not isinstance(v, datetime):
            v = datetime.combine(v, time())
        if isinstance(v, datetime):
            if self.timezone and v.tzinfo is None:
                v = v.replace(tzinfo=timezone.utc)
            elif not self.timezone and v.tzinfo is not None:
                v = v.astimezone(timezone.utc).replace(tzinfo=None)
        return v

    def to_db(self, v):
        v = self.coerce(v)
        if isinstance(v, datetime):
            v = v.replace(microsecond=v.microsecond // 1000 * 1000)  # MongoDB keeps milliseconds
            if v.tzinfo is not None:
                v = v.astimezone(timezone.utc)
        return v

    def from_db(self, v):
        if isinstance(v, datetime):
            if self.timezone:
                return v if v.tzinfo is not None else v.replace(tzinfo=timezone.utc)
            return v.astimezone(timezone.utc).replace(tzinfo=None) if v.tzinfo is not None else v
        return v


class Time(TypeEngine):
    bson_type = "string"

    def to_db(self, v):
        return v.isoformat() if isinstance(v, time) else v

    def from_db(self, v):
        return time.fromisoformat(v) if isinstance(v, str) else v


class UUID(TypeEngine):
    bson_type = "string"
    sortable_in_db = True

    def __init__(self, as_uuid=True, **kw):
        self.as_uuid = as_uuid

    def coerce(self, v):
        if v is None:
            return None
        if self.as_uuid:
            return v if isinstance(v, _uuid.UUID) else _uuid.UUID(str(v))
        return str(v)

    def to_db(self, v):
        v = self.coerce(v)
        return None if v is None else str(v)

    def from_db(self, v):
        if v is None:
            return None
        return _uuid.UUID(str(v)) if self.as_uuid else str(v)


Uuid = UUID


_DOLLAR = "\uff04"  # MongoDB keys can't start with "$": stored as a full-width dollar


def _json_key(k) -> str:
    k = str(k)
    return _DOLLAR + k[1:] if k.startswith("$") else k


def _json_restore(v):
    if isinstance(v, dict):
        return {("$" + k[1:] if k.startswith(_DOLLAR) else k): _json_restore(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_json_restore(x) for x in v]
    return v


def _json_clean(v):
    if isinstance(v, dict):
        return {_json_key(k): _json_clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_clean(x) for x in v]
    if isinstance(v, Decimal):
        raise TypeError("Object of type Decimal is not JSON serializable")
    if isinstance(v, (_uuid.UUID, date, datetime)):
        raise TypeError(f"Object of type {type(v).__name__} is not JSON serializable")
    return v


class JSON(TypeEngine):
    bson_type = None
    sortable_in_db = False

    def to_db(self, v):
        return None if v is None else _json_clean(v)

    def from_db(self, v):
        return _json_restore(v)


class JSONB(JSON):
    pass


class ARRAY(JSON):
    def __init__(self, item_type=None, **kw):
        self.item_type = item_type


class LargeBinary(TypeEngine):
    bson_type = "binData"
    sortable_in_db = False

    def to_db(self, v):
        return None if v is None else bytes(v)

    def from_db(self, v):
        return None if v is None else bytes(v)


class Enum(TypeEngine):
    bson_type = "string"
    sortable_in_db = False

    def __init__(self, *enums, name=None, native_enum=True, length=None, values_callable=None, **kw):
        self.enum_class = enums[0] if len(enums) == 1 and isinstance(enums[0], type) and issubclass(enums[0], _pyenum.Enum) else None
        self.values = list(enums) if self.enum_class is None else None

    def coerce(self, v):
        ec = self.enum_class
        if ec is None or v is None or isinstance(v, ec):
            return v
        if isinstance(v, str):
            if v in ec.__members__:
                return ec[v]
            try:
                return ec(v)
            except ValueError:
                return v
        return v

    def to_db(self, v):
        v = self.coerce(v)
        return v.name if isinstance(v, _pyenum.Enum) else v

    def from_db(self, v):
        if v is None or self.enum_class is None:
            return v
        return self.enum_class[v] if v in self.enum_class.__members__ else v


_PY_TYPES = [(bool, Boolean), (int, Integer), (float, Float), (Decimal, Numeric), (datetime, lambda: DateTime(timezone=True)),
             (date, Date), (str, String), (_uuid.UUID, UUID), (bytes, LargeBinary), (dict, JSON), (list, JSON)]


def _from_annotation(ann):
    """(type, optional) for a Mapped[...] annotation."""
    inner, optional = None, False
    args = getattr(ann, "__args__", None)
    if args:
        inner = args[0]
    if inner is None:
        return None, True
    if isinstance(inner, (typing._UnionGenericAlias, _types.UnionType)) or typing.get_origin(inner) is typing.Union:  # type: ignore[attr-defined]
        parts = [a for a in typing.get_args(inner) if a is not type(None)]
        optional = len(parts) != len(typing.get_args(inner))
        inner = parts[0] if parts else None
    origin = typing.get_origin(inner) or inner
    for py, t in _PY_TYPES:
        if isinstance(origin, type) and issubclass(origin, py):
            return t(), optional
    if isinstance(origin, type) and issubclass(origin, _pyenum.Enum):
        return Enum(origin), optional
    return None, optional


# =========================================================== expressions


class ClauseElement:
    __hash__ = object.__hash__

    def models(self) -> set:
        return set()

    def eval(self, ctx):  # pragma: no cover - abstract
        raise NotImplementedError

    def is_agg(self) -> bool:
        return False


def _lit(v, like=None) -> ClauseElement:
    if isinstance(v, ClauseElement):
        return v
    if isinstance(v, Query):
        return _SubqueryList(v)
    return Literal(v, getattr(like, "type", None))


class ColumnElement(ClauseElement):
    type: TypeEngine | None = None
    __hash__ = ClauseElement.__hash__

    # comparisons
    def __eq__(self, o):  # type: ignore[override]
        return IsOp(self, None, False) if o is None else BinOp("eq", self, _lit(o, self))

    def __ne__(self, o):  # type: ignore[override]
        return IsOp(self, None, True) if o is None else BinOp("ne", self, _lit(o, self))

    def __lt__(self, o):
        return BinOp("lt", self, _lit(o, self))

    def __le__(self, o):
        return BinOp("le", self, _lit(o, self))

    def __gt__(self, o):
        return BinOp("gt", self, _lit(o, self))

    def __ge__(self, o):
        return BinOp("ge", self, _lit(o, self))

    # arithmetic
    def __add__(self, o):
        return Arith("+", self, _lit(o, self))

    def __radd__(self, o):
        return Arith("+", _lit(o, self), self)

    def __sub__(self, o):
        return Arith("-", self, _lit(o, self))

    def __rsub__(self, o):
        return Arith("-", _lit(o, self), self)

    def __mul__(self, o):
        return Arith("*", self, _lit(o, self))

    def __rmul__(self, o):
        return Arith("*", _lit(o, self), self)

    def __truediv__(self, o):
        return Arith("/", self, _lit(o, self))

    def __neg__(self):
        return Arith("-", Literal(0), self)

    # boolean
    def __invert__(self):
        return Not(self)

    def __and__(self, o):
        return and_(self, o)

    def __or__(self, o):
        return or_(self, o)

    # operators
    def in_(self, values):
        if isinstance(values, Query):
            return InOp(self, _SubqueryList(values), False)
        return InOp(self, [_lit(v, self) for v in values], False)

    def notin_(self, values):
        if isinstance(values, Query):
            return InOp(self, _SubqueryList(values), True)
        return InOp(self, [_lit(v, self) for v in values], True)

    not_in = notin_

    def is_(self, v):
        return IsOp(self, v, False)

    def isnot(self, v):
        return IsOp(self, v, True)

    is_not = isnot

    def like(self, pat, escape=None):
        return LikeOp(self, _lit(pat), escape, False, False)

    def ilike(self, pat, escape=None):
        return LikeOp(self, _lit(pat), escape, True, False)

    def notlike(self, pat, escape=None):
        return LikeOp(self, _lit(pat), escape, False, True)

    not_like = notlike

    def notilike(self, pat, escape=None):
        return LikeOp(self, _lit(pat), escape, True, True)

    not_ilike = notilike

    def contains(self, other, **kw):
        return ContainsOp(self, other)

    def startswith(self, s, **kw):
        return LikeOp(self, Literal(_escape_like(s) + "%"), "\\", False, False)

    def endswith(self, s, **kw):
        return LikeOp(self, Literal("%" + _escape_like(s)), "\\", False, False)

    def between(self, a, b, **kw):
        return and_(self >= a, self <= b)

    def desc(self):
        return Order(self, True)

    def asc(self):
        return Order(self, False)

    def nulls_last(self):
        return self

    nullslast = nulls_last
    nulls_first = nulls_last
    nullsfirst = nulls_last

    def collate(self, _):
        return self

    def label(self, name):
        return Label(self, name)

    def distinct(self):
        return Distinct(self)

    def __getitem__(self, key):
        return JsonItem(self, key, False)

    @property
    def astext(self):
        return JsonItem(self, None, True, base=self)

    def as_string(self):
        return Cast(self, String())

    def as_float(self):
        return Cast(self, Float())

    def as_integer(self):
        return Cast(self, Integer())

    def as_boolean(self):
        return Cast(self, Boolean())

    def cast(self, type_):
        return Cast(self, type_)

    def op(self, operator):
        raise NotImplementedError(f"custom operator {operator!r} is not supported on MongoDB")


def _escape_like(s: str) -> str:
    return str(s).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class Literal(ColumnElement):
    def __init__(self, value, type_=None):
        self.value, self.type = value, type_

    def eval(self, ctx):
        v = self.value
        if self.type is not None and v is not None:
            try:
                return self.type.coerce(v)
            except (ValueError, TypeError, AttributeError):
                return v
        return v

    def __bool__(self):
        return bool(self.value)


class _Group:
    """The rows of one GROUP BY group (aggregates read all, columns the first)."""

    __slots__ = ("rows",)

    def __init__(self, rows):
        self.rows = rows


def _truth(v) -> bool:
    return v is True or (v is not None and v is not False and bool(v))


_CMP = {
    "eq": lambda a, b: a == b, "ne": lambda a, b: a != b, "lt": lambda a, b: a < b,
    "le": lambda a, b: a <= b, "gt": lambda a, b: a > b, "ge": lambda a, b: a >= b,
}


class BinOp(ColumnElement):
    type = None

    def __init__(self, op, left, right):
        self.op, self.left, self.right = op, left, right

    def models(self):
        return self.left.models() | self.right.models()

    def is_agg(self):
        return self.left.is_agg() or self.right.is_agg()

    def eval(self, ctx):
        a, b = self.left.eval(ctx), self.right.eval(ctx)
        if a is None or b is None:
            return None
        a, b = _norm_pair(a, b)
        try:
            return _CMP[self.op](a, b)
        except TypeError:
            if self.op == "eq":
                return False
            if self.op == "ne":
                return True
            return _CMP[self.op](_as_text(a), _as_text(b))

    def __bool__(self):
        # `col_a == col_b` used as a Python bool (dict keys, `in`): identity, like SQLAlchemy
        if self.op in ("eq", "ne") and isinstance(self.left, Column) and isinstance(self.right, Column):
            same = self.left is self.right
            return same if self.op == "eq" else not same
        raise TypeError("Boolean value of this clause is not defined")


class Arith(ColumnElement):
    def __init__(self, op, left, right):
        self.op, self.left, self.right = op, left, right
        self.type = getattr(left, "type", None) or getattr(right, "type", None)

    def models(self):
        return self.left.models() | self.right.models()

    def is_agg(self):
        return self.left.is_agg() or self.right.is_agg()

    def eval(self, ctx):
        a, b = self.left.eval(ctx), self.right.eval(ctx)
        if a is None or b is None:
            return None
        a, b = _norm_pair(a, b)
        if self.op == "+":
            return a + b
        if self.op == "-":
            return a - b
        if self.op == "*":
            return a * b
        return a / b if b else None


class IsOp(ColumnElement):
    def __init__(self, expr, value, negate):
        self.expr, self.value, self.negate = expr, value, negate

    def models(self):
        return self.expr.models()

    def is_agg(self):
        return self.expr.is_agg()

    def eval(self, ctx):
        v = self.expr.eval(ctx)
        target = self.value.value if isinstance(self.value, Literal) else self.value
        if target is None:
            r = v is None
        elif isinstance(target, bool):
            r = v is not None and bool(v) is target
        else:
            r = v == target
        return (not r) if self.negate else r


class InOp(ColumnElement):
    def __init__(self, expr, values, negate):
        self.expr, self.values, self.negate = expr, values, negate

    def models(self):
        m = self.expr.models()
        if isinstance(self.values, list):
            for v in self.values:
                m |= v.models()
        return m

    def literal_values(self):
        if isinstance(self.values, list) and all(isinstance(v, Literal) for v in self.values):
            return [v.eval(None) for v in self.values]
        return None

    def eval(self, ctx):
        v = self.expr.eval(ctx)
        if isinstance(self.values, _SubqueryList):
            vals = self.values.values()
        else:
            vals = [x.eval(ctx) for x in self.values]
        if not vals:
            return self.negate  # x IN () is false, x NOT IN () is true
        if v is None:
            return None
        hit, has_null = False, False
        for x in vals:
            if x is None:
                has_null = True
                continue
            a, b = _norm_pair(v, x)
            try:
                if a == b:
                    hit = True
                    break
            except TypeError:
                continue
        if hit:
            return not self.negate
        if has_null:
            return None
        return self.negate


class _SubqueryList(ColumnElement):
    def __init__(self, query):
        self.query = query
        self._cache = None

    def values(self):
        if self._cache is None:
            self._cache = [r[0] if isinstance(r, tuple) else r for r in self.query.all()]
        return self._cache

    def eval(self, ctx):
        return self.values()


class LikeOp(ColumnElement):
    def __init__(self, expr, pattern, escape, ci, negate):
        self.expr, self.pattern, self.escape, self.ci, self.negate = expr, pattern, escape, ci, negate

    def models(self):
        return self.expr.models() | self.pattern.models()

    def eval(self, ctx):
        r = _like(self.expr.eval(ctx), _as_text(self.pattern.eval(ctx)), self.escape, self.ci)
        return r if r is None or not self.negate else not r


class ContainsOp(ColumnElement):
    def __init__(self, expr, other):
        self.expr, self.other = expr, other

    def models(self):
        m = self.expr.models()
        if isinstance(self.other, ClauseElement):
            m |= self.other.models()
        return m

    def eval(self, ctx):
        v = self.expr.eval(ctx)
        o = self.other.eval(ctx) if isinstance(self.other, ClauseElement) else self.other
        if v is None or o is None:
            return None
        if isinstance(v, (list, dict)) or isinstance(o, (list, dict)):
            return _json_contains(v, o)
        return _like(v, "%" + _as_text(o) + "%", None, False)


class BoolOp(ColumnElement):
    def __init__(self, op, items):
        self.op = op
        self.items = []
        for x in items:
            x = _lit(x)
            if isinstance(x, BoolOp) and x.op == op:
                self.items.extend(x.items)
            else:
                self.items.append(x)

    def models(self):
        m = set()
        for x in self.items:
            m |= x.models()
        return m

    def is_agg(self):
        return any(x.is_agg() for x in self.items)

    def eval(self, ctx):
        saw_null = False
        for x in self.items:
            v = x.eval(ctx)
            if v is None:
                saw_null = True
            elif self.op == "and" and not _truth(v):
                return False
            elif self.op == "or" and _truth(v):
                return True
        if saw_null:
            return None
        return self.op == "and"


class Not(ColumnElement):
    def __init__(self, expr):
        self.expr = expr

    def models(self):
        return self.expr.models()

    def eval(self, ctx):
        v = self.expr.eval(ctx)
        return None if v is None else not _truth(v)


def and_(*items):
    items = [i for i in items if i is not None]
    if len(items) == 1:
        return _lit(items[0])
    return BoolOp("and", items)


def or_(*items):
    items = [i for i in items if i is not None]
    if len(items) == 1:
        return _lit(items[0])
    return BoolOp("or", items)


def not_(x):
    return Not(_lit(x))


def true():
    return Literal(True)


def false():
    return Literal(False)


def null():
    return Literal(None)


def literal(v, type_=None):
    return Literal(v, type_)


class Order(ClauseElement):
    def __init__(self, expr, desc):
        self.expr, self.desc_ = expr, desc

    def models(self):
        return self.expr.models()

    def eval(self, ctx):
        return self.expr.eval(ctx)

    def nulls_last(self):
        return self

    nullslast = nulls_last
    nulls_first = nulls_last
    nullsfirst = nulls_last


def desc(x):
    return Order(x, True)


def asc(x):
    return Order(x, False)


class Label(ColumnElement):
    def __init__(self, expr, name):
        self.expr, self.name = expr, name
        self.type = getattr(expr, "type", None)

    def models(self):
        return self.expr.models()

    def is_agg(self):
        return self.expr.is_agg()

    def eval(self, ctx):
        return self.expr.eval(ctx)


class Distinct(ColumnElement):
    def __init__(self, expr):
        self.expr = expr
        self.type = getattr(expr, "type", None)

    def models(self):
        return self.expr.models()

    def eval(self, ctx):
        return self.expr.eval(ctx)


class Cast(ColumnElement):
    def __init__(self, expr, type_):
        self.expr = _lit(expr)
        self.type = type_() if isinstance(type_, type) else type_

    def models(self):
        return self.expr.models()

    def is_agg(self):
        return self.expr.is_agg()

    def eval(self, ctx):
        v = self.expr.eval(ctx)
        if v is None:
            return None
        if isinstance(self.type, String):
            if isinstance(self.expr, JsonItem) and not self.expr.astext_:
                return json.dumps(v, default=str)
            return _as_text(v)
        if isinstance(self.type, (Numeric, Float)):
            try:
                return Decimal(_as_text(v)) if isinstance(self.type, Numeric) else float(_as_text(v))
            except (InvalidOperation, ValueError):
                return None
        if isinstance(self.type, Integer):
            try:
                return int(Decimal(_as_text(v)))
            except (InvalidOperation, ValueError):
                return None
        try:
            return self.type.coerce(v)
        except (ValueError, TypeError):
            return v


def cast(expr, type_):
    return Cast(expr, type_)


class JsonItem(ColumnElement):
    """col["key"] (jsonb ->) and .astext (->>)."""

    def __init__(self, expr, key, astext, base=None):
        self.expr = base if base is not None else expr
        self.key = key
        self.astext_ = astext
        self.type = String() if astext else JSON()
        self._from_text = base is not None  # created by .astext on an item

    def models(self):
        return self.expr.models()

    def __getitem__(self, key):
        return JsonItem(self, key, False)

    @property
    def astext(self):
        return JsonItem(self, None, True, base=self)

    def eval(self, ctx):
        v = self.expr.eval(ctx)
        if self.key is not None:
            if isinstance(v, dict):
                v = v.get(str(self.key))
            elif isinstance(v, list) and isinstance(self.key, int):
                v = v[self.key] if -len(v) <= self.key < len(v) else None
            else:
                v = None
        return _json_text(v) if self.astext_ else v


_AGGS = {"sum", "count", "max", "min", "avg", "array_agg", "bool_or", "bool_and", "string_agg"}


class FuncCall(ColumnElement):
    def __init__(self, name, args):
        self.name = name.lower()
        self.args = [_lit(a) for a in args]
        first = self.args[0] if self.args else None
        if self.name == "count":
            self.type = Integer()
        elif self.name in ("lower", "upper", "trim", "concat", "string_agg"):
            self.type = String()
        else:
            self.type = getattr(first, "type", None)

    def models(self):
        m = set()
        for a in self.args:
            m |= a.models()
        return m

    def is_agg(self):
        return self.name in _AGGS or any(a.is_agg() for a in self.args)

    def eval(self, ctx):
        n = self.name
        if n in _AGGS:
            rows = ctx.rows if isinstance(ctx, _Group) else [ctx]
            if n == "count":
                if not self.args:
                    return len(rows)
                arg = self.args[0]
                if isinstance(arg, Distinct):
                    return len({_hashable(arg.eval(r)) for r in rows} - {None})
                return sum(1 for r in rows if arg.eval(r) is not None)
            vals = [self.args[0].eval(r) for r in rows]
            if isinstance(self.args[0], Distinct):
                seen, uniq = set(), []
                for v in vals:
                    h = _hashable(v)
                    if h not in seen:
                        seen.add(h)
                        uniq.append(v)
                vals = uniq
            vals = [v for v in vals if v is not None]
            if n == "array_agg":
                return vals or None
            if n == "string_agg":
                sep = self.args[1].eval(None) if len(self.args) > 1 else ","
                return sep.join(_as_text(v) for v in vals) if vals else None
            if not vals:
                return None
            if n == "sum":
                return functools.reduce(lambda a, b: a + b, vals)
            if n == "max":
                return functools.reduce(lambda a, b: b if _cmp_values(b, a) > 0 else a, vals)
            if n == "min":
                return functools.reduce(lambda a, b: b if _cmp_values(b, a) < 0 else a, vals)
            if n == "avg":
                total = functools.reduce(lambda a, b: a + b, vals)
                return Decimal(total) / len(vals) if not isinstance(total, float) else total / len(vals)
            if n == "bool_or":
                return any(vals)
            if n == "bool_and":
                return all(vals)
        vals = [a.eval(ctx) for a in self.args]
        if n == "coalesce":
            return next((v for v in vals if v is not None), None)
        if n in ("lower", "upper", "trim", "length", "char_length", "btrim"):
            v = vals[0] if vals else None
            if v is None:
                return None
            s = _as_text(v)
            return {"lower": s.lower(), "upper": s.upper(), "trim": s.strip(), "btrim": s.strip(),
                    "length": len(s), "char_length": len(s)}[n]
        if n == "abs":
            return None if vals[0] is None else abs(vals[0])
        if n == "round":
            if vals[0] is None:
                return None
            places = int(vals[1]) if len(vals) > 1 and vals[1] is not None else 0
            return Decimal(vals[0]).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        if n == "concat":
            return "".join(_as_text(v) for v in vals if v is not None)
        if n in ("greatest", "least"):
            vs = [v for v in vals if v is not None]
            if not vs:
                return None
            pick = (lambda a, b: b if _cmp_values(b, a) > 0 else a) if n == "greatest" else (lambda a, b: b if _cmp_values(b, a) < 0 else a)
            return functools.reduce(pick, vs)
        if n in ("now", "current_timestamp"):
            return datetime.now(timezone.utc)
        if n == "current_date":
            return datetime.now(timezone.utc).date()
        if n == "date":
            v = vals[0]
            return v.date() if isinstance(v, datetime) else v
        if n == "nullif":
            return None if vals[0] == vals[1] else vals[0]
        raise NotImplementedError(f"func.{n} is not supported on MongoDB")


class _FuncNamespace:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kw: FuncCall(name, args)


func = _FuncNamespace()


class TextClause(ClauseElement):
    def __init__(self, text):
        self.text = text

    def eval(self, ctx):
        raise NotImplementedError("raw SQL text() is not supported on MongoDB")


def text(s):
    return TextClause(s)


def _cmp_values(a, b) -> int:
    """Order two values like Postgres (NULLs last when ascending)."""
    if a is None and b is None:
        return 0
    if a is None:
        return 1
    if b is None:
        return -1
    a, b = _norm_pair(a, b)
    if isinstance(a, str) and isinstance(b, str):
        ka, kb = a.casefold(), b.casefold()
        if ka != kb:
            return -1 if ka < kb else 1
    try:
        if a < b:
            return -1
        if a > b:
            return 1
        return 0
    except TypeError:
        sa, sb = _as_text(a), _as_text(b)
        return (sa > sb) - (sa < sb)


# =========================================================== schema objects


class ForeignKey:
    def __init__(self, target, ondelete=None, onupdate=None, **kw):
        self.target = target
        self.table, _, self.column = str(target).partition(".")
        self.ondelete = (ondelete or "").upper() or None


class Index:
    def __init__(self, name, *columns, unique=False, **kw):
        self.name, self.unique = name, unique
        self.columns = [c if isinstance(c, str) else c.key for c in columns]
        self.partial_not_null = "postgresql_where" in kw


class UniqueConstraint:
    def __init__(self, *columns, name=None, **kw):
        self.name = name
        self.columns = [c if isinstance(c, str) else c.key for c in columns]


class CheckConstraint:
    def __init__(self, *a, **kw):
        pass


class PrimaryKeyConstraint:
    def __init__(self, *a, **kw):
        pass


class Table:
    def __init__(self, name, model, args):
        self.name, self.model = name, model
        self.indexes, self.uniques = [], []
        for a in args or ():
            if isinstance(a, Index):
                self.indexes.append(a)
            elif isinstance(a, UniqueConstraint):
                self.uniques.append(a)

    @property
    def columns(self):
        return list(self.model.__columns__.values())


_NO_DEFAULT = object()


class Column(ColumnElement):
    def __init__(self, *args, primary_key=False, nullable=None, default=None, onupdate=None, server_default=None,
                 unique=False, index=False, deferred=False, name=None, comment=None, insert_default=None, **kw):
        self.type = None
        self.foreign_keys: list[ForeignKey] = []
        for a in args:
            if isinstance(a, ForeignKey):
                self.foreign_keys.append(a)
            elif isinstance(a, type) and issubclass(a, TypeEngine):
                self.type = a()
            elif isinstance(a, TypeEngine):
                self.type = a
        self.primary_key = primary_key
        self.nullable = nullable
        # NOT NULL is checked only when the model says nullable=False (the old
        # tables came from the migrations, which may allow NULL elsewhere)
        self.not_null = primary_key or nullable is False
        self.default = insert_default if insert_default is not None else default
        self.server_default = server_default
        self.onupdate = onupdate
        self.unique, self.index = unique, index
        self.key = None
        self.model = None

    def __set_name__(self, owner, name):
        self.key = name
        self.model = owner

    @property
    def field(self) -> str:
        return "_id" if self.primary_key else self.key

    def models(self):
        return {self.model}

    def eval(self, ctx):
        if isinstance(ctx, _Group):
            if not ctx.rows:
                return None
            ctx = ctx.rows[0]
        vals = ctx.get(self.model) if ctx is not None else None
        return None if vals is None else vals.get(self.key)

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        st = _state(obj)
        if st.expired:
            _load_expired(obj)
        return obj.__dict__.get(self.key)

    def __set__(self, obj, value):
        st = _state(obj)
        if st.expired:
            _load_expired(obj)
        obj.__dict__[self.key] = value
        if st.session is not None:
            st.session._touched[id(obj)] = obj

    def __repr__(self):
        return f"<Column {getattr(self.model, '__name__', '?')}.{self.key}>"

    def default_value(self):
        d = self.default
        if d is None:
            d = self.server_default
            if isinstance(d, Literal):
                return d.value
            if isinstance(d, TextClause):
                t = d.text.strip().strip("'").lower()
                return {"true": True, "false": False, "now()": datetime.now(timezone.utc)}.get(t, d.text)
            return d
        if callable(d):
            if isinstance(d, type):
                return d()
            try:
                nparams = len([p for p in _pyinspect.signature(d).parameters.values()
                               if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)])
            except (TypeError, ValueError):
                nparams = 0
            return d(None) if nparams else d()
        return d


def mapped_column(*args, **kw) -> typing.Any:
    return Column(*args, **kw)


T = typing.TypeVar("T")


class Mapped(typing.Generic[T]):
    pass


# =========================================================== models and state


class _State:
    __slots__ = ("session", "persistent", "deleted", "expired", "committed", "rels", "rel_set", "batch")

    def __init__(self):
        self.session = None
        self.persistent = False
        self.deleted = False
        self.expired = False
        self.committed: dict = {}
        self.rels: dict = {}
        self.rel_set: set = set()
        self.batch = None  # the other objects loaded by the same query (relationships load for all at once)


def _state(obj) -> _State:
    st = obj.__dict__.get("_sa_state")
    if st is None:
        st = obj.__dict__["_sa_state"] = _State()
    return st


def _snap(v):
    return copy.deepcopy(v) if isinstance(v, (dict, list)) else v


def _pk(obj):
    return obj.__dict__.get(type(obj).__pk__.key)


_classes: dict[str, type] = {}
_tables: dict[str, type] = {}
_loader_criteria: dict[type, tuple] = {}


class _Metadata:
    @property
    def tables(self):
        return {name: cls.__table__ for name, cls in _tables.items()}

    def create_all(self, *a, **kw):
        pass

    def drop_all(self, *a, **kw):
        pass

    def sorted_tables(self):
        return list(self.tables.values())


class DeclarativeBase:
    metadata = _Metadata()
    __columns__: dict
    __relationships__: dict

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if "__tablename__" not in cls.__dict__:
            return
        try:
            anns = _pyinspect.get_annotations(cls)
        except Exception:  # noqa: BLE001
            anns = cls.__dict__.get("__annotations__", {})
        cols: dict[str, Column] = {}
        rels: dict[str, Relationship] = {}
        for base in reversed(cls.__mro__[1:]):
            cols.update(getattr(base, "__columns__", {}) or {})
        for k, v in list(cls.__dict__.items()):
            if isinstance(v, Column):
                t, optional = _from_annotation(anns.get(k)) if k in anns else (None, True)
                if v.type is None:
                    v.type = t or String()
                if v.nullable is None:
                    v.nullable = False if v.primary_key else optional
                cols[k] = v
            elif isinstance(v, Relationship):
                v._annotation = anns.get(k)
                rels[k] = v
        cls.__columns__ = cols
        cls.__relationships__ = rels
        pks = [c for c in cols.values() if c.primary_key]
        if len(pks) != 1:
            raise InvalidRequestError(f"{cls.__name__}: exactly one primary key column is needed")
        cls.__pk__ = pks[0]
        cls.__table__ = Table(cls.__tablename__, cls, cls.__dict__.get("__table_args__"))
        _classes[cls.__name__] = cls
        _tables[cls.__tablename__] = cls

    def __init__(self, **kw):
        _state(self)
        cls = type(self)
        for k, v in kw.items():
            if k not in cls.__columns__ and k not in cls.__relationships__ and not hasattr(cls, k):
                raise TypeError(f"{k!r} is an invalid keyword argument for {cls.__name__}")
            setattr(self, k, v)


def register_loader_criteria(model, criteria, option_key: str) -> None:
    """Rows hidden from every query / get of `model` unless the query sets
    execution_options(**{option_key: True}) (e.g. archived invoices)."""
    _loader_criteria[model] = (criteria, option_key)


def _criteria_for(model, opts: dict):
    c = _loader_criteria.get(model)
    if c is None or opts.get(c[1]):
        return None
    return c[0](model)


def _decode(cls, doc) -> dict:
    out = {}
    for key, col in cls.__columns__.items():
        v = doc.get(col.field)
        out[key] = None if v is None else col.type.from_db(v)
    return out


def _encode(obj) -> dict:
    cls = type(obj)
    doc = {}
    for key, col in cls.__columns__.items():
        v = obj.__dict__.get(key)
        try:
            doc[col.field] = col.type.to_db(v)
        except (ValueError, TypeError) as exc:
            raise IntegrityError(f"{cls.__tablename__}.{key}: {exc}", exc) from exc
    return doc


def _apply(obj, values: dict) -> None:
    st = _state(obj)
    obj.__dict__.update(values)
    st.committed = {k: _snap(v) for k, v in values.items()}
    st.expired = False
    st.rels.clear()
    st.rel_set.clear()


def _load_expired(obj) -> None:
    st = _state(obj)
    st.expired = False
    sess = st.session
    if sess is None or not st.persistent:
        return
    cls = type(obj)
    doc = sess._coll(cls).find_one({"_id": cls.__pk__.type.to_db(_pk(obj))})
    if doc is None:
        raise ObjectDeletedError(f"{cls.__name__} {_pk(obj)} was deleted")
    _apply(obj, _decode(cls, doc))


def _changed_keys(obj) -> list[str]:
    st = _state(obj)
    out = []
    for key in type(obj).__columns__:
        cur = obj.__dict__.get(key)
        old = st.committed.get(key)
        try:
            if cur is old:
                continue
            if isinstance(cur, (dict, list)) or isinstance(old, (dict, list)):
                if cur != old:
                    out.append(key)
                continue
            if cur is None or old is None:
                out.append(key)
                continue
            a, b = _norm_pair(cur, old)
            if isinstance(a, bool) != isinstance(b, bool) or not (a == b):
                out.append(key)
        except TypeError:
            out.append(key)
    return out


# =========================================================== relationships


_CASCADE_ALL = {"save-update", "merge", "delete", "refresh-expire", "expunge"}


class Relationship:
    def __init__(self, argument=None, *, back_populates=None, backref=None, cascade="save-update, merge", order_by=None,
                 lazy="select", uselist=None, foreign_keys=None, passive_deletes=False, viewonly=False, **kw):
        self.argument = argument
        self.back_populates = back_populates
        self.cascade_set = set()
        for part in (cascade or "").split(","):
            part = part.strip()
            if part == "all":
                self.cascade_set |= _CASCADE_ALL
            elif part:
                self.cascade_set.add(part)
        self._order_by = order_by
        self._uselist = uselist
        self._foreign_keys = foreign_keys
        self.viewonly = viewonly
        self._annotation = None
        self._ready = False
        self.key = None
        self.model = None

    def __set_name__(self, owner, name):
        self.key, self.model = name, owner

    def _setup(self):
        if self._ready:
            return
        arg = self.argument
        if arg is None:
            ann = self._annotation
            inner = getattr(ann, "__args__", (None,))[0]
            if typing.get_origin(inner) in (list, set, typing.List):
                inner = typing.get_args(inner)[0]
                if self._uselist is None:
                    self._uselist = True
            if isinstance(inner, typing.ForwardRef):
                inner = inner.__forward_arg__
            arg = inner
        if isinstance(arg, str):
            arg = _classes[arg.split(".")[-1]]
        elif callable(arg) and not isinstance(arg, type):
            arg = arg()
        self.target = arg
        local = [c for c in self.model.__columns__.values() if any(fk.table == arg.__tablename__ for fk in c.foreign_keys)]
        if self._foreign_keys is not None:
            fks = self._foreign_keys if isinstance(self._foreign_keys, (list, tuple)) else [self._foreign_keys]
            fks = [self._resolve_col(f) for f in fks]
            local = [c for c in fks if c.model is self.model]
        if local and self._uselist is not True:
            self.direction = "m2o"
            self.local_col = local[0]
            self.uselist = False
        else:
            remote = [c for c in arg.__columns__.values() if any(fk.table == self.model.__tablename__ for fk in c.foreign_keys)]
            if self._foreign_keys is not None:
                remote = [self._resolve_col(f) for f in (self._foreign_keys if isinstance(self._foreign_keys, (list, tuple)) else [self._foreign_keys])]
            if not remote:
                raise InvalidRequestError(f"{self.model.__name__}.{self.key}: no foreign key to {arg.__name__}")
            self.direction = "o2m"
            self.remote_col = remote[0]
            self.uselist = self._uselist if self._uselist is not None else True
        ob = self._order_by
        if ob is None:
            self.order_by = []
        else:
            obs = ob if isinstance(ob, (list, tuple)) else [ob]
            self.order_by = [self._resolve_col(o) if isinstance(o, str) else o for o in obs]
        self._ready = True

    @staticmethod
    def _resolve_col(ref):
        if isinstance(ref, str):
            cname, _, attr = ref.partition(".")
            return getattr(_classes[cname], attr)
        return ref

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        st = _state(obj)
        if st.expired:
            _load_expired(obj)
        if self.key in st.rels:
            return st.rels[self.key]
        self._setup()
        sess = st.session
        if sess is not None and st.persistent and not st.deleted:
            objs = [obj]
            for o in st.batch or ():
                ost = _state(o)
                if o is not obj and ost.session is sess and ost.persistent and not ost.expired and not ost.deleted \
                        and self.key not in ost.rels:
                    objs.append(o)
            _batch_load(sess, self, objs)
            return st.rels[self.key]
        if self.direction == "o2m":
            items = []
            pid = _pk(obj)
            if st.persistent and sess is not None and pid is not None:
                items = sess._load_children(self, pid)
            val = InstrumentedList(obj, self, items) if self.uselist else (items[0] if items else None)
        else:
            fk = obj.__dict__.get(self.local_col.key)
            val = None
            if fk is not None and sess is not None:
                val = sess.get(self.target, fk, _relationship_load=True)
        st.rels[self.key] = val
        return val

    def __set__(self, obj, value):
        st = _state(obj)
        if st.expired:
            _load_expired(obj)
        self._setup()
        if self.direction == "o2m" and self.uselist:
            old = self.__get__(obj)
            new = InstrumentedList(obj, self, [])
            for x in value or []:
                new.append(x)
            gone = [x for x in old if not any(x is y for y in new)]
            new._removed = [x for x in old._removed if not any(x is y for y in new)] + gone
            st.rels[self.key] = new
        else:
            st.rels[self.key] = value
            st.rel_set.add(self.key)
            if self.direction == "m2o":
                if value is None:
                    setattr(obj, self.local_col.key, None)
                else:
                    vid = _pk(value)
                    if vid is not None:
                        setattr(obj, self.local_col.key, vid)
                    if self.back_populates:
                        coll = _state(value).rels.get(self.back_populates)
                        if isinstance(coll, list) and not any(x is obj for x in coll):
                            list.append(coll, obj)
                    if st.session is not None:
                        st.session._cascade_add(value)
        if st.session is not None:
            st.session._touched[id(obj)] = obj


def _batch_load(sess, rel, objs) -> list:
    """Load `rel` for all `objs` with one query (like selectinload). Returns the loaded objects."""
    rel._setup()
    opts = {k: True for k in {v[1] for v in _loader_criteria.values()}}  # relationship loads see archived rows
    if rel.direction == "o2m":
        ids = [_pk(o) for o in objs if _pk(o) is not None]
        children = []
        if ids:
            q = Query(sess, [rel.target]).filter(rel.remote_col.in_(ids)).execution_options(**opts)
            if rel.order_by:
                q = q.order_by(*rel.order_by)
            children = q.all()
        groups: dict = {}
        for ch in children:
            groups.setdefault(_hashable(ch.__dict__.get(rel.remote_col.key)), []).append(ch)
        for o in objs:
            items = groups.get(_hashable(_pk(o)), [])
            _state(o).rels[rel.key] = InstrumentedList(o, rel, items) if rel.uselist else (items[0] if items else None)
            if rel.back_populates:
                for ch in items:
                    _state(ch).rels.setdefault(rel.back_populates, o)
        return children
    fks = []
    for o in objs:
        v = o.__dict__.get(rel.local_col.key)
        if v is not None and v not in fks:
            fks.append(v)
    found = {}
    if fks:
        tpk = rel.target.__pk__
        for t in Query(sess, [rel.target]).filter(tpk.in_(fks)).execution_options(**opts).all():
            found[_hashable(_pk(t))] = t
    for o in objs:
        v = o.__dict__.get(rel.local_col.key)
        _state(o).rels[rel.key] = None if v is None else found.get(_hashable(rel.local_col.type.coerce(v)))
    return list(found.values())


def relationship(argument=None, **kw) -> typing.Any:
    return Relationship(argument, **kw)


class InstrumentedList(list):
    def __init__(self, owner, rel, items):
        super().__init__(items)
        self._owner, self._rel = owner, rel
        self._removed: list = []

    def _link(self, child):
        rel = self._rel
        cst = _state(child)
        if rel.back_populates:
            cst.rels[rel.back_populates] = self._owner
        pid = _pk(self._owner)
        if pid is not None and child.__dict__.get(rel.remote_col.key) != pid:
            setattr(child, rel.remote_col.key, pid)
        self._removed = [x for x in self._removed if x is not child]
        sess = _state(self._owner).session
        if sess is not None:
            sess._cascade_add(child)
            sess._touched[id(self._owner)] = self._owner

    def _unlink(self, child):
        if not any(x is child for x in self._removed):
            self._removed.append(child)
        sess = _state(self._owner).session
        if sess is not None:
            sess._touched[id(self._owner)] = self._owner

    def append(self, child):
        self._link(child)
        super().append(child)

    def insert(self, i, child):
        self._link(child)
        super().insert(i, child)

    def extend(self, items):
        for x in list(items):
            self.append(x)

    def __iadd__(self, items):
        self.extend(items)
        return self

    def remove(self, child):
        super().remove(child)
        self._unlink(child)

    def pop(self, i=-1):
        child = super().pop(i)
        self._unlink(child)
        return child

    def clear(self):
        for x in list(self):
            self._unlink(x)
        super().clear()

    def __setitem__(self, i, value):
        old = self[i]
        olds = old if isinstance(i, slice) else [old]
        news = list(value) if isinstance(i, slice) else [value]
        for x in news:
            self._link(x)
        super().__setitem__(i, value if not isinstance(i, slice) else news)
        for x in olds:
            if not any(x is y for y in self):
                self._unlink(x)

    def __delitem__(self, i):
        olds = self[i] if isinstance(i, slice) else [self[i]]
        super().__delitem__(i)
        for x in olds:
            self._unlink(x)

    def sort(self, *a, **kw):
        super().sort(*a, **kw)


# =========================================================== options (accepted, no effect)


class _Option:
    """Loader options. selectinload / joinedload / subqueryload: the
    relationships are loaded for all results at once; the rest do nothing."""

    def __init__(self, path=None):
        self.path = list(path or [])

    def _chain(self, *a, **kw):
        return _Option(self.path + [a[0]] if a and isinstance(a[0], Relationship) else self.path)

    selectinload = joinedload = subqueryload = immediateload = _chain

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **kw: self


def selectinload(*a, **kw):
    return _Option([a[0]] if a and isinstance(a[0], Relationship) else [])


joinedload = subqueryload = immediateload = selectinload


def _noop_option(*a, **kw):
    return _Option()


lazyload = noload = raiseload = contains_eager = load_only = undefer = defer = _noop_option


def with_loader_criteria(*a, **kw):
    return _Option()


# =========================================================== events


_listeners: dict[str, list] = {}


class _EventAPI:
    def listen(self, target, name, fn, **kw):
        _listeners.setdefault(name, []).append(fn)

    def listens_for(self, target, name, **kw):
        def deco(fn):
            self.listen(target, name, fn)
            return fn
        return deco

    def remove(self, target, name, fn):
        if fn in _listeners.get(name, []):
            _listeners[name].remove(fn)

    def contains(self, target, name, fn):
        return fn in _listeners.get(name, [])


event = _EventAPI()


def _fire(name, *args):
    for fn in list(_listeners.get(name, [])):
        fn(*args)


# =========================================================== inspect()


class _History(typing.NamedTuple):
    added: list
    unchanged: list
    deleted: list

    def has_changes(self):
        return bool(self.added or self.deleted)

    def empty(self):
        return not (self.added or self.unchanged or self.deleted)


class _AttrState:
    def __init__(self, obj, key):
        self.obj, self.key = obj, key

    @property
    def value(self):
        return getattr(self.obj, self.key)

    @property
    def loaded_value(self):
        return self.obj.__dict__.get(self.key)

    @property
    def history(self) -> _History:
        st = _state(self.obj)
        cur = self.obj.__dict__.get(self.key)
        if not st.persistent:
            return _History([cur] if cur is not None else [], [], [])
        if self.key not in st.committed:
            return _History([], [cur] if cur is not None else [], [])
        if self.key in _changed_keys_only(self.obj, self.key):
            old = st.committed.get(self.key)
            return _History([cur], [], [old] if old is not None else [])
        return _History([], [cur] if cur is not None else [], [])


def _changed_keys_only(obj, key):
    return [k for k in _changed_keys(obj) if k == key]


class _ColAttr:
    def __init__(self, key, col):
        self.key, self.column = key, col
        self.columns = [col]


class _Mapper:
    def __init__(self, cls):
        self.class_ = cls
        self.column_attrs = [_ColAttr(k, c) for k, c in cls.__columns__.items()]
        self.relationships = list(cls.__relationships__.values())
        self.columns = list(cls.__columns__.values())
        self.primary_key = [cls.__pk__]
        self.local_table = self.persist_selectable = cls.__table__


class _InstanceState:
    def __init__(self, obj):
        self.obj = obj
        self.mapper = _Mapper(type(obj))
        self.attrs = {k: _AttrState(obj, k) for k in list(type(obj).__columns__) + list(type(obj).__relationships__)}

    @property
    def session(self):
        return _state(self.obj).session

    @property
    def persistent(self):
        st = _state(self.obj)
        return st.persistent and not st.deleted

    @property
    def pending(self):
        st = _state(self.obj)
        return st.session is not None and not st.persistent

    @property
    def transient(self):
        st = _state(self.obj)
        return st.session is None and not st.persistent

    @property
    def detached(self):
        st = _state(self.obj)
        return st.session is None and st.persistent

    @property
    def deleted(self):
        return _state(self.obj).deleted

    @property
    def modified(self):
        return bool(_changed_keys(self.obj))

    @property
    def identity(self):
        return (_pk(self.obj),) if _state(self.obj).persistent else None

    @property
    def expired(self):
        return _state(self.obj).expired


def inspect(obj):
    if isinstance(obj, type) and issubclass(obj, DeclarativeBase):
        return _Mapper(obj)
    return _InstanceState(obj)


def object_session(obj):
    return _state(obj).session


def flag_modified(obj, key):
    st = _state(obj)
    st.committed.pop(key, None)
    st.committed[key] = object()  # always differs
    if st.session is not None:
        st.session._touched[id(obj)] = obj


attributes = _types.SimpleNamespace(flag_modified=flag_modified)


# =========================================================== Row


class Row(tuple):
    def __new__(cls, values, fields):
        r = super().__new__(cls, values)
        r._fields = tuple(fields)
        return r

    def __getattr__(self, name):
        try:
            i = self._fields.index(name)
        except ValueError:
            raise AttributeError(name) from None
        return self[i]

    @property
    def _mapping(self):
        return dict(zip(self._fields, self))

    def _asdict(self):
        return self._mapping

    @property
    def _t(self):
        return tuple(self)


def _field_name(e) -> str:
    if isinstance(e, type):
        return e.__name__
    if isinstance(e, Column):
        return e.key
    if isinstance(e, Label):
        return e.name
    if isinstance(e, FuncCall):
        return e.name
    if isinstance(e, Distinct):
        return _field_name(e.expr)
    return "anon"


# =========================================================== MongoDB filter pushdown


def _push(expr, model, exact_ref: list) -> dict | None:
    """A MongoDB filter that matches at least the rows `expr` matches (None:
    can't help). exact_ref[0] is cleared when the filter may match more."""
    def inexact():
        exact_ref[0] = False

    if isinstance(expr, BoolOp):
        parts = []
        for x in expr.items:
            p = _push(x, model, exact_ref)
            if p is None:
                if expr.op == "or":
                    inexact()
                    return None
                inexact()
                continue
            parts.append(p)
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return {"$and" if expr.op == "and" else "$or": parts}
    if isinstance(expr, Literal):
        if expr.value is True:
            return {}
        if expr.value is False or expr.value is None:
            return {"_id": {"$exists": False}}
        inexact()
        return None
    if isinstance(expr, BinOp) and isinstance(expr.left, Column) and expr.left.model is model \
            and isinstance(expr.right, Literal):
        col, v = expr.left, expr.right.value
        if v is None:
            return {"_id": {"$exists": False}}
        try:
            enc = col.type.to_db(col.type.coerce(v))
        except Exception:  # noqa: BLE001
            inexact()
            return None
        if isinstance(col.type, JSON):
            inexact()
            return None
        if expr.op == "eq":
            return {col.field: enc}
        if expr.op == "ne":
            return {col.field: {"$nin": [enc, None]}}
        op = {"lt": "$lt", "le": "$lte", "gt": "$gt", "ge": "$gte"}[expr.op]
        if isinstance(col.type, (String, Enum)) and not isinstance(col.type, UUID):
            inexact()  # Postgres collation; check in Python
            return None
        return {col.field: {op: enc}}
    if isinstance(expr, InOp) and isinstance(expr.expr, Column) and expr.expr.model is model:
        vals = expr.literal_values()
        if vals is None:
            inexact()
            return None
        col = expr.expr
        try:
            enc = [col.type.to_db(col.type.coerce(v)) for v in vals if v is not None]
        except Exception:  # noqa: BLE001
            inexact()
            return None
        if expr.negate:
            if any(v is None for v in vals):
                return {"_id": {"$exists": False}}
            return {col.field: {"$nin": enc + [None]}}
        return {col.field: {"$in": enc}}
    if isinstance(expr, IsOp) and isinstance(expr.expr, Column) and expr.expr.model is model:
        col = expr.expr
        target = expr.value.value if isinstance(expr.value, Literal) else expr.value
        if target is None:
            return {col.field: {"$ne": None}} if expr.negate else {col.field: None}
        if isinstance(target, bool):
            if expr.negate:
                return {col.field: {"$ne": target}}  # SQL: IS NOT TRUE includes NULL
            return {col.field: target}
    inexact()
    return None


def _conjuncts(crit):
    out = []
    for c in crit:
        c = _lit(c)
        if isinstance(c, BoolOp) and c.op == "and":
            out.extend(_conjuncts(c.items))
        else:
            out.append(c)
    return out


# =========================================================== Query


class Query:
    def __init__(self, session, entities):
        self.session = session
        self._entities = list(entities)
        self._filters: list = []
        self._joins: list = []
        self._order: list = []
        self._group: list = []
        self._limit = None
        self._offset = None
        self._distinct = False
        self._opts: dict = {}
        self._populate = False
        self._primary = self._find_primary()

    def _find_primary(self):
        for e in self._entities:
            if isinstance(e, type) and issubclass(e, DeclarativeBase):
                return e
            if isinstance(e, Relationship):
                continue
            ms = e.models() if isinstance(e, ClauseElement) else set()
            if ms:
                return next(iter(sorted(ms, key=lambda m: self._order_hint(e, m))))
        raise InvalidRequestError("query has no table")

    @staticmethod
    def _order_hint(e, m):
        return 0

    def _copy(self):
        q = Query.__new__(Query)
        q.__dict__ = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v) for k, v in self.__dict__.items()}
        return q

    # ---- building
    def filter(self, *crit):
        q = self._copy()
        q._filters.extend(_lit(c) for c in crit)
        return q

    where = filter

    def filter_by(self, **kw):
        model = self._joins[-1][0] if self._joins else self._primary
        return self.filter(*[getattr(model, k) == v for k, v in kw.items()])

    def join(self, target, onclause=None, isouter=False, full=False):
        if isinstance(target, Relationship):
            target._setup()
            rel = target
            target = rel.target
            if rel.direction == "m2o":
                onclause = rel.target.__pk__ == rel.local_col
            else:
                onclause = rel.remote_col == rel.model.__pk__
        q = self._copy()
        q._joins.append((target, onclause, isouter))
        return q

    def outerjoin(self, target, onclause=None, **kw):
        return self.join(target, onclause, isouter=True)

    def order_by(self, *cols):
        q = self._copy()
        if len(cols) == 1 and cols[0] is None:
            q._order = []
        else:
            q._order.extend(c if isinstance(c, Order) else Order(_lit(c), False) for c in cols)
        return q

    def group_by(self, *cols):
        q = self._copy()
        q._group.extend(cols)
        return q

    def having(self, *crit):
        raise NotImplementedError("having() is not supported")

    def limit(self, n):
        q = self._copy()
        q._limit = n
        return q

    def offset(self, n):
        q = self._copy()
        q._offset = n
        return q

    def slice(self, a, b):
        return self.offset(a).limit(b - a)

    def distinct(self, *a):
        q = self._copy()
        q._distinct = True
        return q

    def options(self, *a):
        q = self._copy()
        q._loaders = list(getattr(self, "_loaders", [])) + [o for o in a if isinstance(o, _Option) and o.path]
        return q

    def execution_options(self, **kw):
        q = self._copy()
        q._opts.update(kw)
        return q

    def with_for_update(self, *a, **kw):
        return self

    def populate_existing(self):
        q = self._copy()
        q._populate = True
        return q

    def enable_eagerloads(self, *a):
        return self

    def autoflush(self, *a):
        return self

    def params(self, *a, **kw):
        return self

    def select_from(self, *a):
        return self

    def with_entities(self, *entities):
        q = self._copy()
        q._entities = list(entities)
        return q

    # ---- running
    def _froms(self):
        return [self._primary] + [j[0] for j in self._joins]

    def _criteria(self):
        crit = list(self._filters)
        for m in dict.fromkeys(self._froms()):
            lc = _criteria_for(m, self._opts)
            if lc is not None:
                crit.append(lc)
        return _conjuncts(crit)

    def _model_filter(self, model, crit, exact_ref):
        parts = []
        for c in crit:
            if c.models() <= {model} and c.models():
                p = _push(c, model, exact_ref)
                if p is not None:
                    parts.append(p)
            elif isinstance(c, Literal):
                p = _push(c, model, exact_ref)
                if p is not None:
                    parts.append(p)
            else:
                exact_ref[0] = False
        if not parts:
            return {}
        return parts[0] if len(parts) == 1 else {"$and": parts}

    def _rows(self, use_db_paging=True):
        """[(ctx, grouped)] after where, joins, group by, order by, offset/limit."""
        sess = self.session
        crit = self._criteria()
        primary = self._primary
        exact = [True]
        mfilter = self._model_filter(primary, crit, exact)
        has_agg = any(isinstance(e, ClauseElement) and e.is_agg() for e in self._entities)
        cursor_kw = {}
        paged = False
        if (use_db_paging and exact[0] and not self._joins and not self._group and not has_agg and not self._distinct
                and (self._limit is not None or self._offset)):
            sort = []
            ok = True
            for o in self._order:
                e = o.expr
                if not (isinstance(e, Column) and e.model is primary and e.type.sortable_in_db and e.not_null):
                    ok = False
                    break
                sort.append((e.field, -1 if o.desc_ else 1))
            if ok:
                cursor_kw = {"sort": sort or None, "skip": self._offset or 0, "limit": self._limit or 0}
                paged = True
        docs = sess._find(primary, mfilter, **cursor_kw)
        rows = [{primary: _decode(primary, d), ("doc", primary): d} for d in docs]
        for target, on, outer in self._joins:
            rows = self._join(rows, target, on, outer, crit)
        rows = [r for r in rows if all(_truth(c.eval(r)) for c in crit)]
        if self._group or has_agg:
            groups: OrderedDict = OrderedDict()
            for r in rows:
                key = tuple(_hashable(g.eval(r)) for g in self._group)
                groups.setdefault(key, []).append(r)
            if not self._group and not groups:
                groups[()] = []
            ctxs = [_Group(g) for g in groups.values()]
        else:
            ctxs = rows
        if self._order:
            orders = self._order

            def cmp(a, b):
                for o in orders:
                    c = _cmp_values(o.expr.eval(a), o.expr.eval(b))
                    if c:
                        return -c if o.desc_ else c
                return 0
            ctxs = sorted(ctxs, key=functools.cmp_to_key(cmp))
        return ctxs, paged

    def _join(self, rows, target, on, outer, crit):
        sess = self.session
        known = set()
        for r in rows[:1]:
            known = {k for k in r if isinstance(k, type)}
        if not rows:
            known = set(self._froms()[: self._froms().index(target)])
        if on is None:
            on = self._infer_on(target, known)
        pairs = []
        for c in _conjuncts([on]):
            if isinstance(c, BinOp) and c.op == "eq":
                if isinstance(c.left, Column) and c.left.model is target and c.right.models() and c.right.models() <= known:
                    pairs.append((c.left, c.right))
                elif isinstance(c.right, Column) and c.right.model is target and c.left.models() and c.left.models() <= known:
                    pairs.append((c.right, c.left))
        exact = [True]
        tfilter = {} if outer else self._model_filter(target, crit, exact)
        index = None
        if pairs:
            tcol, other = pairs[0]
            keys = []
            seen = set()
            for r in rows:
                v = other.eval(r)
                if v is None:
                    continue
                try:
                    enc = tcol.type.to_db(tcol.type.coerce(v))
                except Exception:  # noqa: BLE001
                    continue
                if _hashable(enc) not in seen:
                    seen.add(_hashable(enc))
                    keys.append(enc)
            cond = {tcol.field: {"$in": keys}}
            tfilter = {"$and": [tfilter, cond]} if tfilter else cond
            tdocs = sess._find(target, tfilter) if keys else []
            index = {}
            for d in tdocs:
                vals = _decode(target, d)
                index.setdefault(_hashable(vals[tcol.key]), []).append((vals, d))
        else:
            tdocs = [(_decode(target, d), d) for d in sess._find(target, tfilter)]
        out = []
        for r in rows:
            if index is not None:
                v = pairs[0][1].eval(r)
                try:
                    v = pairs[0][0].type.coerce(v)
                except Exception:  # noqa: BLE001
                    pass
                cands = index.get(_hashable(v), [])
            else:
                cands = tdocs
            hit = False
            for vals, d in cands:
                r2 = dict(r)
                r2[target] = vals
                r2[("doc", target)] = d
                if _truth(on.eval(r2)):
                    out.append(r2)
                    hit = True
            if not hit and outer:
                r2 = dict(r)
                r2[target] = None
                out.append(r2)
        return out

    @staticmethod
    def _infer_on(target, known):
        for m in known:
            for c in target.__columns__.values():
                if any(fk.table == m.__tablename__ for fk in c.foreign_keys):
                    return c == m.__pk__
            for c in m.__columns__.values():
                if any(fk.table == target.__tablename__ for fk in c.foreign_keys):
                    return target.__pk__ == c
        raise InvalidRequestError(f"can't work out how to join {target.__name__}")

    def _project(self, ctx):
        out = []
        for e in self._entities:
            if isinstance(e, type) and issubclass(e, DeclarativeBase):
                if isinstance(ctx, _Group):
                    ctx2 = ctx.rows[0] if ctx.rows else {}
                else:
                    ctx2 = ctx
                doc = ctx2.get(("doc", e))
                out.append(None if doc is None else self.session._load(e, doc, populate=self._populate))
            else:
                out.append(e.eval(ctx))
        return out

    def _results(self):
        ctxs, paged = self._rows()
        single_model = len(self._entities) == 1 and isinstance(self._entities[0], type)
        fields = [_field_name(e) for e in self._entities]
        res = []
        for c in ctxs:
            vals = self._project(c)
            res.append(vals[0] if single_model else Row(vals, fields))
        if self._distinct:
            seen, uniq = set(), []
            for r in res:
                h = ("o", id(r)) if single_model else tuple(_hashable(x) for x in r)
                if h not in seen:
                    seen.add(h)
                    uniq.append(r)
            res = uniq
        if not paged:
            start = self._offset or 0
            res = res[start:] if self._limit is None else res[start:start + self._limit]
        if single_model and len(res) > 1:
            batch = [o for o in res if o is not None]
            for o in batch:
                _state(o).batch = batch
        for opt in getattr(self, "_loaders", []):
            objs = [o for o in res if o is not None] if single_model else []
            for rel in opt.path:
                objs = [o for o in objs if isinstance(o, rel.model) and rel.key not in _state(o).rels]
                if not objs:
                    break
                objs = _batch_load(self.session, rel, objs)
        return res

    def all(self):
        return self._results()

    def __iter__(self):
        return iter(self._results())

    def first(self):
        res = self.limit(1)._results() if self._limit is None or self._limit > 1 else self._results()
        return res[0] if res else None

    def one(self):
        res = self.limit(2)._results()
        if not res:
            raise NoResultFound("No row was found when one was required")
        if len(res) > 1:
            raise MultipleResultsFound("Multiple rows were found when exactly one was required")
        return res[0]

    def one_or_none(self):
        res = self.limit(2)._results()
        if len(res) > 1:
            raise MultipleResultsFound("Multiple rows were found when one or none was required")
        return res[0] if res else None

    def scalar(self):
        res = self._results()
        if not res:
            return None
        if len(res) > 1:
            raise MultipleResultsFound("Multiple rows were found when one or none was required")
        r = res[0]
        return r[0] if isinstance(r, tuple) else r

    def count(self):
        crit = self._criteria()
        exact = [True]
        mfilter = self._model_filter(self._primary, crit, exact)
        if exact[0] and not self._joins and not self._group and not self._distinct and self._limit is None and not self._offset \
                and len(self._entities) == 1 and isinstance(self._entities[0], type):
            return self.session._count(self._primary, mfilter)
        return len(self._results())

    def exists(self):
        return Literal(self.first() is not None)

    def get(self, ident):
        return self.session.get(self._primary, ident, execution_options=self._opts)

    def _matching_docs(self):
        q = self.with_entities(self._primary)
        q._order, q._limit, q._offset = [], None, None
        ctxs, _ = q._rows(use_db_paging=False)
        return [c[("doc", self._primary)] for c in ctxs]

    def delete(self, synchronize_session=None):
        docs = self._matching_docs()
        if not docs:
            return 0
        self.session._delete_docs(self._primary, [d["_id"] for d in docs])
        for d in docs:
            obj = self.session._identity.pop(self.session._key(self._primary, d["_id"], encoded=True), None)
            if obj is not None:
                st = _state(obj)
                st.deleted, st.persistent = True, False
        return len(docs)

    def update(self, values: dict, synchronize_session=None):
        docs = self._matching_docs()
        if not docs:
            return 0
        model = self._primary
        sets_py = {}
        for k, v in values.items():
            col = k if isinstance(k, Column) else model.__columns__[k]
            sets_py[col.key] = v
        sess = self.session
        for d in docs:
            vals = _decode(model, d)
            ctx = {model: vals}
            new = {}
            for key, v in sets_py.items():
                new[key] = v.eval(ctx) if isinstance(v, ClauseElement) else v
            sets = {model.__columns__[k].field: model.__columns__[k].type.to_db(v) for k, v in new.items()}
            for key, col in model.__columns__.items():
                if col.onupdate is not None and key not in new:
                    ov = col.onupdate() if callable(col.onupdate) else col.onupdate
                    sets[col.field] = col.type.to_db(ov)
                    new[key] = ov
            sess._update_doc(model, d["_id"], sets)
            obj = sess._identity.get(sess._key(model, d["_id"], encoded=True))
            if obj is not None:
                for k, v in new.items():
                    obj.__dict__[k] = model.__columns__[k].type.from_db(model.__columns__[k].type.to_db(v))
                    _state(obj).committed[k] = _snap(obj.__dict__[k])
        return len(docs)

    def subquery(self):
        return self

    def scalar_subquery(self):
        return self

    def __repr__(self):
        return f"<Query {self._primary.__name__}>"


# =========================================================== Session


class _IdentityMap(dict):
    def get(self, key, default=None):  # accepts SQLAlchemy keys: (cls, (id,), None)
        if isinstance(key, tuple) and len(key) == 3 and isinstance(key[1], tuple):
            cls, ident = key[0], key[1][0]
            try:
                ident = cls.__pk__.type.to_db(ident)
            except Exception:  # noqa: BLE001
                return default
            return super().get((cls, ident), default)
        return super().get(key, default)

    def values(self):
        return list(super().values())


class _UndoMark:
    pass


class Session:
    def __init__(self, bind=None, autoflush=False, expire_on_commit=True, autocommit=False, info=None, **kw):
        self._bind = bind
        self._database = None
        self.expire_on_commit = expire_on_commit
        self.autoflush = autoflush
        self.info: dict = dict(info or {})
        self._identity = _IdentityMap()
        self._new: list = []
        self._deleted: list = []
        self._touched: dict = {}
        self._undo: list = []
        self._flushed_new: list = []
        self._flushed_deleted: list = []
        self._in_flush = False

    # ---- plumbing
    @property
    def bind(self):
        return self._db

    def get_bind(self, *a, **kw):
        return self._db

    @property
    def _db(self):
        if self._database is None:
            b = self._bind
            self._database = b() if callable(b) and not hasattr(b, "get_collection") else b
        return self._database

    def _coll(self, cls):
        return self._db[cls.__tablename__]

    def _key(self, cls, ident, encoded=False):
        return (cls, ident if encoded else cls.__pk__.type.to_db(ident))

    def _find(self, cls, flt, sort=None, skip=0, limit=0):
        cur = self._coll(cls).find(flt or {})
        if sort:
            cur = cur.sort(sort)
        if skip:
            cur = cur.skip(skip)
        if limit:
            cur = cur.limit(limit)
        return list(cur)

    def _count(self, cls, flt):
        return self._coll(cls).count_documents(flt or {})

    def _load(self, cls, doc, populate=False):
        key = (cls, doc["_id"])
        obj = self._identity.get(key)
        if obj is not None:
            st = _state(obj)
            if st.expired or populate:
                _apply(obj, _decode(cls, doc))
            return obj
        obj = cls.__new__(cls)
        st = _state(obj)
        _apply(obj, _decode(cls, doc))
        st.session, st.persistent = self, True
        self._identity[key] = obj
        return obj

    def _load_children(self, rel, pid):
        target = rel.target
        q = Query(self, [target]).filter(rel.remote_col == pid).execution_options(_relationship_load=True)
        q._opts["__all__"] = True
        for k in {v[1] for v in _loader_criteria.values()}:
            q._opts[k] = True  # relationship loads see archived rows too (like before)
        if rel.order_by:
            q = q.order_by(*rel.order_by)
        return q.all()

    # ---- public API
    def query(self, *entities):
        return Query(self, entities)

    def get(self, cls, ident, *, options=None, populate_existing=False, with_for_update=None, identity_token=None,
            execution_options=None, _relationship_load=False):
        if isinstance(ident, (tuple, list)):
            ident = ident[0]
        if isinstance(ident, dict):
            ident = ident.get(cls.__pk__.key)
        try:
            enc = cls.__pk__.type.to_db(ident)
        except (ValueError, TypeError, AttributeError):
            return None
        if enc is None:
            return None
        obj = self._identity.get((cls, enc))
        if obj is not None and not populate_existing:
            return None if _state(obj).deleted else obj
        doc = self._coll(cls).find_one({"_id": enc})
        if doc is None:
            return None
        if not _relationship_load:
            lc = _criteria_for(cls, execution_options or {})
            if lc is not None and not _truth(lc.eval({cls: _decode(cls, doc)})):
                return None
        return self._load(cls, doc, populate=True)

    def add(self, obj, _warn=True):
        st = _state(obj)
        if st.session is self:
            if st.persistent and st.deleted:
                return
            if st.persistent or any(o is obj for o in self._new):
                return
        st.session = self
        if st.persistent:
            self._identity[(type(obj), type(obj).__pk__.type.to_db(_pk(obj)))] = obj
        else:
            self._new.append(obj)
        self._cascade_from(obj)

    def add_all(self, objs):
        for o in objs:
            self.add(o)

    def _cascade_add(self, obj):
        st = _state(obj)
        if st.session is self and (st.persistent or any(o is obj for o in self._new)):
            return
        self.add(obj)

    def _cascade_from(self, obj):
        st = _state(obj)
        for rel in type(obj).__relationships__.values():
            val = st.rels.get(rel.key)
            if val is None or "save-update" not in rel.cascade_set:
                continue
            for child in (val if isinstance(val, list) else [val]):
                if child is not None:
                    self._cascade_add(child)

    def delete(self, obj):
        st = _state(obj)
        if not st.persistent:
            if any(o is obj for o in self._new):
                self._new = [o for o in self._new if o is not obj]
                st.session = None
                return
            raise InvalidRequestError(f"Instance {obj!r} is not persisted")
        if st.session is not self:
            self.add(obj)
        if any(o is obj for o in self._deleted):
            return
        self._deleted.append(obj)
        for rel in type(obj).__relationships__.values():
            if "delete" not in rel.cascade_set:
                continue
            val = getattr(obj, rel.key)
            for child in (list(val) if isinstance(val, list) else [val]):
                if child is not None:
                    self.delete(child)

    def expunge(self, obj):
        st = _state(obj)
        self._new = [o for o in self._new if o is not obj]
        if st.persistent:
            self._identity.pop((type(obj), type(obj).__pk__.type.to_db(_pk(obj))), None)
        st.session = None

    def expunge_all(self):
        for o in self._identity.values():
            _state(o).session = None
        for o in self._new:
            _state(o).session = None
        self._identity.clear()
        self._new = []

    def merge(self, obj, load=True):
        existing = self.get(type(obj), _pk(obj)) if _pk(obj) is not None else None
        if existing is None:
            self.add(obj)
            return obj
        for k in type(obj).__columns__:
            setattr(existing, k, obj.__dict__.get(k))
        return existing

    def refresh(self, obj, attribute_names=None, with_for_update=None):
        st = _state(obj)
        if not st.persistent:
            raise InvalidRequestError(f"Instance {obj!r} is not persistent within this Session")
        cls = type(obj)
        doc = self._coll(cls).find_one({"_id": cls.__pk__.type.to_db(_pk(obj))})
        if doc is None:
            raise InvalidRequestError(f"Could not refresh instance {obj!r}")
        st.session = self
        _apply(obj, _decode(cls, doc))

    def expire(self, obj, attribute_names=None):
        st = _state(obj)
        if st.persistent:
            st.expired = True
            st.rels.clear()
            st.rel_set.clear()

    def expire_all(self):
        for o in self._identity.values():
            self.expire(o)

    def is_modified(self, obj, include_collections=True):
        st = _state(obj)
        if not st.persistent:
            return True
        return bool(_changed_keys(obj))

    @property
    def new(self):
        return list(self._new)

    @property
    def deleted(self):
        return list(self._deleted)

    @property
    def dirty(self):
        dels = {id(o) for o in self._deleted}
        out = []
        for o in self._identity.values():
            if id(o) in dels or _state(o).expired:
                continue
            if id(o) in self._touched or _changed_keys(o):
                out.append(o)
        return out

    @property
    def identity_map(self):
        return self._identity

    def __contains__(self, obj):
        st = _state(obj)
        return st.session is self

    def __iter__(self):
        return iter(list(self._identity.values()) + list(self._new))

    @property
    def no_autoflush(self):
        return contextlib.nullcontext(self)

    def begin(self, *a, **kw):
        return contextlib.nullcontext(self)

    @contextlib.contextmanager
    def begin_nested(self):
        self.flush()
        mark = len(self._undo)
        before = {id(o) for o in self._new}
        flushed_mark = len(self._flushed_new)
        try:
            yield self
            self.flush()
        except BaseException:
            self._undo_to(mark)
            added = [o for o in self._new if id(o) not in before] + self._flushed_new[flushed_mark:]
            for o in added:
                st = _state(o)
                if st.persistent:
                    self._identity.pop((type(o), type(o).__pk__.type.to_db(_pk(o))), None)
                st.session, st.persistent = None, False
            self._new = [o for o in self._new if id(o) in before]
            del self._flushed_new[flushed_mark:]
            raise

    def in_transaction(self):
        return bool(self._undo or self._new or self._deleted)

    def close(self):
        if self._undo or self._new or self._deleted or self._flushed_new:
            self.rollback()
        for o in self._identity.values():
            _state(o).session = None
        self._identity.clear()
        self._touched.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- writes
    def _undo_to(self, mark):
        while len(self._undo) > mark:
            coll, _id, before = self._undo.pop()
            try:
                if before is None:
                    coll.delete_one({"_id": _id})
                else:
                    coll.replace_one({"_id": _id}, before, upsert=True)
            except Exception:  # noqa: BLE001
                log.exception("rollback: couldn't restore %s %s", coll.name, _id)

    def _update_doc(self, cls, _id, sets: dict):
        coll = self._coll(cls)
        before = coll.find_one_and_update({"_id": _id}, {"$set": sets},
                                          **({"return_document": ReturnDocument.BEFORE} if ReturnDocument else {}))
        if before is not None:
            self._undo.append((coll, _id, before))
        return before

    def _delete_docs(self, cls, ids):
        """Delete rows by _id, with the foreign-key rules (CASCADE, SET NULL, or refuse)."""
        self._delete_queue([(cls, i) for i in ids])

    def flush(self, objects=None):
        if self._in_flush:
            return
        self._in_flush = True
        try:
            self._flush()
        finally:
            self._in_flush = False

    def _all_objects(self):
        return list(self._identity.values()) + list(self._new)

    def _flush(self):
        # 1. things linked to session objects join the session (save-update cascade)
        for _ in range(5):
            before = len(self._new)
            for o in self._all_objects():
                if not _state(o).expired:
                    self._cascade_from(o)
            if len(self._new) == before:
                break
        # 2. children taken out of a list: deleted (delete-orphan) or unlinked
        for o in self._all_objects():
            st = _state(o)
            for rel in type(o).__relationships__.values():
                val = st.rels.get(rel.key)
                if not isinstance(val, InstrumentedList) or not val._removed:
                    continue
                for child in val._removed:
                    if any(child is x for x in val):
                        continue
                    if "delete-orphan" in rel.cascade_set:
                        if _state(child).persistent:
                            self.delete(child)
                        else:
                            self._new = [x for x in self._new if x is not child]
                            _state(child).session = None
                    elif child.__dict__.get(rel.remote_col.key) == _pk(o):
                        setattr(child, rel.remote_col.key, None)
                val._removed = []
        dels = {id(o) for o in self._deleted}
        new = [o for o in self._new if id(o) not in dels]
        if not new and not self._deleted and not self._touched and not any(
                _changed_keys(o) for o in self._identity.values() if not _state(o).expired):
            return
        # 3. defaults (ids first)
        for o in new:
            for key, col in type(o).__columns__.items():
                if o.__dict__.get(key) is None and (col.default is not None or col.server_default is not None):
                    o.__dict__[key] = col.default_value()
        # 4. foreign keys from relationships
        for o in self._all_objects():
            st = _state(o)
            if st.expired:
                continue
            for rel in type(o).__relationships__.values():
                if rel.key not in st.rels:
                    continue
                rel._setup()
                val = st.rels[rel.key]
                if rel.direction == "o2m" and isinstance(val, list):
                    pid = _pk(o)
                    for child in val:
                        if child.__dict__.get(rel.remote_col.key) != pid:
                            setattr(child, rel.remote_col.key, pid)
                elif rel.direction == "m2o" and rel.key in st.rel_set:
                    vid = _pk(val) if val is not None else None
                    if o.__dict__.get(rel.local_col.key) != vid:
                        setattr(o, rel.local_col.key, vid)
        # 5. updates (+ onupdate)
        dirty = []
        for o in self._identity.values():
            st = _state(o)
            if id(o) in dels or st.expired:
                continue
            changed = _changed_keys(o)
            if changed:
                for key, col in type(o).__columns__.items():
                    if col.onupdate is not None and key not in changed:
                        o.__dict__[key] = col.onupdate() if callable(col.onupdate) else col.onupdate
                dirty.append((o, _changed_keys(o)))
        mark = len(self._undo)
        try:
            by_coll: dict = OrderedDict()
            for o in new:
                if _pk(o) is None:
                    raise IntegrityError(f"{type(o).__name__}: primary key is empty")
                for key, col in type(o).__columns__.items():
                    if col.not_null and o.__dict__.get(key) is None:
                        raise IntegrityError(
                            f'null value in column "{key}" of relation "{type(o).__tablename__}" violates not-null constraint')
                by_coll.setdefault(type(o), []).append(_encode(o))
            for cls, docs in by_coll.items():
                coll = self._coll(cls)
                for d in docs:
                    self._undo.append((coll, d["_id"], None))
                coll.insert_many(docs, ordered=True)
            for o, keys in dirty:
                cls = type(o)
                for key in keys:
                    col = cls.__columns__[key]
                    if col.not_null and o.__dict__.get(key) is None:
                        raise IntegrityError(
                            f'null value in column "{key}" of relation "{cls.__tablename__}" violates not-null constraint')
                enc = _encode(o)
                sets = {cls.__columns__[k].field: enc[cls.__columns__[k].field] for k in keys}
                if "_id" in sets:
                    raise IntegrityError("changing a primary key is not supported")
                self._update_doc(cls, enc["_id"], sets)
            by_cls: dict = OrderedDict()
            for o in self._deleted:
                by_cls.setdefault(type(o), []).append(type(o).__pk__.type.to_db(_pk(o)))
            if by_cls:
                ids = [(c, i) for c, l in by_cls.items() for i in l]
                self._delete_many(ids)
        except DuplicateKeyError as exc:
            self._undo_to(mark)
            raise IntegrityError(f"duplicate key value violates unique constraint: {exc}", exc) from exc
        except BulkWriteError as exc:
            self._undo_to(mark)
            errs = (getattr(exc, "details", None) or {}).get("writeErrors") or []
            if errs and all(e.get("code") in (11000, 11001) for e in errs):
                raise IntegrityError(f"duplicate key value violates unique constraint: {errs[0].get('errmsg')}", exc) from exc
            raise
        except Exception:
            self._undo_to(mark)
            raise
        for o in new:  # findable by get() from the event handlers (one object per row)
            self._identity[(type(o), type(o).__pk__.type.to_db(_pk(o)))] = o
        deleted = list(self._deleted)
        for o in deleted:  # like SQLAlchemy: out of the identity map, then the event
            self._identity.pop((type(o), type(o).__pk__.type.to_db(_pk(o))), None)
        for o in deleted:
            _fire("persistent_to_deleted", self, o)
        _fire("after_flush", self, None)
        for o in new:
            st = _state(o)
            st.persistent = True
            st.session = self
            st.committed = {k: _snap(o.__dict__.get(k)) for k in type(o).__columns__}
            self._identity[(type(o), type(o).__pk__.type.to_db(_pk(o)))] = o
        for o, _ in dirty:
            _state(o).committed = {k: _snap(o.__dict__.get(k)) for k in type(o).__columns__}
        for o in deleted:
            st = _state(o)
            st.deleted, st.persistent = True, False
            self._identity.pop((type(o), type(o).__pk__.type.to_db(_pk(o))), None)
        self._flushed_new.extend(new)
        self._flushed_deleted.extend(deleted)
        self._new = []
        self._deleted = []
        self._touched = {}
        _fire("after_flush_postexec", self, None)

    def _delete_many(self, pairs):
        self._delete_queue(list(pairs))

    def _delete_queue(self, queue):
        """Delete rows (several tables at once), then check nothing still points at them."""
        removed: set = set()
        q = list(queue)
        while q:
            m, _id = q.pop(0)
            if (m.__tablename__, _id) in removed:
                continue
            coll = self._coll(m)
            before = coll.find_one_and_delete({"_id": _id})
            removed.add((m.__tablename__, _id))
            if before is None:
                continue
            self._undo.append((coll, _id, before))
            for ref, col, fk in _references(m.__tablename__):
                if fk.ondelete == "CASCADE":
                    for d in self._coll(ref).find({col.field: _id}, {"_id": 1}):
                        q.append((ref, d["_id"]))
                elif fk.ondelete == "SET NULL":
                    for d in self._coll(ref).find({col.field: _id}, {"_id": 1}):
                        self._update_doc(ref, d["_id"], {col.field: None})
                        o = self._identity.get((ref, d["_id"]))
                        if o is not None:
                            o.__dict__[col.key] = None
                            _state(o).committed[col.key] = None
        for table, _id in removed:
            for ref, col, fk in _references(table):
                if fk.ondelete in ("CASCADE", "SET NULL"):
                    continue
                hit = self._coll(ref).find_one({col.field: _id, "_id": {"$nin": [i for t, i in removed if t == ref.__tablename__]}}, {"_id": 1})
                if hit is not None:
                    raise IntegrityError(
                        f'update or delete on table "{table}" violates foreign key constraint on table '
                        f'"{ref.__tablename__}" ({col.key} is still referenced)')

    def commit(self):
        self.flush()
        self._undo.clear()
        self._flushed_new.clear()
        for o in self._flushed_deleted:
            _state(o).session = None
        self._flushed_deleted.clear()
        if self.expire_on_commit:
            self.expire_all()
        _fire("after_commit", self)

    def rollback(self):
        self._undo_to(0)
        for o in self._new + self._flushed_new:
            st = _state(o)
            if st.persistent:
                self._identity.pop((type(o), type(o).__pk__.type.to_db(_pk(o))), None)
            st.session, st.persistent = None, False
        for o in self._deleted + self._flushed_deleted:
            st = _state(o)
            st.deleted, st.persistent, st.session = False, True, self
            self._identity[(type(o), type(o).__pk__.type.to_db(_pk(o)))] = o
        self._new, self._deleted = [], []
        self._flushed_new, self._flushed_deleted = [], []
        self._touched = {}
        self.expire_all()
        _fire("after_rollback", self)

    # ---- raw writes (no events, no undo): e.g. the activity log after a commit
    def raw_insert(self, cls, rows: list[dict]) -> None:
        docs = []
        for r in rows:
            doc = {}
            for key, col in cls.__columns__.items():
                v = r.get(key)
                if v is None and col.default is not None:
                    v = col.default_value()
                doc[col.field] = col.type.to_db(v)
            docs.append(doc)
        if docs:
            self._coll(cls).insert_many(docs, ordered=False)


_references_cache: dict = {}


def _references(table: str):
    """(model, column, fk) for every foreign key pointing at `table`."""
    got = _references_cache.get(table)
    if got is None:
        got = []
        for cls in _tables.values():
            for col in cls.__columns__.values():
                for fk in col.foreign_keys:
                    if fk.table == table:
                        got.append((cls, col, fk))
        _references_cache[table] = got
    return got


class sessionmaker:  # noqa: N801 - SQLAlchemy's name
    def __init__(self, bind=None, class_=Session, autoflush=False, autocommit=False, expire_on_commit=True, **kw):
        self.bind, self.class_ = bind, class_
        self.kw = {"autoflush": autoflush, "expire_on_commit": expire_on_commit}

    def __call__(self, **kw):
        return self.class_(bind=kw.pop("bind", self.bind), **{**self.kw, **kw})

    def begin(self):
        return self()
