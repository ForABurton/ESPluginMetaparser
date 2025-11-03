import struct
from collections import defaultdict
from typing import Callable, List, Tuple, Dict, Any, Optional, Union
import importlib
import pkgutil
import sys
from types import ModuleType
import datetime, re
import xml.etree.ElementTree as ET
import time, os


import os
import time
from typing import Optional


class VerboseMode:
    """Global verbosity control."""
    enabled = False

import xml.etree.ElementTree as ET
ET2 = ET # XMLModifiedWriteElementTree

def verboseprint(
    *msg: str,
    verbose: Optional[bool] = None,
    level: str = "info",
    indent: int = 0,
    stream=sys.stdout,
    timestamp: bool = False,
):
    """
    Conditional verbose printer with optional level, indent, and timestamp.
    """
    if verbose is False or (verbose is None and not VerboseMode.enabled):
        return

    tags = {
        "info": "ℹ️ ",
        "warn": "⚠️ ",
        "error": "❌ ",
        "ok": "✅ ",
    }
    prefix = tags.get(level.lower(), "")
    ts = f"[{datetime.datetime.now():%H:%M:%S}] " if timestamp else ""
    ind = " " * indent
    print(f"{ts}{ind}{prefix}{' '.join(str(x) for x in msg)}", file=stream)


global ParserRegistryGlobal


def scanPythonRecordTypeAndDissectorExpansionPackModules(
    base_paths,
    namespace,
    game_filter,
    verbose,
    registrationObject,
) -> List[ModuleType]:
    """
    Discover and import modules that declare interoperability with the ChartDecoder ecosystem.

    Parameters
    ----------
    base_paths : list[str], optional
        Directories to search (defaults to sys.path).
    namespace : str
        Optional prefix to restrict scanning (e.g. "esp4_plugins").
    game_filter : str | list[str], optional
        Restrict loading to modules that declare support for the given game(s).
        Each module may declare SUPPORTED_GAMES = ["Skyrim", "Fallout4", "Starfield"].
    verbose : bool
        Whether to print status messages.

    Returns
    -------
    list[ModuleType]
        Successfully imported and registered modules.
    """
    loaded_modules: List[ModuleType] = []
    search_paths = base_paths or sys.path

    # Normalize game_filter to a list
    if isinstance(game_filter, str):
        game_filter = [game_filter]
    if game_filter:
        game_filter = [g.lower() for g in game_filter]

    for finder, name, ispkg in pkgutil.iter_modules(search_paths):
        if namespace and not name.startswith(namespace):
            continue

        try:
            mod = importlib.import_module(name)
        except Exception as e:
            if verbose:
                print(f"⚠️ Failed to import {name}: {e}")
            continue

        # --- Plugin compatibility markers ---
        is_plugin = getattr(mod, "ESP4_PLUGIN", False)
        has_register = hasattr(mod, "register_with_chartdecoder")

        # --- Game compatibility filtering ---
        supported_games = getattr(mod, "SUPPORTED_GAMES", None)
        if game_filter and supported_games:
            lower_supported = [g.lower() for g in supported_games]
            if not any(g in lower_supported for g in game_filter):
                if verbose:
                    print(f"⏭️  Skipping {name}: not compatible with requested game(s) {game_filter}")
                continue

        if is_plugin or has_register:
            if verbose:
                verboseprint(f"✅ Loading expansion module: {name}")
            try:
                if has_register:
                    mod.register_with_chartdecoder(core_self=None, parser_registry_function=registrationObject['register'])
                    verboseprint(f"✅ Reloaded expansion module: {name}")
            except Exception as e:
                print(f"⚠️ Error during {name}.register_with_chartdecoder(): {e}")
            loaded_modules.append(mod)

    if verbose:
        verboseprint(f"📦 {len(loaded_modules)} expansion module(s) loaded.")

    return loaded_modules



# ────────────────────────────────
# Primitive field decoders
# ────────────────────────────────

def read_zstring(b: bytes) -> str:
    return b.split(b"\x00", 1)[0].decode("utf-8", errors="replace")

def read_ubyte(b: bytes) -> int:
    return b[0]

def read_short(b: bytes) -> int:
    return struct.unpack("<h", b[:2])[0]

def read_int(b: bytes) -> int:
    return struct.unpack("<I", b[:4])[0]

def read_float(b: bytes) -> float:
    return struct.unpack("<f", b[:4])[0]

TYPE_DECODERS = {
    "zstring": read_zstring,
    "ubyte": read_ubyte,
    "short": read_short,
    "int": read_int,
    "float": read_float,
    "formid": read_int,
}

import io
from typing import Any

# ──────────────────────────────────────────────
# Adapter / Fabricant layer
# ──────────────────────────────────────────────

_adapter_fabricant_cache = {}


def adapter_fabricate(factory: callable):
    if factory in _adapter_fabricant_cache:
        return _adapter_fabricant_cache[factory]

    def _fabricant(data: bytes):
        return factory(data)

    _fabricant.__name__ = f"fabricant_{getattr(factory, '__name__', 'anon')}"
    _fabricant.__factory__ = factory
    _adapter_fabricant_cache[factory] = _fabricant
    return _fabricant
fabricate = adapter_fabricate


def list_fabricants():
    """Return a summary of all cached fabricants."""
    return {fn: f.__name__ for fn, f in _adapter_fabricant_cache.items()}
    
@classmethod
def describe_fabricants(cls):
    for f, fab in _adapter_fabricant_cache.items():
        print(f"{f.__name__:<30} → {fab.__name__}")



# ──────────────────────────────────────────────
# Reification layer (dataclass + SQL reflection)
# ──────────────────────────────────────────────
from dataclasses import make_dataclass, field
from sqlalchemy import Column, Integer, Float, String
from sqlalchemy.orm import declarative_base

Base = declarative_base()

SQL_TYPE_MAP = {
    "int": Integer,
    "float": Float,
    "zstring": String,
    "ubyte": Integer,
    "short": Integer,
    "formid": Integer,
}

PY_TYPE_MAP = {
    "int": int,
    "float": float,
    "zstring": str,
    "ubyte": int,
    "short": int,
    "formid": int,
}

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Dict, Any

def load_schema_module(path: str) -> Dict[str, Any]:
    """
    Dynamically import a .py file that defines one or more schema dicts.
    Returns a dict of {name: schema_dict}.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"No such schema file: {path}")

    module_name = p.stem
    spec = importlib.util.spec_from_file_location(module_name, p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)  # type: ignore

    # Collect schema-like objects (dicts with a 'record' key)
    schemas = {}
    for name, value in vars(mod).items():
        if isinstance(value, dict) and "record" in value:
            schemas[name] = value
    return schemas

def load_and_register(path: str):
    schemas = load_schema_module(path)
    for name, schema in schemas.items():
        SchemaRegistry.register(name, schema)
    return schemas


from textwrap import indent

def emit_dataclass_code(schema: Dict[str, Any]) -> str:
    name = schema["record"]
    lines = [f"@dataclass", f"class {name}:"]
    for fname, spec in schema["fields"].items():
        typ = PY_TYPE_MAP.get(spec["type"], "Any")
        lines.append(f"    {fname}: Optional[{typ}] = None")
    return "\n".join(lines)

def emit_sqlalchemy_code(schema: Dict[str, Any]) -> str:
    name = schema["record"]
    lines = [f"class {name}(Base):",
             f"    __tablename__ = '{name.lower()}'",
             f"    id = Column(Integer, primary_key=True)"]
    for fname, spec in schema["fields"].items():
        sqlt = SQL_TYPE_MAP.get(spec["type"], "String")
        lines.append(f"    {fname.lower()} = Column({sqlt})")
    return "\n".join(lines)


def emit_struct_unpacker(schema, fieldname):
    f = schema["fields"][fieldname]
    if f["type"] != "struct":
        return None
    fmt = "<" + "".join({
        "ubyte": "B", "short": "h", "int": "I", "float": "f"
    }[t] for _, t in f["layout"])
    names = [n for n, _ in f["layout"]]
    args = ", ".join(names)
    body = f"def unpack_{fieldname}(data):\n"
    body += f"    {args} = struct.unpack('{fmt}', data[:struct.calcsize('{fmt}')])\n"
    body += f"    return dict(zip({names}, ({args})))"
    return body

def reifyParserPy(schema: Dict[str, Any]):
    """Create a Python dataclass type from a schema definition."""
    fieldspecs = []
    for fname, spec in schema["fields"].items():
        typ = PY_TYPE_MAP.get(spec["type"], Any)
        fieldspecs.append((fname, Optional[typ], field(default=None)))
    cls = make_dataclass(schema["record"], fieldspecs)
    cls.__schema__ = schema
    return cls


def reifyParserSQL(schema: Dict[str, Any]):
    """Create a SQLAlchemy ORM model from a schema definition."""
    name = schema["record"]
    attrs = {"__tablename__": name.lower(), "id": Column(Integer, primary_key=True)}
    for fname, spec in schema["fields"].items():
        sqlt = SQL_TYPE_MAP.get(spec["type"], String)
        attrs[fname.lower()] = Column(sqlt)
    model = type(name, (Base,), attrs)
    model.__schema__ = schema
    return model
    
# ──────────────────────────────────────────────
# Schema registry (optional)
# ──────────────────────────────────────────────
class SchemaRegistry:
    _schemas: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def register(cls, name: str, schema: Dict[str, Any]):
        cls._schemas[name] = schema

    @classmethod
    def get(cls, name: str) -> Dict[str, Any]:
        # Use .get() to safely return None if the key is not found
        return cls._schemas.get(name, None)


    @classmethod
    def reify_py(cls, name: str):
        return reifyParserPy(cls._schemas[name])

    @classmethod
    def reify_sql(cls, name: str):
        return reifyParserSQL(cls._schemas[name])
        
    @staticmethod
    def genericadapter_field(factory: callable):
        """
        Wrap a user-supplied parser factory into a schema field spec.
        Each factory produces (or reuses) a 'fabricant' callable.
        """
        return {"type": "fabricant", "construct": adapter_fabricate(factory)}

    @classmethod
    def available_fabricants(cls):
        return list_fabricants()

    @staticmethod
    def construct_field(construct_obj: Any, card: str = "*") -> Dict[str, Any]:
        return {"type": "construct", "construct": construct_obj, "cardinality": card}
        
    @staticmethod
    def generic_record_parser(factory: callable):
        """Register a record-level fabricant for schema definitions."""
        return adapter_fabricate(factory)


DEMO_SCHEMA_TESVBOOK = {
    "record": "BOOK",
    "fields": {
        # ────────────── Core identity ──────────────
        "EDID": {"type": "zstring", "desc": "Editor ID", "cardinality": "+"},

        # ────────────── Script / Bound data ──────────────
        "VMAD": {"type": "construct", "desc": "Script data (VMAD)", "cardinality": "-"},
        "OBND": {"type": "struct", "desc": "Object bounds (12 bytes, usually zeroed)",
                 "layout": [("min_x", "short"), ("min_y", "short"), ("min_z", "short"),
                            ("max_x", "short"), ("max_y", "short"), ("max_z", "short")],
                 "cardinality": "+"},

        # ────────────── Display ──────────────
        "FULL": {"type": "zstring", "desc": "In-game name (Full name)", "cardinality": "-"},
        "MODL": {"type": "construct", "desc": "Model data (includes MODB, MODT, MODS, MODD)", "cardinality": "+"},
        "ICON": {"type": "zstring", "desc": "Inventory image filename", "cardinality": "-"},
        "MICO": {"type": "zstring", "desc": "Message icon filename", "cardinality": "-"},
        "DESC": {"type": "zstring", "desc": "Book text / content (localized string)", "cardinality": "+"},

        # ────────────── Destruction ──────────────
        "DEST": {"type": "construct", "desc": "Destruction data (includes DSTD, DMDL, DMDT, DMDS)", "cardinality": "-"},

        # ────────────── Sounds ──────────────
        "YNAM": {"type": "formid", "desc": "Pickup sound (SNDR FormID)", "cardinality": "-"},
        "ZNAM": {"type": "formid", "desc": "Drop sound (SNDR FormID)", "cardinality": "-"},

        # ────────────── Keywords ──────────────
        "KSIZ": {"type": "int", "desc": "Keyword count (uint32)", "cardinality": "+"},
        "KWDA": {"type": "formid", "desc": "Array of KYWD formIDs", "cardinality": "+"},

        # ────────────── Book data ──────────────
        "DATA": {
            "type": "struct",
            "desc": "Book data (16 bytes)",
            "layout": [
                ("flags", "ubyte"),      # bitmask for teachability etc.
                ("book_type", "ubyte"),  # 0 = book, 255 = note/scroll
                ("pad0", "ubyte"),       # usually 0
                ("pad1", "ubyte"),       # usually 0
                ("teaches", "int"),      # Actor Value (if 0x01) or FormID (if 0x04)
                ("value", "int"),        # Value in septims
                ("weight", "float")      # Book weight
            ],
            "cardinality": "+"
        },

        # ────────────── Visuals / UI ──────────────
        "INAM": {"type": "formid", "desc": "Inventory Art (STAT FormID)", "cardinality": "-"},
        "CNAM": {"type": "zstring", "desc": "Description (shown in inventory UI footer)", "cardinality": "+"},
    }
}

DEMO_SCHEMA_GENERICBOOK = {
    "record": "BOOK",
    "desc": "Adaptive schema for TESV/FO4/SF BOOK or NOTE records.",
    "fields": {
        # ────────────── Core identifiers ──────────────
        "EDID": {"type": "zstring", "desc": "Editor ID", "cardinality": "+"},
        "FULL": {"type": "zstring", "desc": "Full name / display name", "cardinality": "-"},
        "DESC": {"type": "zstring", "desc": "Book content text or localized description", "cardinality": "-"},

        # ────────────── Script / Bound data ──────────────
        "VMAD": {"type": "construct", "desc": "Papyrus script data block (optional)", "cardinality": "-"},
        "OBND": {"type": "struct", "desc": "Object bounds (6x int16, common to all CE titles)",
                 "layout": [("min_x","short"),("min_y","short"),("min_z","short"),
                            ("max_x","short"),("max_y","short"),("max_z","short")],
                 "cardinality": "-"},

        # ────────────── Keywords / Metadata ──────────────
        "KSIZ": {"type": "int", "desc": "Keyword count", "cardinality": "-"},
        "KWDA": {"type": "formid", "desc": "Array of KYWD FormIDs", "cardinality": "*"},

        # ────────────── Inventory Art / Models ──────────────
        "INAM": {"type": "formid", "desc": "Inventory Art (STAT / ARMA)", "cardinality": "-"},
        "MODL": {"type": "zstring", "desc": "Model filename or path (legacy TESV)", "cardinality": "-"},
        "MODT": {"type": "blob", "desc": "Texture hashes (optional in FO4+)", "cardinality": "-"},
        "ICON": {"type": "zstring", "desc": "Inventory icon path", "cardinality": "-"},
        "MICO": {"type": "zstring", "desc": "Message icon (Skyrim UI)", "cardinality": "-"},
        "CNAM": {"type": "zstring", "desc": "Inventory footer description (FO4/SF)", "cardinality": "-"},

        # ────────────── Sound cues ──────────────
        "YNAM": {"type": "formid", "desc": "Pickup sound (SNDR FormID)", "cardinality": "-"},
        "ZNAM": {"type": "formid", "desc": "Drop sound (SNDR FormID)", "cardinality": "-"},

        # ────────────── Book data (adaptive struct) ──────────────
        "DATA": {
            "type": "fabricant",
            "desc": "Game-adaptive BOOK.DATA block (TESV/FO4/SF variants)",
            "construct": adapter_fabricate(
                lambda blob: _decode_book_data_dynamic(blob)
            ),
            "cardinality": "+"
        },
    }
}

def _decode_book_data_dynamic(blob: bytes) -> Dict[str, Any]:
    """
    Heuristic decoder for BOOK.DATA across TESV, FO4, and SF.
    Automatically adapts based on blob length and pattern.
    """
    result = {"_len": len(blob), "_raw": blob.hex()}

    try:
        if len(blob) == 12:  # Skyrim-like (flags+value+weight)
            flags, value, weight = struct.unpack("<IIf", blob)
            result.update({"flags": flags, "value": value, "weight": weight})
        elif len(blob) == 16:  # FO4/Starfield (extended type field)
            # 4b flags, 4b teaches, 4b value, 4b weight
            flags, teaches, value, weight = struct.unpack("<IIII", blob)
            result.update({
                "flags": flags,
                "teaches": teaches,
                "value": value,
                "weight": weight,
            })
        elif len(blob) == 20:
            # Seen in Starfield, with extra book type / unknown float
            flags, teaches, value, weight, unk = struct.unpack("<IIIff", blob)
            result.update({
                "flags": flags, "teaches": teaches,
                "value": value, "weight": weight, "unk": unk
            })
        elif len(blob) == 8:
            # Some FO4 "note" entries: just value + weight
            value, weight = struct.unpack("<If", blob)
            result.update({"value": value, "weight": weight})
        else:
            # fallback
            result["note"] = "Unknown BOOK.DATA layout"
    except Exception as e:
        result["error"] = f"decode failed: {e}"

    return result



# ──────────────────────────────────────────────
# Dissectors registry
# ──────────────────────────────────────────────
class ChartDecoderDissector:
    """Registry and base class for specialized subrecord dissectors."""
    _registry: Dict[str, Callable[[bytes], Any]] = {}

    @classmethod
    def register(cls, name: str):
        """Decorator: register a dissector for a given subrecord name."""
        def wrapper(func):
            cls._registry[name.upper()] = func
            return func
        return wrapper

    @classmethod
    def get(cls, name: str) -> Optional[Callable[[bytes], Any]]:
        return cls._registry.get(name.upper())

    @classmethod
    def available(cls) -> List[str]:
        return sorted(cls._registry.keys())

# ──────────────────────────────────────────────
# ChartDecoder
# ──────────────────────────────────────────────
class ChartDecoder:
    
    _construct_cache = {}
    
    """
    Generic schema-driven record decoder and validator.
    Dissectors registered in ChartDecoderDissector are automatically applied.
    """

    def __init__(self, schema: Dict[str, Any]):
        self.schema = schema
        self.fields = schema["fields"]
        self.contexts = schema.get("contexts", {})
        self.rules = schema.get("rules", {})
        self.name = schema.get("record", "?")

    # ---------- Field decoding ----------
    def _decode_field_strict(self, name: str, data: bytes):
        dissector = ChartDecoderDissector.get(name)
        if dissector:
            try:
                return dissector(data)
            except Exception as e:
                return {"error": str(e), "raw": data.hex()}

        spec = self.fields.get(name)
        if not spec:
            return data.hex()
            
        # ----- Custom Construct-based decoding -----
        construct_spec = spec.get("construct")
        if construct_spec:
            try:
                # Case 1: construct is a callable parser (lambda or function)
                if callable(construct_spec):
                    return construct_spec(data)

                # Case 2: construct is an actual Construct object with .parse()
                if hasattr(construct_spec, "parse"):
                    return construct_spec.parse(data)

 
                if isinstance(construct_spec, str):
                    import importlib
                    if construct_spec in ChartDecoder._construct_cache:
                        construct_obj = ChartDecoder._construct_cache[construct_spec]
                    else:
                        if ":" in construct_spec:
                            mod_name, obj_name = construct_spec.split(":", 1)
                        else:
                            mod_name, obj_name = construct_spec.rsplit(".", 1)
                        mod = importlib.import_module(mod_name)
                        construct_obj = getattr(mod, obj_name)
                        ChartDecoder._construct_cache[construct_spec] = construct_obj
                    return construct_obj.parse(data)

            except Exception as e:
                return {"error": f"construct parse failed: {e}", "raw": data.hex()}
        # --------------------------------------------


        # ----- NEW: allow Construct or callable types -----
        if callable(spec.get("construct")):
            return spec["construct"](data)
        if hasattr(spec.get("construct"), "parse"):
            try:
                return spec["construct"].parse(data)
            except Exception as e:
                return {"error": str(e), "raw": data.hex()}
        # --------------------------------------------------

        t = spec.get("type")
        if t == "struct":
            layout = spec.get("layout", [])
            result = {}
            off = 0
            for fname, ftype in layout:
                func = TYPE_DECODERS.get(ftype)
                if not func:
                    raise ValueError(f"Unknown base type {ftype}")
                size = {"ubyte": 1, "short": 2, "int": 4, "float": 4}.get(ftype, 4)
                result[fname] = func(data[off:off + size])
                off += size
                
        elif t in ("construct", "fabricant") and "construct" in spec:
            construct = spec["construct"]
            try:
                if hasattr(construct, "parse"):
                    return construct.parse(data)
                elif callable(construct):
                    return construct(data)
            except Exception as e:
                return {"error": f"{t} parse failed: {e}", "raw": data.hex()}
        elif t in TYPE_DECODERS:
            return TYPE_DECODERS[t](data)
        else:
            return data.hex()
            
    # ---------- Field decoding ----------
    def _decode_field(self, name: str, data: bytes):
        """
        Decode one subrecord safely.  Never raises; always returns a usable object.
        Unknown or failed decodes yield a dict with raw bytes and diagnostic info.
        """
        dissector = ChartDecoderDissector.get(name)
        if dissector:
            try:
                return dissector(data)
            except Exception as e:
                return {"_error": f"dissector failed: {e}", "_raw": data.hex()}

        spec = self.fields.get(name)
        if not spec:
            # unknown field → preserve raw bytes
            return {"_raw": data.hex(), "_note": "unknown subrecord"}

        try:
            # ----- construct-based decoding -----
            construct_spec = spec.get("construct")
            if construct_spec:
                try:
                    if callable(construct_spec):
                        return construct_spec(data)
                    if hasattr(construct_spec, "parse"):
                        return construct_spec.parse(data)
                    if isinstance(construct_spec, str):
                        import importlib
                        if construct_spec in ChartDecoder._construct_cache:
                            construct_obj = ChartDecoder._construct_cache[construct_spec]
                        else:
                            mod_name, obj_name = (
                                construct_spec.split(":", 1)
                                if ":" in construct_spec
                                else construct_spec.rsplit(".", 1)
                            )
                            mod = importlib.import_module(mod_name)
                            construct_obj = getattr(mod, obj_name)
                            ChartDecoder._construct_cache[construct_spec] = construct_obj
                        return construct_obj.parse(data)
                except Exception as e:
                    return {"_error": f"construct parse failed: {e}", "_raw": data.hex()}

            # ----- primitive or struct decoding -----
            t = spec.get("type")
            if t == "struct":
                layout = spec.get("layout", [])
                result = {}
                off = 0
                for fname, ftype in layout:
                    func = TYPE_DECODERS.get(ftype)
                    if not func:
                        raise ValueError(f"Unknown base type {ftype}")
                    size = {"ubyte": 1, "short": 2, "int": 4, "float": 4}.get(ftype, 4)
                    # safe slice: if truncated, fill remainder with zeros
                    slice_ = data[off:off + size]
                    if len(slice_) < size:
                        slice_ = slice_ + b"\x00" * (size - len(slice_))
                    try:
                        result[fname] = func(slice_)
                    except Exception as e:
                        result[fname] = {"_error": str(e), "_raw": slice_.hex()}
                    off += size
                # append leftover bytes if variant struct grew in later engine
                if off < len(data):
                    result["_extra"] = data[off:].hex()
                return result

            if t in TYPE_DECODERS:
                try:
                    return TYPE_DECODERS[t](data)
                except Exception as e:
                    return {"_error": f"{t} decode failed: {e}", "_raw": data.hex()}

            # fabricant / construct shorthand
            if t in ("construct", "fabricant") and "construct" in spec:
                c = spec["construct"]
                try:
                    return c.parse(data) if hasattr(c, "parse") else c(data)
                except Exception as e:
                    return {"_error": f"{t} parse failed: {e}", "_raw": data.hex()}

            # fallback for everything else
            return {"_raw": data.hex(), "_note": f"unhandled type {t}"}

        except Exception as e:
            # Any outer failure → safe diagnostic object
            return {"_error": f"field decode failed: {e}", "_raw": data.hex()}


    # ---------- Record parsing ----------
    def parse(self, subrecords: List[Tuple[str, bytes]]) -> Dict[str, Any]:
        """Generic schema-driven record parser with optional contextual logic."""
        record = {
            "record_type": self.name,
            #"payload": "PAYLOAD",
            "_validation": {}
        }

        counts = defaultdict(int)
        contexts = self.contexts or {}
        rules = self.rules or {}

        # Set up dynamic context containers from schema
        for ctx_name in contexts.keys():
            record[ctx_name] = [] if ctx_name.endswith("s") else {}

        cur_contexts = {name: None for name in contexts}

        import base64

        for name, blob in subrecords:
            counts[name] += 1
            try:
                val = self._decode_field(name, blob)
            except Exception as e:
                # Failed to decode the field — fall back to base64 payload
                val = {
                    "_decode_error": f"{type(e).__name__}: {e}",
                    "_raw_base64": "=="+base64.b64encode(blob).decode("ascii"),
                }

            # ──────────────────────────────
            # Context logic remains unchanged
            # ──────────────────────────────
            started_context = None
            for rule_name, trigger in rules.items():
                if name == trigger:
                    started_context = rule_name
                    cur_contexts[rule_name] = {"trigger": name, "fields": {}}
                    record.setdefault(rule_name + "s", []).append(cur_contexts[rule_name])
                    break
            if started_context:
                continue

            assigned = False
            for ctx_name, ctx_fields in contexts.items():
                if name in ctx_fields:
                    if isinstance(record.get(ctx_name), list):
                        if not record[ctx_name]:
                            record[ctx_name].append({"fields": {}})
                        record[ctx_name][-1]["fields"][name] = val
                    else:
                        record[ctx_name][name] = val
                    assigned = True
                    break

            if not assigned:
                record.setdefault("payload", {})[name] = val

        # ─────────────────────────────
        # Record-level fabricant hook (universal)
        # ─────────────────────────────
        import inspect
        parser = self.schema.get("record_parser")
        if parser:
            try:
                if callable(parser):
                    sig = inspect.signature(parser)
                    if len(sig.parameters) == 2:
                        record = parser(record, self._decode_field)
                    else:
                        record = parser(record)
                elif hasattr(parser, "parse"):
                    record = parser.parse(record)
            except Exception as e:
                record["_record_parser_error"] = f"{type(e).__name__}: {e}"

        record["_validation"] = self.validate(counts)
        return record

        
    # ---------- Reification helpers ----------
    def parse_to_obj(self, subrecords: List[Tuple[str, bytes]]):
        """Parse subrecords and return a Python dataclass instance."""
        parsed = self.parse(subrecords)
        PyClass = reifyParserPy(self.schema)
        return PyClass(**parsed.get("payload", {}))

    def as_sql_model(self):
        """Return a SQLAlchemy ORM model class for this schema."""
        return reifyParserSQL(self.schema)


    # ---------- Validation ----------
    def validate(self, counts: Dict[str, int]) -> Dict[str, Any]:
        results = {}
        for field, spec in self.fields.items():
            card = spec.get("cardinality")
            actual = counts.get(field, 0)

            if card == "+" and actual != 1:
                results[field] = f"❌ Expected exactly one, got {actual}"
            elif card == "-" and actual > 1:
                results[field] = f"❌ Expected at most one, got {actual}"
            elif card == "+*" and actual < 1:
                results[field] = f"❌ Expected at least one, got {actual}"
            else:
                results[field] = f"✅ {actual} occurrence(s)"
        # unknowns
        for field in counts:
            if field not in self.fields:
                results[field] = f"⚠️ Unknown subrecord ({counts[field]} occurrence(s))"
        return results
        
        
import struct
from collections import defaultdict
from typing import Any, Dict, List, Tuple, Union

# ──────────────────────────────────────────────
# Basic type encoders — inverse of TYPE_DECODERS
# ──────────────────────────────────────────────

def write_zstring(s: str) -> bytes:
    if s is None:
        s = ""
    return s.encode("utf-8") + b"\x00"

def write_ubyte(i: int) -> bytes:
    return struct.pack("<B", i)

def write_short(i: int) -> bytes:
    return struct.pack("<h", i)

def write_int(i: int) -> bytes:
    return struct.pack("<I", i)

def write_float(f: float) -> bytes:
    return struct.pack("<f", f)

TYPE_ENCODERS = {
    "zstring": write_zstring,
    "ubyte": write_ubyte,
    "short": write_short,
    "int": write_int,
    "float": write_float,
    "formid": write_int,
}

# ──────────────────────────────────────────────
# ChartEncoder
# ──────────────────────────────────────────────

class ChartEncoder:
    """
    Schema-driven record encoder.
    Converts structured dicts (like from ChartDecoder) back to ESP/ESM binary subrecords.
    """

    def __init__(self, schema: Dict[str, Any]):
        self.schema = schema
        self.fields = schema["fields"]
        self.contexts = schema.get("contexts", {})
        self.rules = schema.get("rules", {})
        self.name = schema.get("record", "?")

    # ---------- Field encoding ----------
    def _encode_field(self, name: str, value: Any) -> bytes:
        """
        Encode one field based on its schema spec.
        """
        spec = self.fields.get(name)
        if not spec:
            raise ValueError(f"Unknown field {name}")

        t = spec.get("type")

        # ----- Construct/Fabricant support -----
        construct_spec = spec.get("construct")
        if construct_spec:
            # Callable fabricant with encoder behavior
            if callable(construct_spec):
                return construct_spec(value)
            # Construct object with build()
            if hasattr(construct_spec, "build"):
                return construct_spec.build(value)
            # Construct module import string
            if isinstance(construct_spec, str):
                import importlib
                if ":" in construct_spec:
                    mod_name, obj_name = construct_spec.split(":", 1)
                else:
                    mod_name, obj_name = construct_spec.rsplit(".", 1)
                mod = importlib.import_module(mod_name)
                construct_obj = getattr(mod, obj_name)
                if hasattr(construct_obj, "build"):
                    return construct_obj.build(value)
            raise TypeError(f"Cannot encode field {name}: invalid construct/fabricant")

        # ----- Struct layout -----
        if t == "struct":
            blob = b""
            for fname, ftype in spec.get("layout", []):
                subval = value.get(fname)
                enc = TYPE_ENCODERS.get(ftype)
                if not enc:
                    raise ValueError(f"Unknown base type {ftype} in struct {name}")
                blob += enc(subval)
            return blob

        # ----- Primitive encoders -----
        if t in TYPE_ENCODERS:
            return TYPE_ENCODERS[t](value)

        raise ValueError(f"Cannot encode field {name}: unsupported type {t}")

    # ---------- Record encoding ----------
    def encode(self, record: Dict[str, Any]) -> List[Tuple[str, bytes]]:
        """
        Encode a record dict into a list of (field_name, bytes) pairs.
        Mirrors ChartDecoder.parse() logic.
        """
        encoded_subrecords: List[Tuple[str, bytes]] = []

        # Header, stage, target, misc sections are flattened into a single stream
        for context_name in ("payload", "stages", "targets", "conditions", "misc"):
            ctx_val = record.get(context_name)
            if ctx_val is None:
                continue

            # header: dict of {field: value}
            if isinstance(ctx_val, dict):
                for field, val in ctx_val.items():
                    blob = self._encode_field(field, val)
                    encoded_subrecords.append((field, blob))

            # stages or targets: lists of grouped dicts
            elif isinstance(ctx_val, list):
                for item in ctx_val:
                    if isinstance(item, dict):
                        # handle stage or target structure (index/target → subfields)
                        for field, val in item.items():
                            if field in ("fields", "conditions"):
                                if isinstance(val, dict):
                                    for f2, v2 in val.items():
                                        blob = self._encode_field(f2, v2)
                                        encoded_subrecords.append((f2, blob))
                                elif isinstance(val, list):
                                    for v2 in val:
                                        if isinstance(v2, dict):
                                            for f2, vv2 in v2.items():
                                                blob = self._encode_field(f2, vv2)
                                                encoded_subrecords.append((f2, blob))
                            else:
                                # normal scalar field
                                if field in self.fields:
                                    blob = self._encode_field(field, val)
                                    encoded_subrecords.append((field, blob))
            else:
                # e.g. misc list of dicts
                if isinstance(ctx_val, list):
                    for m in ctx_val:
                        for field, val in m.items():
                            blob = self._encode_field(field, val)
                            encoded_subrecords.append((field, blob))

        return encoded_subrecords

    # ---------- Binary assembly ----------
    def assemble(self, subrecords: List[Tuple[str, bytes]]) -> bytes:
        """
        Assemble subrecords into ESP-style binary layout:
        [NAME:4][SIZE:2][DATA...]
        """
        out = b""
        for name, data in subrecords:
            out += name.encode("ascii")[:4].ljust(4, b" ")
            out += struct.pack("<H", len(data))
            out += data
        return out

    # ---------- Full encode path ----------
    def encode_record(self, record: Dict[str, Any]) -> bytes:
        """
        Convenience method: encode a structured record into full binary blob.
        """
        subrecords = self.encode(record)
        return self.assemble(subrecords)
        
    @staticmethod
    def genericencoder_field(factory: callable):
        """Attach a fabricant encoder factory."""
        return {"type": "fabricant", "construct": adapter_fabricate(factory)}


import io
import struct
import zlib
from typing import List, Dict, Union


class RecordWriter:
    """
    Serializes Record and Group objects (or equivalent dicts)
    back into ESP/ESM binary representation.
    """

    def __init__(self, stream: io.BytesIO):
        self._stream = stream

    # ---------------------------------------
    # --- Core writing helpers -------------
    # ---------------------------------------

    def write(self, data: bytes):
        self._stream.write(data)

    def u8(self, val: int):
        self.write(struct.pack("<B", val))

    def u16(self, val: int):
        self.write(struct.pack("<H", val))

    def u32(self, val: int):
        self.write(struct.pack("<I", val))

    def i32(self, val: int):
        self.write(struct.pack("<i", val))

    def f32(self, val: float):
        self.write(struct.pack("<f", val))

    def tell(self) -> int:
        return self._stream.tell()

    # ---------------------------------------
    # --- Field encoding --------------------
    # ---------------------------------------

    def _write_field(self, field_type: str, data: bytes):
        """
        Write one subrecord field:
        [TYPE:4][SIZE:2][DATA...]
        """
        if len(field_type) != 4:
            raise ValueError(f"Field type '{field_type}' must be 4 chars")
        self.write(field_type.encode("ascii"))
        self.u16(len(data))
        self.write(data)

    # ---------------------------------------
    # --- Record encoding -------------------
    # ---------------------------------------

    def _encode_field_block(self, fields: List[Dict[str, Union[str, bytes]]], compress=False) -> bytes:
        """
        Combine subrecord fields into a record data blob.
        If compress=True, returns zlib-compressed version with a leading u32 length.
        """
        buf = io.BytesIO()
        for f in fields:
            self._write_field_to_buffer(buf, f)
        raw_data = buf.getvalue()

        if compress:
            comp = zlib.compress(raw_data)
            return struct.pack("<I", len(raw_data)) + comp
        else:
            return raw_data

    def _write_field_to_buffer(self, buf: io.BytesIO, f: Dict[str, bytes]):
        """Helper for writing into temporary buffer."""
        field_type = f["field_type"]
        field_data = f["field_data"]
        if len(field_type) != 4:
            raise ValueError(f"Bad field type '{field_type}'")
        buf.write(field_type.encode("ascii"))
        buf.write(struct.pack("<H", len(field_data)))
        buf.write(field_data)

    def write_record(self, rec: "Record"):
        """
        Write one record to stream.
        Handles compressed/uncompressed payloads and full 24-byte header.
        """
        start = self.tell()

        # 1. Write record type
        self.write(rec.type.encode("ascii")[:4].ljust(4, b" "))

        # 2. Reserve 4 bytes for size
        size_pos = self.tell()
        self.u32(0)  # placeholder

        # 3. Header
        self.u32(rec.flags)
        self.u32(rec.record_id)
        self.u16(rec.timestamp)
        self.u16(rec.version_control_info)
        self.u16(rec.internal_version)
        self.u16(getattr(rec, "unknown", 0))

        # 4. Data: assembled fields, maybe compressed
        compressed = bool(rec.flags & 0x00040000)
        data_blob = self._encode_field_block(rec.fields, compress=compressed)
        self.write(data_blob)

        # 5. Patch in size (everything after size field)
        end = self.tell()
        size = end - (size_pos + 4)
        here = self.tell()
        self._stream.seek(size_pos)
        self.u32(size)
        self._stream.seek(here)

    # ---------------------------------------
    # --- Group encoding --------------------
    # ---------------------------------------

    def write_group(self, group: "Group"):
        """
        Write a GRUP and its nested records/subgroups.
        Mirrors the structure consumed by Group.consume().
        """
        start = self.tell()

        # 1. GRUP tag
        self.write(b"GRUP")

        # 2. Reserve size
        size_pos = self.tell()
        self.u32(0)  # placeholder

        # 3. Label (4s)
        self.write(group.label.encode("ascii")[:4].ljust(4, b" "))

        # 4. Group type, timestamp, version info, unknown
        self.i32(group.group_type)
        self.u16(group.timestamp)
        self.u16(group.version_control_info)
        self.u32(group.unknown)

        # 5. Write contained records/subgroups
        for rec in group.records:
            if getattr(rec, "type", None) == "GRUP":
                self.write_group(rec)
            else:
                self.write_record(rec)

        # 6. Compute and patch size
        end = self.tell()
        total_size = end - (size_pos + 4)
        here = self.tell()
        self._stream.seek(size_pos)
        self.u32(total_size)
        self._stream.seek(here)

import struct
import io
import zlib
from typing import List, Dict


class TES4Writer:
    """
    Builds and emits a TES4 header record suitable for Skyrim/Creation Engine plugins.
    """

    DEFAULT_VERSION = 1.7
    DEFAULT_FLAGS = 0x00000000  # you can OR in 0x1, 0x80, 0x200 as needed

    def __init__(
        self,
        author: str = "Anonymous",
        description: str = "Generated plugin",
        version: float = DEFAULT_VERSION,
        next_formid: int = 0x00000800,
        masters: List[str] = None,
        localized: bool = False,
        light_master: bool = False,
        as_master: bool = False,
    ):
        self.author = author
        self.description = description
        self.version = version
        self.next_formid = next_formid
        self.masters = masters or []
        self.localized = localized
        self.light_master = light_master
        self.as_master = as_master
        self.record_count = 0  # to be patched in later if desired

    # ----------------------------------------------------------
    # Low-level helpers
    # ----------------------------------------------------------

    @staticmethod
    def zstring(s: str) -> bytes:
        return s.encode("utf-8") + b"\x00"

    @staticmethod
    def u32(i: int) -> bytes:
        return struct.pack("<I", i)

    @staticmethod
    def f32(f: float) -> bytes:
        return struct.pack("<f", f)

    # ----------------------------------------------------------
    # TES4 record builder
    # ----------------------------------------------------------

    def build_fields(self) -> List[Dict[str, bytes]]:
        fields: List[Dict[str, bytes]] = []

        # --- HEDR ---
        # 12 bytes: version (float32), num_records (uint32), next_formid (uint32)
        hedr_data = self.f32(self.version) + self.u32(self.record_count) + self.u32(self.next_formid)
        fields.append({"field_type": "HEDR", "field_data": hedr_data})

        # --- CNAM (Author) ---
        if self.author:
            fields.append({"field_type": "CNAM", "field_data": self.zstring(self.author)})

        # --- SNAM (Description) ---
        if self.description:
            fields.append({"field_type": "SNAM", "field_data": self.zstring(self.description)})

        # --- MAST/DATA pairs ---
        for m in self.masters:
            fields.append({"field_type": "MAST", "field_data": self.zstring(m)})
            fields.append({"field_type": "DATA", "field_data": struct.pack("<Q", 0)})

        # --- INTV ---
        fields.append({"field_type": "INTV", "field_data": self.u32(len(self.masters))})

        # (Optional: add INCC or ONAM if desired)
        return fields

    def build_record(self) -> "Record":
        """
        Creates a Record object populated with TES4 header fields.
        """
        from copy import deepcopy
        from collections import namedtuple

        # dummy Record-like struct if not using your Record class directly
        RecordStub = namedtuple("RecordStub", "type flags record_id timestamp version_control_info internal_version unknown fields")

        flags = 0
        if self.as_master:
            flags |= 0x1
        if self.localized:
            flags |= 0x80
        if self.light_master:
            flags |= 0x200

        rec = RecordStub(
            type="TES4",
            flags=flags,
            record_id=0,
            timestamp=0,
            version_control_info=0,
            internal_version=0,
            unknown=0,
            fields=self.build_fields(),
        )

        return deepcopy(rec)

    def emit(self, stream: io.BytesIO, record_writer_cls) -> None:
        """
        Write the TES4 record directly to a stream using the provided RecordWriter class.
        """
        rec = self.build_record()
        writer = record_writer_cls(stream)
        writer.write_record(rec)


import struct
from typing import List, Dict, Optional
import io

cnt_compressed_fieldsrecord = 0
cnt_total_fieldsrecord = 0
cnt_uncompressed_fieldsrecord = 0
cnt_total_groups = 0

from collections import defaultdict

class PluginReadingContext:
    """
    Container for stateful parsing metrics and counters.
    Keeps parsing state (encounter dictionaries, counters, verbosity)
    isolated per parsing session.
    """

    def __init__(self, verbose: bool = False, pluginName = 'Example.esp'):
        # encounter tallies
        self.record_encounters = defaultdict(int)
        self.group_encounters = defaultdict(int)
        
        self.pluginName = pluginName

        # compression statistics
        self.cnt_compressed_fieldsrecord = 0
        self.cnt_uncompressed_fieldsrecord = 0
        self.cnt_total_fieldsrecord = 0
        self.cnt_total_groups = 0

        # control flags
        self.verbose = verbose

    def bump_record(self, record_type: str):
        """Increment record-type encounter counter."""
        self.record_encounters[record_type] += 1

    def bump_group(self, group_label: str):
        """Increment group-label encounter counter."""
        self.group_encounters[group_label] += 1

    def add_compression_stat(self, compressed: bool):
        """Update compression statistics."""
        self.cnt_total_fieldsrecord += 1
        if compressed:
            self.cnt_compressed_fieldsrecord += 1
        else:
            self.cnt_uncompressed_fieldsrecord += 1

    # convenient summaries
    def summarize(self) -> dict:
        """Return a consolidated snapshot of statistics."""
        return {
            "record_stats": dict(self.record_encounters),
            "group_stats": dict(self.group_encounters),
            "compressed": self.cnt_compressed_fieldsrecord,
            "uncompressed": self.cnt_uncompressed_fieldsrecord,
            "total": self.cnt_total_fieldsrecord,
            "groups": self.cnt_total_groups,
        }

    def __repr__(self) -> str:
        return (
            f"<PluginReadingContext records={len(self.record_encounters)} "
            f"groups={len(self.group_encounters)} total={self.cnt_total_fieldsrecord}>"
        )
        

    def dumpXml(self) -> str:
        """Return an XML-formatted summary of parsing stats (pipe-safe, xmllint-valid)."""
        s = self.summarize()

        def safe_attr(value):
            if value is None:
                return "UNKNOWN"
            return str(value).replace('"', "_").replace("'", "_")

        root = ET2.Element("PluginSummary", name=safe_attr(s.get("plugin", "")))
        stats_el = ET2.SubElement(root, "Statistics")
        ET2.SubElement(stats_el, "Groups").text = str(s.get("groups", 0))
        ET2.SubElement(stats_el, "TotalRecords").text = str(s.get("total_records", 0))
        ET2.SubElement(stats_el, "Compressed").text = str(s.get("compressed", 0))
        ET2.SubElement(stats_el, "Uncompressed").text = str(s.get("uncompressed", 0))

        recs_el = ET2.SubElement(stats_el, "RecordStats")
        for k, v in sorted(s.get("record_stats", {}).items()):
            safe_name = safe_attr(k)
            ET2.SubElement(recs_el, "Entry", name=safe_name, count=str(v))

        groups_el = ET2.SubElement(stats_el, "GroupStats")
        for k, v in sorted(s.get("group_stats", {}).items()):
            safe_name = safe_attr(k)
            ET2.SubElement(groups_el, "Entry", name=safe_name, count=str(v))

        return ET2.tostring(root, encoding="unicode")




class LEReader:
    """Little-endian reader with bounds checks."""
    
    def __init__(self, buf: io.BytesIO, base_canonoffset: int = 0):
        """
        Initialize the LEReader with a buffer.
        
        :param buf: The input buffer.
        """
        self._stream = buf
        self.base_canonoffset = base_canonoffset

    def tell(self) -> int:
        """Return the current position in the stream."""
        return self._stream.tell()
        
    def canontell(self):
        return self.base_canonoffset + self._stream.tell()

    def seek(self, pos: int, whence: int = io.SEEK_SET) -> int:
        """Seek to a specific position in the stream."""
        return self._stream.seek(pos, whence)

    def read(self, n: int) -> bytes:
        """Read `n` bytes from the stream and print them as hex."""
        b = self._stream.read(n)
        if len(b) != n:
            raise EOFError(f"Unexpected EOF: wanted {n} bytes, got {len(b)}")

        # Print the octets in hexadecimal form
        hex_bytes = " ".join(f"{byte:02X}" for byte in b)
        verboseprint(f"[read {n} bytes @ {self._stream.tell() - n:#x}]: {hex_bytes}")

        return b


    def u8(self) -> int:
        """Read an unsigned 8-bit integer."""
        return struct.unpack("<B", self.read(1))[0]

    def u16(self) -> int:
        """Read an unsigned 16-bit integer."""
        return struct.unpack("<H", self.read(2))[0]

    def u32(self) -> int:
        """Read an unsigned 32-bit integer."""
        return struct.unpack("<I", self.read(4))[0]

    # ---- Signed integers ----
    def i8(self) -> int:
        return struct.unpack("<b", self.read(1))[0]

    def i16(self) -> int:
        return struct.unpack("<h", self.read(2))[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.read(4))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.read(8))[0]

    # ---- Floating point ----
    def f32(self) -> float:
        return struct.unpack("<f", self.read(4))[0]

    def f64(self) -> float:
        return struct.unpack("<d", self.read(8))[0]

    def remaining(self) -> int:
        """Return the number of remaining bytes in the stream."""
        cur = self._stream.tell()
        self._stream.seek(0, io.SEEK_END)
        end = self._stream.tell()
        self._stream.seek(cur, io.SEEK_SET)
        return end - cur

import base64
import binascii
import xml.etree.ElementTree as ET

class Record:
    def __init__(self, reader: LEReader):
        self.reader = reader
        self.type: str = ""
        self.size: int = 0
        self.flags: int = 0
        self.record_id: int = 0
        self.timestamp: int = 0
        self.version_control_info: int = 0
        self.internal_version: int = 0
        self.data: bytes = b""
        self.fields: List[Dict[str, Optional[bytes]]] = []


    def __repr__(self) -> str:
        """Return a developer-friendly string representation of the Record."""
        field_summaries = [
            f"{f['field_type']}[{f['field_size']}B]" for f in self.fields
        ]
        fields_str = ", ".join(field_summaries) if field_summaries else "no fields"
        return (
            f"<Record type={self.type!r} "
            f"size={self.size} flags={self.flags:#x} id={self.record_id} "
            f"timestamp={self.timestamp} "
            f"vci={self.version_control_info} "
            f"iver={self.internal_version} "
            f"fields=[{fields_str}]>"
        )

    def consume(self, ctx: PluginReadingContext):
        """Parse a record from the stream."""
        self.type = self._consume_type()

        if self.type == 'GRUP':
            return "GRUPABORT"

        # Record encounter tracking
        #RecordEncounterDict[self.type] += 1
        ctx.bump_record(self.type)
        # todo: self.offset (record where I begin)
        self.canonoffset = self.reader.canontell()
        self.canonsize = self.size


        self.size = self._consume_size()
        self.flags = self._consume_flags()
        self.record_id = self._consume_record_id()
        self.timestamp = self._consume_timestamp()
        self.version_control_info = self._consume_version_control_info()
        self.internal_version = self._consume_internal_version()
        self.unknown = self._consume_unknown()
        self.data = self._consume_data()
        #self.fields = self._consume_fields()
        self.fields = self._consume_fields(ctx)
        self.fieldsCompressedBlob = None
        self.fieldsCompressedBlobLength = -1 # u32 before the blob

    def _consume_type(self) -> str:
        """Read and return the 4-character type."""
        return self.reader.read(4).decode('utf-8')

    def _consume_size(self) -> int:
        """Read and return the size (uint32)."""
        return self.reader.u32()

    def _consume_flags(self) -> int:
        """Read and return flags (uint32)."""
        return self.reader.u32()

    def _consume_record_id(self) -> int:
        """Read and return record ID (uint32)."""
        return self.reader.u32()

    def _consume_timestamp(self) -> int:
        """Read and return timestamp (uint16)."""
        return self.reader.u16()

    def _consume_version_control_info(self) -> int:
        """Read and return version control info (uint16)."""
        return self.reader.u16()

    def _consume_internal_version(self) -> int:
        """Read and return internal version (uint16)."""
        return self.reader.u16()

    def _consume_unknown(self) -> int:
        """Read and return unknown (uint16)."""
        return self.reader.u16()

    def _consume_data(self) -> bytes:
        """Read the data field of the size specified earlier."""
        return self.reader.read(self.size)

    #def _consume_fields(self) -> List[Dict[str, bytes]]:
    def _consume_fields(self, ctx: "PluginReadingContext") -> List[Dict[str, bytes]]:
        """
        Parse fields from self.data. If the record's flags indicate compression
        (bit 0x00040000), first read a leading uint32 expected length, then
        zlib-decompress the remainder and parse fields from the decompressed blob.
        """
        buf = self.data
        #global cnt_compressed_fieldsrecord, cnt_total_fieldsrecord, cnt_uncompressed_fieldsrecord
        #cnt_total_fieldsrecord += 1
        
        compressed = bool(self.flags & 0x00040000)
        ctx.add_compression_stat(compressed)

        # Handle compressed payloads
        if compressed:
        #if self.flags & 0x00040000:
            cnt_compressed_fieldsrecord += 1
            sub = LEReader(io.BytesIO(buf), self.reader.canontell())
            if sub.remaining() < 4:
                raise ValueError("Compressed record too short to contain expected length")
            expected_len = sub.u32()  # declared decompressed size

            # Read the compressed payload and decompress
            compressed_blob = sub.read(sub.remaining())
            import zlib
            try:
                buf = zlib.decompress(compressed_blob)
            except zlib.error as e:
                raise ValueError(f"zlib decompression failed: {e}")

            if len(buf) != expected_len:
                print(f"Warning: decompressed length {len(buf)} != expected {expected_len}")
        else:
            pass
            #cnt_uncompressed_fieldsrecord += 1

        # Now parse fields from buf (either original or decompressed)
        fields: List[Dict[str, bytes]] = []
        sub_reader = LEReader(io.BytesIO(buf), self.reader.canontell())
        while sub_reader.remaining() > 0:
            field_type = sub_reader.read(4).decode('ascii', errors='replace')
            verboseprint('Consuming a FIELDNAME (' + str(field_type) + ')')

            if sub_reader.remaining() < 2:
                raise ValueError("Truncated field: missing uint16 length")
            field_size = sub_reader.u16()
            verboseprint('Consuming a FIELDLEN' + str(field_size))

            if sub_reader.remaining() < field_size:
                raise ValueError("Truncated field data")
            field_data = sub_reader.read(field_size)

            fields.append({
                "field_type": field_type,
                "field_size": field_size,
                "field_data": field_data
            })

        return fields
        
    def dumpHexBytes(self, mode: str = "xxd", show_ascii: bool = True) -> str:
        """
        Dump the record’s full binary payload (header + data) in a given encoding.

        mode: 'xxd' | 'raw' | 'base64'
        show_ascii: if True, append an ASCII column like xxd/hexdump -C.
        """
        import binascii, base64

        # Build complete record blob (header + data)
        header = (
            self.type.encode("ascii") +
            self.size.to_bytes(4, "little") +
            self.flags.to_bytes(4, "little") +
            self.record_id.to_bytes(4, "little") +
            self.timestamp.to_bytes(2, "little") +
            self.version_control_info.to_bytes(2, "little") +
            self.internal_version.to_bytes(2, "little")
        )
        blob = header + self.data

        if mode == "raw":
            return binascii.hexlify(blob).decode("ascii")

        elif mode == "base64":
            return base64.b64encode(blob).decode("ascii")

        elif mode == "xxd":
            lines = []
            base_offset = getattr(self, "canonoffset", 0)

            for i in range(0, len(blob), 16):  # 16 bytes per line
                chunk = blob[i:i + 16]
                hexpart = " ".join(f"{b:02x}" for b in chunk)
                if len(chunk) < 16:
                    # pad trailing space so ASCII column aligns
                    hexpart += "   " * (16 - len(chunk))

                if show_ascii:
                    # printable ASCII or '.' for others
                    asciipart = "".join((chr(b) if 32 <= b < 127 else ".") for b in chunk)
                    lines.append(f"{base_offset + i:08x}: {hexpart}  {asciipart}")
                else:
                    lines.append(f"{base_offset + i:08x}: {hexpart}")

            return "\n".join(lines)

        else:
            raise ValueError("Invalid mode for dumpHexBytes: expected 'xxd', 'raw', or 'base64'")



    # ─────────────────────────────
    # Dump: XML view
    # ─────────────────────────────
    import xml.etree.ElementTree as ET
    import binascii

    def dumpXml(self, recursive: bool = True) -> str:
        """
        Return a structured XML representation of the record header and fields.
        If a parser is registered for this record type, its decoded structure
        is emitted; otherwise raw field data are dumped as hex.
        """

        # --- attribute sanitizer ---
        def safe_attr(value):
            if value is None:
                return ""
            return str(value).replace('"', "_").replace("'", "_")

        root = ET2.Element(
            "Record",
            type=safe_attr(self.type),
            size=str(self.size),
            flags=hex(self.flags),
            record_id=hex(self.record_id),
            timestamp=str(self.timestamp),
            version_control_info=str(self.version_control_info),
            internal_version=str(self.internal_version),
        )

        fields_el = ET2.SubElement(root, "Fields")

        # --- recursive serializer for arbitrary decoded data ---
        def build_xml_from_data(parent_el, data):
            if isinstance(data, dict):
                for k, v in data.items():
                    if k == "_validation":
                        continue
                    child = ET2.SubElement(parent_el, "Field", name=safe_attr(k))
                    build_xml_from_data(child, v)
                return

            if isinstance(data, list):
                for idx, item in enumerate(data):
                    child = ET2.SubElement(parent_el, "Item", index=str(idx))
                    build_xml_from_data(child, item)
                return

            parent_el.text = "" if data is None else str(data)

        # --- attempt schema/registry parse ---
        decoded_data = None
        try:
            parser = ParserRegistry.get(self.type)
            if parser:
                decoded_obj = ParserRegistry.decode(self)
                decoded_data = getattr(decoded_obj, "decoded", decoded_obj)
        except Exception as e:
            err_el = ET2.SubElement(fields_el, "ParseError")
            err_el.text = f"{type(e).__name__}: {e}"

        if decoded_data is not None:
            build_xml_from_data(fields_el, decoded_data)
        else:
            # fallback: raw field dump
            for f in self.fields:
                fe = ET2.SubElement(
                    fields_el,
                    "Field",
                    type=safe_attr(f.get("field_type", "?")),
                    size=str(f.get("field_size", 0)),
                )
                data = f.get("field_data", b"")
                if data:
                    try:
                        fe.text = binascii.hexlify(data).decode("ascii")
                    except Exception:
                        fe.text = "<binary data>"

        return ET2.tostring(root, encoding="unicode")



class Group:
    def __init__(self, reader: LEReader):
        self.reader = reader
        self.label: str = ""
        self.size: int = 0
        self.group_type: int = 0
        self.timestamp: int = 0
        self.version_control_info: int = 0
        self.unknown: int = 0
        self.data: bytes = b""
        self.records: List[Record] = []

    def __repr__(self) -> str:
        """Developer-friendly string representation of the Group."""
        return (
            f"<Group label={self.label!r} size={self.size} "
            f"type={self.group_type} ts={self.timestamp} "
            f"vci={self.version_control_info} unk={self.unknown} "
            f"records={len(self.records)}>"
        )

    def consume(self, ctx: PluginReadingContext):
        """Parse a GRUP structure from the stream."""
        # we've already consumed "GRUP"
        self.size = self._consume_size()
        self.label = self._consume_label()
        #global cnt_total_groups
        #cnt_total_groups += 1
        #GroupEncounterDict[self.label] += 1  # Count groups by label
        ctx.cnt_total_groups += 1
        ctx.bump_group(self.label)

        self.group_type = self._consume_group_type()
        self.timestamp = self._consume_timestamp()
        self.version_control_info = self._consume_version_control_info()
        self.unknown = self._consume_unknown()

        # compute the data section (remainder of the group)
        remaining_data_len = self.size - 24  # header size = 24 bytes total
        self.data = self.reader.read(remaining_data_len)

        # Now we need to parse records within this group's data
        sub_reader = LEReader(io.BytesIO(self.data), self.reader.canontell())
        while sub_reader.remaining() > 0:
            rec = Record(sub_reader)
            #result = rec.consume()
            #if result == "GRUPABORT":
            #    sub_group = Group(sub_reader)
            #    sub_group.consume()
            #    self.records.append(sub_group)
            #else:
            #    self.records.append(rec)
            result = rec.consume(ctx)
            if result == "GRUPABORT":
               sub_group = Group(sub_reader)
               sub_group.consume(ctx)
               self.records.append(sub_group)
            else:
               self.records.append(rec)

    # ---- component readers ----
    def _consume_size(self) -> int:
        return self.reader.u32()

    def _consume_label(self) -> str:
        return self.reader.read(4).decode("ascii", errors="replace")

    def _consume_group_type(self) -> int:
        return self.reader.i32()

    def _consume_timestamp(self) -> int:
        return self.reader.u16()

    def _consume_version_control_info(self) -> int:
        return self.reader.u16()

    def _consume_unknown(self) -> int:
        return self.reader.u32()
        
     # ─────────────────────────────
    # Dump: Hex modes
    # ─────────────────────────────
    def dumpHexBytes(self, mode: str = "xxd") -> str:
        """
        Dump this group's header + data bytes.
        mode: 'xxd' | 'raw' | 'base64'
        """
        header = (
            b"GRUP" +
            self.size.to_bytes(4, "little") +
            self.label.encode("ascii", errors="replace")[:4].ljust(4, b"\x00") +
            self.group_type.to_bytes(4, "little", signed=True) +
            self.timestamp.to_bytes(2, "little") +
            self.version_control_info.to_bytes(2, "little") +
            self.unknown.to_bytes(4, "little")
        )
        blob = header + self.data

        if mode == "raw":
            return binascii.hexlify(blob).decode("ascii")

        elif mode == "base64":
            return base64.b64encode(blob).decode("ascii")

        elif mode == "xxd":
            hexstr = binascii.hexlify(blob).decode("ascii")
            lines = []
            for i in range(0, len(hexstr), 32):  # 16 bytes per line
                chunk = hexstr[i:i + 32]
                spaced = " ".join(chunk[j:j + 2] for j in range(0, len(chunk), 2))
                lines.append(f"{i // 2:08x}: {spaced}")
            return "\n".join(lines)

        else:
            raise ValueError("Invalid mode for dumpHexBytes: expected 'xxd', 'raw', or 'base64'")

    # ─────────────────────────────
    # Dump: XML view
    # ─────────────────────────────


    def dumpXml(self, recursive: bool = True) -> str:
        """
        Return an XML representation of this group and its contained records.
        If recursive=True, nested groups are serialized too.
        """
        # --- sanitize all attributes ---
        def safe_attr(value):
            if value is None:
                return ""
            return str(value).replace('"', "_").replace("'", "_")

        root = ET2.Element(
            "Group",
            label=safe_attr(self.label),
            size=str(self.size),
            group_type=str(self.group_type),
            timestamp=str(self.timestamp),
            version_control_info=str(self.version_control_info),
            unknown=hex(self.unknown) if hasattr(self, "unknown") else "0x0",
            record_count=str(len(self.records)),
        )

        for rec in self.records:
            try:
                if isinstance(rec, Group) and recursive:
                    # Nested group — recurse
                    sub_xml = rec.dumpXml(recursive=True)
                    sub_elem = ET2.fromstring(sub_xml)
                    root.append(sub_elem)
                elif hasattr(rec, "dumpXml"):
                    # Regular record
                    sub_xml = rec.dumpXml()
                    sub_elem = ET2.fromstring(sub_xml)
                    root.append(sub_elem)
                else:
                    # Fallback: placeholder entry
                    ET2.SubElement(root, "RecordPlaceholder",
                                  type=safe_attr(getattr(rec, "type", "?")))
            except Exception as e:
                # Defensive: don't let one broken record spoil the XML
                err_el = ET2.SubElement(root, "RecordError")
                err_el.text = f"Error serializing record: {e}"

        return ET2.tostring(root, encoding="unicode")


from abc import ABC, abstractmethod

class AlreadyReadRecord(ABC):

    _schema_cache = defaultdict()
    """
    Abstract base class for records that have already been read into memory.
    """
    def __init__(self, record: 'Record'):
        self.type = record.type
        self.rawbytes = record.data
        self.fields = record.fields
        self.decoded = {}  # for parsed, meaningful data

    @classmethod
    def fromRecord(cls, record: 'Record') -> 'AlreadyReadRecord':
        """
        Construct a subclass instance from an existing Record.
        """
        instance = cls(record)
        instance.parse_fields()
        return instance

    @abstractmethod
    def parse_fields(self):
        """Parse the field data into structured attributes."""
        pass
        
    @classmethod
    def fromRecordUsingSchemaAutoReifying(cls, record: 'Record', schema: Dict[str, Any]) -> 'AlreadyReadRecord':
        """
        Create or reuse a subclass bound to a schema.
        """
        rec_type = schema.get("record", record.type)
        cache = cls._schema_cache

        if rec_type not in cache:
            # Build a subclass on first encounter
            decoder = ChartDecoder(schema)

            def parse_fields(self):
                # Transform field list into (name, bytes) pairs expected by ChartDecoder
                subrecords = [(f["field_type"], f["field_data"]) for f in self.fields]
                self.decoded = decoder.parse(subrecords)
                return self.decoded

            subclass = type(f"{cls.__name__}_{rec_type}_Schema", (cls,), {"parse_fields": parse_fields})
            subclass._schema = schema
            subclass._decoder = decoder
            cache[rec_type] = subclass

        subclass = cache[rec_type]
        inst = subclass(record)
        inst.parse_fields()
        return inst


class BookRecord(AlreadyReadRecord):
    """
    Specialized parser for BOOK-type records.
    """

    # Example of the TES3/4 BOOK structure:
    # EDID + FULL + MODL - DESC - ICON + DATA
    # (Using cardinalities: '+' required, '-' optional, '*' repeating)
    FIELD_CARDINALITY = {
        "EDID": "+",  # Editor ID (string)
        "FULL": "+",  # Display name
        "DESC": "-",  # Description
        "ICON": "-",  # Icon path
        "MODL": "-",  # Model name
        "DATA": "+",  # Book data structure (flags, value, weight, etc.)
        "TEXT": "*",  # Embedded text / extra content
    }

    def parse_fields(self):
        """
        Turn field blobs into meaningful values.
        """
        for f in self.fields:
            name = f["field_type"]
            blob = f["field_data"]
            count = self.FIELD_CARDINALITY.get(name, "?")

            if name in ("EDID", "FULL", "DESC", "ICON", "MODL", "TEXT"):
                # interpret as null-terminated or plain ASCII strings
                try:
                    value = blob.decode("utf-8").rstrip("\x00")
                except UnicodeDecodeError:
                    value = blob.decode("latin-1", errors="replace")

            elif name == "DATA":
                # BOOK.DATA often packs value, weight, flags etc.
                # e.g., struct <IfH> → value (int32), weight (float32), flags (uint16)
                if len(blob) >= 10:
                    value, weight, flags = struct.unpack("<IfH", blob[:10])
                    value = {
                        "value": value,
                        "weight": weight,
                        "flags": flags
                    }
                else:
                    value = blob.hex()

            else:
                # unknown subrecord
                value = blob.hex()

            # handle cardinality
            if count == "*":
                self.decoded.setdefault(name, []).append(value)
            elif count in ("+", "-"):
                self.decoded[name] = value
            else:
                # unknown cardinality—keep raw
                self.decoded.setdefault("_unknown", []).append((name, value))

    def __repr__(self) -> str:
        parts = []
        for k, v in self.decoded.items():
            if isinstance(v, list):
                parts.append(f"{k}={len(v)} items")
            else:
                if isinstance(v, dict):
                    val = ", ".join(f"{ik}={iv}" for ik, iv in v.items())
                else:
                    val = repr(v)
                parts.append(f"{k}={val}")
        body = ", ".join(parts)
        return f"<BookRecord {self.type} {body}>"



from collections import defaultdict
import argparse


# these stay global because Record() / Group() update them internally
#RecordEncounterDict = defaultdict(int)
#GroupEncounterDict = defaultdict(int)

class ParserRegistry:
    """
    Central registry for record-type parsers.
    Supports manual and schema decoders, ordered by priority.
    Integrates with expansion pack discovery.
    """

    # Registry: record_type → list of (priority, parser_info)
    _registry: Dict[str, List[Tuple[int, Dict[str, Any]]]] = {}

    @classmethod
    def register(
        cls,
        record_type: str,
        manual_cls=None,
        schema=None,
        priority: int = 50,
        source: Optional[str] = None,
    ):
        """
        Register a parser for a record type.
        Lower priority values load first (higher precedence).
        """
        record_type = record_type.upper()
        entry = {
            "manual": manual_cls,
            "schema": schema,
            "source": source or "<direct>",
        }
        if record_type not in cls._registry:
            cls._registry[record_type] = []
        cls._registry[record_type].append((priority, entry))
        cls._registry[record_type].sort(key=lambda x: x[0])  # stable ascending
        if VerboseMode.enabled:
            print(f"🔖 Registered parser for {record_type} "
                  f"(priority={priority}, source={entry['source']})")

    @classmethod
    def get(cls, record_type: str) -> Optional[List[Tuple[int, Dict[str, Any]]]]:
        return cls._registry.get(record_type.upper())

    @classmethod
    def available_types(cls) -> List[str]:
        return sorted(cls._registry.keys())

    @classmethod
    def preferred_entry(cls, record_type: str) -> Optional[Dict[str, Any]]:
        """Return the highest-priority parser entry for this type."""
        entries = cls.get(record_type)
        return entries[0][1] if entries else None

    @classmethod
    def decode(cls, record, parser_type: Optional[str] = None):
        """
        Decode a record using the ordered parsers for that type.
        Respects manual/schema override or falls back in priority order.
        """
        entries = cls.get(record.type)
        if not entries:
            raise ValueError(f"No parser registered for record type: {record.type}")

        # Choose parser explicitly
        if parser_type:
            for _, e in entries:
                if parser_type == "manual" and e.get("manual"):
                    return e["manual"].fromRecord(record)
                if parser_type == "schema" and e.get("schema"):
                    return AlreadyReadRecord.fromRecordUsingSchemaAutoReifying(
                        record, e["schema"]
                    )
            raise ValueError(f"No {parser_type} parser found for {record.type}")

        # Automatic mode: try each entry in priority order
        last_error = None
        for _, e in entries:
            try:
                if e.get("schema"):
                    return AlreadyReadRecord.fromRecordUsingSchemaAutoReifying(
                        record, e["schema"]
                    )
                if e.get("manual"):
                    return e["manual"].fromRecord(record)
            except Exception as err:
                last_error = err
        raise ValueError(f"All parsers failed for {record.type}: {last_error}")

    # ─────────────────────────────
    # Expansion integration
    # ─────────────────────────────
    @classmethod
    def load_expansions(
        cls,
        base_paths: Optional[List[str]] = None,
        namespace: str = "esp4",
        game_filter: Optional[Union[str, List[str]]] = None,
        verbose: bool = True,
    ) -> List[ModuleType]:
    
        objectWithRegistrationFunctionThatCallsThisClassRegister = {"register": ParserRegistry.register}
        
        loaded = scanPythonRecordTypeAndDissectorExpansionPackModules(
            base_paths=base_paths,
            namespace=namespace,
            game_filter=game_filter,
            verbose=verbose,
            registrationObject=objectWithRegistrationFunctionThatCallsThisClassRegister,
        )

        for mod in loaded:
            if getattr(mod, "ESP4_AUTO_REGISTER", False):
                record_type = getattr(mod, "RECORD_TYPE", None)
                manual_cls = getattr(mod, "MANUAL_CLASS", None)
                schema = getattr(mod, "SCHEMA", None)
                priority = getattr(mod, "LOAD_PRIORITY", 50)
                if record_type:
                    cls.register(
                        record_type,
                        manual_cls=manual_cls,
                        schema=schema,
                        priority=priority,
                        source=mod.__name__,
                    )
                    if verbose:
                        print(f"🧩 Auto-registered {record_type} "
                              f"(priority={priority}) from {mod.__name__}")
        return loaded
        
    @classmethod
    def describe(cls, record_type: Optional[str] = None):
        types = [record_type.upper()] if record_type else cls.available_types()
        for t in types:
            entries = cls.get(t)
            if not entries:
                continue
            print(f"\nType: {t}")
            for priority, e in entries:
                flags = []
                if e.get("manual"): flags.append("manual")
                if e.get("schema"): flags.append("schema")
                print(f"  {priority:3d}  {', '.join(flags):8}  from {e.get('source')}")

    @classmethod
    def list_known_types(cls) -> List[str]:
        """Alias for available_types(), for command-line consistency."""
        return cls.available_types()


def parse_esp_records(
    filename: str,
    *,
    verbose: bool = True,
    print_records: bool = True,
    print_groups: bool = True,
):
    """
    Read an ESP/ESM, return the flat list of top-level objects (Records and Groups),
    and also print the same stats the old top-level script printed.
    """
    ctx = PluginReadingContext(verbose=verbose)
    objects = []

    with open(filename, "rb") as f:
        reader = LEReader(f, 0)
        while True:
            if reader.remaining() == 0:
                break
            try:
                rec = Record(reader)
                consume_rec = rec.consume(ctx)

                if consume_rec == "GRUPABORT":
                    grp = Group(reader)
                    grp.consume(ctx)
                    objects.append(grp)
                    if print_groups:
                        verboseprint(grp)
                    verboseprint("Group read, looking for more records", verbose=verbose)
                else:
                    objects.append(rec)
                    if print_records:
                        verboseprint(rec)
                    verboseprint("Record read!", verbose=verbose)

            except Exception as e:
                
                verboseprint({e})

    stats = ctx.summarize()
    verboseprint("Record statistics:")
    for k, v in sorted(stats["record_stats"].items()):
        verboseprint(f"  {k}: {v}")

    return {
        "records": objects,
        **stats,
    }

def iter_all_records(objs):
    """Yield all Record instances (recurse into Groups)."""
    for obj in objs:
        if isinstance(obj, Record):
            yield obj
        elif isinstance(obj, Group):
            # recurse into children
            yield from iter_all_records(obj.records)
            
            
import sys
import errno

def pipesafeprint(*args, **kwargs):
    """
    A print() wrapper that won't crash on BrokenPipeError when output is piped.

    Usage:
        pipesafeprint(xml_str)
    """
    try:
        print(*args, **kwargs)
        sys.stdout.flush()
    except BrokenPipeError:
        # stdout closed early by the consumer (e.g. xmllint)
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(0)

            

def dump_xml_plugin(filename: str, output: Optional[str] = None, verbose: bool = True):
    """
    Read an ESP/ESM file and dump the full contents as a single XML document.

    Parameters
    ----------
    filename : str
        Path to the ESP/ESM file.
    output : str, optional
        If provided, write XML to this file. Otherwise, print to stdout.
    verbose : bool
        Whether to print progress information.
    """
    result = parse_esp_records(filename, verbose=verbose, print_records=False, print_groups=False)
    objs = result["records"]

    from xml.etree import ElementTree as ET

    root = ET2.Element("Plugin", name=filename)
    stats = result.copy()
    for k in ("records",):  # omit full record list from stats
        stats.pop(k, None)
    meta_el = ET2.SubElement(root, "Statistics")
    for key, val in stats.items():
        if isinstance(val, dict):
            sub_el = ET2.SubElement(meta_el, key)
            for k2, v2 in val.items():
                ET2.SubElement(sub_el, "Entry", name=str(k2), count=str(v2))
        else:
            ET2.SubElement(meta_el, key).text = str(val)

    # append all records/groups
    for obj in objs:
        if hasattr(obj, "dumpXml"):
            sub_xml = obj.dumpXml(recursive=True)
            root.append(ET2.fromstring(sub_xml))

    xml_str = ET2.tostring(root, encoding="unicode")
    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(xml_str)
        if verbose:
            print(f"📄 XML written to {output}")
    else:
        pipesafeprint(xml_str)

def xml_to_json(xml_text: str) -> str:
    def elem_to_dict(elem):
        d = {elem.tag: {} if elem.attrib else None}
        children = list(elem)
        if children:
            dd = {}
            for dc in map(elem_to_dict, children):
                for k, v in dc.items():
                    dd.setdefault(k, []).append(v)
            d = {elem.tag: dd}
        if elem.attrib:
            d[elem.tag].update({f"@{k}": v for k, v in elem.attrib.items()})
        if elem.text and elem.text.strip():
            text = elem.text.strip()
            if children or elem.attrib:
                d[elem.tag]["#text"] = text
            else:
                d[elem.tag] = text
        return d

    root = ET.fromstring(xml_text)
    return json.dumps(elem_to_dict(root), indent=2, ensure_ascii=False)
    

def dump_xml_type(filename: str, record_type: str, output: Optional[str] = None, verbose: bool = True):
    """
    Dump only the specified record type from an ESP/ESM file as XML.
    """
    import xml.etree.ElementTree as ET

    result = parse_esp_records(filename, verbose=verbose, print_records=False, print_groups=False)
    
    def collect_records(items, record_type):
        matches = []
        for item in items:
            if hasattr(item, "type") and item.type == record_type:
                matches.append(item)
            elif hasattr(item, "records"):  # it's a Group
                matches.extend(collect_records(item.records, record_type))
        return matches

    objs = collect_records(result["records"], record_type)

    root = ET2.Element("PluginTypeDump", name=filename, record_type=record_type)
    stats_el = ET2.SubElement(root, "Statistics")
    ET2.SubElement(stats_el, "RecordCount").text = str(len(objs))

    if verbose:
        print(f"Found {len(objs)} record(s) of type {record_type}")
   
    for obj in objs:
        try:
            xml_text = obj.dumpXml(recursive=True)
            if not xml_text.strip():
                # fallback: use parser-based dump
                parser = registry.find_parser(obj.type)
                parsed = parser.parse_record(obj)
                xml_text = dict_to_xml_string(parsed)
            root.append(ET2.fromstring(xml_text))
        except Exception as e:
            err = ET2.SubElement(root, "Error", record_id=hex(getattr(obj, "record_id", 0)))
            err.text = str(e)

    xml_str = ET2.tostring(root, encoding="unicode")
    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(xml_str)
        if verbose:
            print(f"XML for {record_type} written to {output}")
    else:
        pipesafeprint(xml_str)


def dump_hex_type(filename: str, record_type: str, output: Optional[str] = None, verbose: bool = True):
    """
    Dump all records of a given type as xxd-style hex (with file offsets).
    """
    result = parse_esp_records(filename, verbose=verbose, print_records=False, print_groups=False)

    def collect_records(items, record_type):
        matches = []
        for item in items:
            if hasattr(item, "type") and item.type == record_type:
                matches.append(item)
            elif hasattr(item, "records"):  # it's a Group
                matches.extend(collect_records(item.records, record_type))
        return matches

    objs = collect_records(result["records"], record_type)

    if verbose:
        print(f"Found {len(objs)} record(s) of type {record_type}")

    lines = []
    for i, obj in enumerate(objs, 1):
        try:
            lines.append(f"# {record_type} #{i}  (offset={obj.canonoffset:08x} size={obj.size})")
            lines.append(obj.dumpHexBytes(mode="xxd"))
            lines.append("")  # blank line between records
        except Exception as e:
            lines.append(f"# ERROR dumping {record_type} #{i}: {e}")
            lines.append("")

    text = "\n".join(lines)

    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(text)
        if verbose:
            print(f"Hex dump for {record_type} written to {output}")
    else:
        pipesafeprint(text)
        
        
import sqlite3

def decode_with_custom_order(rec, custom_order=None, parser_choice=None, parser_registry=None):
    """
    Decode a record using the ordered parsers for that type.
    Respects manual/schema override or falls back in priority order.
    This function supports custom reordering of parsers based on `custom_order`.

    Args:
        rec: The record to decode.
        custom_order: The custom order of parsers (list of sources).
        parser_choice: Optionally specify which parser to use (manual, schema, or None for auto).
        parser_registry: The registry that contains the parsers.

    Returns:
        The decoded record.

    Raises:
        ValueError: If all parsers fail to decode the record.
    """
    # Retrieve parsers from the registry
    entries = parser_registry.get(rec.type) if parser_registry else []

    if custom_order:
        # Sort by order index if present in custom_order
        ordered = sorted(
            entries,
            key=lambda item: custom_order.index(item[1]["source"]) if item[1]["source"] in custom_order else len(custom_order)
        )
    else:
        # Use the default order
        ordered = entries

    last_err = None
    for _, e in ordered:
        try:
            if parser_choice == "manual" and e.get("manual"):
                return e["manual"].fromRecord(rec)
            if parser_choice == "schema" and e.get("schema"):
                return AlreadyReadRecord.fromRecordUsingSchemaAutoReifying(rec, e["schema"])
            if parser_choice is None:
                # Try schema first, then manual
                if e.get("schema"):
                    return AlreadyReadRecord.fromRecordUsingSchemaAutoReifying(rec, e["schema"])
                if e.get("manual"):
                    return e["manual"].fromRecord(rec)
        except Exception as err:
            last_err = err

    raise ValueError(f"All parsers failed for {rec.type}: {last_err}")


import sys

def decode_with_custom_order_function(record_type, parser_choice, parser_registry, parser_load_order=None, describe_parser_registry=False):
    # Describe registry if required
    if describe_parser_registry:
        print("🗂  Parser Registry Contents:")
        parser_registry.describe(record_type)
        print()

    # Load custom order (temporary override)
    custom_order = None
    if parser_load_order:
        raw_order = [x.strip() for x in parser_load_order.split(",") if x.strip()]
        custom_order = raw_order
        if VerboseMode.enabled:
            print(f"⚙️  Overriding parser load order: {custom_order}")

    # Get the parser for the record type
    registered = parser_registry.get(record_type)
    if not registered:
        print(f"⚠️  No parser registered for record type {record_type}.")
        print("Available types:", ", ".join(parser_registry.available_types()))
        sys.exit(1)

    parsed_objects = []
    failed = 0

    # Decode with optional custom order
    def decode_with_custom_order(rec):
        if not custom_order:
            return parser_registry.decode(rec, parser_choice)
        
        # Temporarily reorder for this invocation
        entries = parser_registry.get(rec.type) or []
        
        # Sort by order index if present
        ordered = sorted(
            entries,
            key=lambda item: custom_order.index(item[1]["source"])
            if item[1]["source"] in custom_order
            else len(custom_order)
        )
        
        last_err = None
        for _, e in ordered:
            try:
                if parser_choice == "manual" and e.get("manual"):
                    return e["manual"].fromRecord(rec)
                if parser_choice == "schema" and e.get("schema"):
                    return AlreadyReadRecord.fromRecordUsingSchemaAutoReifying(
                        rec, e["schema"]
                    )
                if parser_choice is None:
                    if e.get("schema"):
                        return AlreadyReadRecord.fromRecordUsingSchemaAutoReifying(rec, e["schema"])
                    if e.get("manual"):
                        return e["manual"].fromRecord(rec)
            except Exception as err:
                last_err = err
        raise ValueError(f"All parsers failed for {rec.type}: {last_err}")

    return decode_with_custom_order


    

def collect_all_record_types2(records):
    """
    Collect all unique record types from the provided records list.
    
    Args:
        records (list): A list of records or groups. Each record/group should have a 'type' attribute.
    
    Returns:
        set: A set of unique record types.
    """
    record_types = set()

    def recursive_collect(items):
        """Recursively collect types from records or groups."""
        for item in items:
            if hasattr(item, 'type'):
                record_types.add(item.type)  # Add record type to the set
            elif hasattr(item, 'records'):  # It's a group, recurse through its records
                recursive_collect(item.records)

    recursive_collect(records)
    return record_types


def collect_records2(items, record_type, record_filter_type_whitelist=None):
    """
    Collect all records of the specified type from the provided list, excluding records of the type 'Group'.
    
    Args:
        items (list): The list of records or groups.
        record_type (str): The type of records to collect.
        record_filter_type_whitelist (list, optional): A whitelist of allowed record types. If None, all record types are allowed.
    
    Returns:
        list: A list of records of the specified type.
    """
    matches = []
    for item in items:
        # Ensure item has 'type' attribute (indicating it's a record) and it's of the right type
        if hasattr(item, "type") and item.type == record_type:
            if record_filter_type_whitelist is None or item.type in record_filter_type_whitelist:
                matches.append(item)
        # If item is a group (i.e., it has a 'records' attribute), recurse into its records
        elif hasattr(item, "records"):  
            matches.extend(collect_records2(item.records, record_type, record_filter_type_whitelist))
    return matches

    
def sanitize_sql_identifier2(identifier: str) -> str:
    """
    Sanitize SQL identifiers by ensuring they are properly quoted and valid.
    
    Args:
        identifier (str): The SQL identifier (e.g., column name).
    
    Returns:
        str: The sanitized identifier.
    """
    # In SQLite, we enclose identifiers with backticks to avoid issues with reserved words or special characters
    return identifier.replace("`", "``")  # Escape any backticks by doubling them



import os
import sqlite3
from sqlalchemy import create_engine, Column, Integer, String, MetaData, Table
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import SQLAlchemyError

Base = declarative_base()


def sqlize_plugin(filename: str, db_path: str, verbose: bool = True, overwrite: bool = False, parser_registry = None, record_filter_whitelist=None):
    """
    Export all records from an ESP/ESM file into a SQLite database using SQLAlchemy.

    Args:
        filename (str): Path to the ESP/ESM file.
        db_path (str): Path to the SQLite database file.
        verbose (bool, optional): Whether to print verbose output. Default is True.
        overwrite (bool, optional): Whether to overwrite existing tables in the database. Default is False.
    """
    
    overwrite = False
    # Step 1: Parse the ESP/ESM file and collect all records
    result = parse_esp_records(filename, verbose=verbose, print_records=False, print_groups=False)

    resultRecords = result['records']
    # Step 2: Collect all record types
    record_types = collect_all_record_types2(resultRecords)

    if verbose:
        print(f"Found record types: {', '.join(record_types)}")

    # Step 3: Create SQLite connection via SQLAlchemy
    engine = create_engine(f"sqlite:///{db_path}", echo=verbose)
    Session = sessionmaker(bind=engine)
    session = Session()

    total_inserted = 0
    
    if overwrite:
        Base.metadata.drop_all(engine)  # Drop existing tables if overwrite flag is set
        if verbose:
            print(f"↳ Dropped existing tables in database (overwrite mode).")

    # Step 4: Iterate over each record type and create a table
    for record_type in record_types:
        # Collect records of the current record type
        records = collect_records2(result["records"], record_type, record_filter_whitelist)

        if not records:
            if verbose:
                print(f"⚠️  No records of type {record_type} found in the file.")
            continue  # Skip to the next type if no records are found

        if verbose:
            print(f"Found {len(records)} records of type {record_type}")

        # Step 5: Create the table schema for the current record type
        first_record = records[0]  # Take the first record to get the field names
        fields = first_record.fields if hasattr(first_record, 'fields') else []

        if not fields:
            if verbose:
                print(f"⚠️  No fields found for {record_type}. Skipping this type.")
            continue

        # Debugging: Print out the fields before proceeding
        if verbose:
            print(f"Fields for {record_type}: {fields}")

        # Step 5.1: Dynamically create the table class using SQLAlchemy
        # Define a dynamic SQLAlchemy model class for the record type
        DynamicRecord = type(record_type, (Base,), {
            '__tablename__': record_type,
            'id': Column(Integer, primary_key=True, autoincrement=True)
        })

        # To avoid duplicate field names, we will append a number to duplicate fields
        field_counts = {}

        # Add dynamically created fields as columns
        for field in fields:
            if isinstance(field, str):  # If it's a simple field name (string)
                setattr(DynamicRecord, field, Column(String))
            elif isinstance(field, dict) and 'field_data' in field:  # If it's a field with 'field_data'
                field_name = field.get('field_type', 'unknown_field')

                # If field name already exists, append a number to make it unique
                if field_name in field_counts:
                    field_counts[field_name] += 1
                    field_name = f"{field_name}_{field_counts[field_name]}"
                else:
                    field_counts[field_name] = 1

                setattr(DynamicRecord, field_name, Column(String))
            else:
                if verbose:
                    print(f"⚠️ Skipping invalid field '{field}' for {record_type}. It should be a string or contain 'field_data'.")



        Base.metadata.create_all(engine)  # Create tables
        import binascii
        hexify = lambda byte_data: '\x01' + binascii.hexlify(byte_data).decode() + '\x01'
        dehexify = lambda hexified_str: binascii.unhexlify(hexified_str[1:-1])

        # Step 7: Insert records into the table
        for record in records:
            try:
            
                # decode the record first!
                
                #parser = parser_registry.find_parser(obj.type)
                
                parsed = record  # Start with the original record
                try:
                    parsedOut = parser_registry.decode(record)  # Attempt to decode the record
                    parsed = parsedOut  # If successful, use the parsed result
                except Exception as e:  # Catch any exception
                    print(f"Error parsing record: {e}")  # Print the exception error message

            
                # Prepare values to insert into the dynamically created table class
                values = {}
                for field in fields:
                    if isinstance(field, str):
                        # Directly fetch string attributes from the record
                        values[field] = getattr(record, field, None)
                    elif isinstance(field, dict) and 'field_data' in field:
                        # Extract the field data from the dictionary
                        field_name = field.get('field_type', 'unknown_field')
                        field_value = field.get('field_data', None)
                        
                        # Handle byte data: Convert to string if it's a byte sequence
                        if isinstance(field_value, bytes):
                            # Check if the byte data is null-terminated text (common in many formats)
                            try:
                                field_value = field_value.decode('utf-8').rstrip('\x00')  # Decode and strip null byte
                            except UnicodeDecodeError:
                                # If decoding fails, fallback to hexadecimal representation
                                field_value = ""+ binascii.hexlify(field_value).decode()
                        
                        # Handle textual data (if it's already a string)
                        elif isinstance(field_value, str):
                            # Just ensure it's a plain text string, no further processing needed
                            field_value = field_value.strip()  # Clean up any extra whitespace

                        # Store the decoded/processed field value in the values dictionary
                        values[field_name] = field_value


                # Debugging: Log the values that will be inserted
                if verbose:
                    print(f"Inserting values for {record_type}: {values}")

                # Create a new instance of the dynamic record model
                new_record = DynamicRecord(**values)

                # Add the new record to the session and commit it
                session.add(new_record)
                total_inserted += 1
                if verbose and total_inserted % 100 == 0:
                    print(f"    • Inserted {total_inserted} records so far...")

            except SQLAlchemyError as e:
                print(f"    ❌ Failed to insert record {getattr(record, 'id', 'N/A')}: {e}")

        # Commit the changes after each record type is processed
        session.commit()

        if verbose:
            print(f"✅ Successfully inserted {total_inserted} records into '{record_type}' table.")

    # Step 8: Close the session
    session.close()

    # Final message
    if verbose:
        print(f"✅ SQL export complete for all record types into {db_path}.")


import json
import sys
import io, base64

def normalize_construct(obj):
    """Recursively strip Construct internal state (_io, _subcons) and convert to primitives."""
    from construct import Container, ListContainer, Sequence
    if isinstance(obj, Container):
        clean = {}
        for k, v in obj.items():
            if k.startswith("_"):  # removes _io, _subcons, etc.
                continue
            clean[k] = normalize_construct(v)
        return clean

    elif isinstance(obj, (ListContainer, Sequence, list, tuple)):
        return [normalize_construct(v) for v in obj]

    elif isinstance(obj, io.BytesIO):
        try:
            return f"<BytesIO len={len(obj.getvalue())}>"
        except Exception:
            return "<BytesIO>"

    elif isinstance(obj, (bytes, bytearray)):
        return base64.b64encode(obj).decode("ascii")

    elif isinstance(obj, (int, float, str)) or obj is None:
        return obj

    else:
        # aggressively kill Construct remnant objects
        if hasattr(obj, "__dict__"):
            return normalize_construct(obj.__dict__)
        return str(obj)


# ───────────────────────────────

def process_parse_type(args, verbose=False, bPrint=False):
    # Assuming parse_esp_records, decode_with_custom_order_function, and other dependencies are already defined
    
    # Parse ESP records
    result = parse_esp_records(args.filename, verbose=verbose)
    objs = result["records"]
    record_type = args.type.upper()
    parser_choice = None if args.parser == "auto" else args.parser
    parsed_objects = []
    failed = 0

    # Describe parser registry if requested
    if args.describe_parser_registry:
        print("🗂  Parser Registry Contents:")
        ParserRegistry.describe(record_type)
        print()

    # Load custom order if provided
    custom_order = None
    if args.parser_load_order:
        raw_order = [x.strip() for x in args.parser_load_order.split(",") if x.strip()]
        custom_order = raw_order
        if verbose:
            print(f"⚙️  Overriding parser load order: {custom_order}")

    # Get the decode function with custom order
    decode_function = decode_with_custom_order_function(
        record_type,
        parser_choice or None,
        ParserRegistry,
        custom_order or [],
        args.describe_parser_registry or False
    )

    # Parse records
    for rec in iter_all_records(objs):
        if rec.type != record_type:
            continue
        try:
            parsed = decode_function(rec)
            parsed_objects.append(parsed)
        except Exception as e:
            failed += 1
            print(f"❌ Failed to parse record {rec}: {e}")

    # Check if any records were successfully parsed
    if not parsed_objects:
        print(f"⚠️  No decodable records of type {record_type}.")
        sys.exit(0)

    # Print summary of parsed records
    print(f"\n✅ Parsed {len(parsed_objects)} record(s) of type {record_type} "
          f"({failed} failed).")

    # Print the details of each parsed record if bPrint is True
    if bPrint:
        for i, p in enumerate(parsed_objects, 1):
            print(f"\n📘 {record_type} #{i}")
            data = getattr(p, "decoded", None)
            if data is None:
                data = p
              
            from construct import Container, ListContainer
            import io

            data = normalize_construct(data)
            breakpoint()
                
            print(json.dumps(data, indent=2, ensure_ascii=False))

    # Return the parsed objects (whether printed or not)
    return parsed_objects


if __name__ == "__main__":
    import sys
    import json
    import argparse

    parser = argparse.ArgumentParser(
        prog="ESPluginMetaparser",
        description="Decode, inspect, parse, and dump Bethesda ESP/ESM plugin records.",
        epilog=(
            "Available verbs:\n"
            "  stats           Show file statistics.\n"
            "  list-type       List all records of a given type.\n"
            "  parse-type      Parse and compare record decoding.\n"
            "  dump-xml-plugin Dump the entire plugin as XML.\n"
            "  dump-xml-type   Dump all records of a given type as XML.\n\n"
            "  dump-hex-type   Dump all records of a given type as xxd-style hex.\n"
            "Run `%(prog)s <verb> -h` for details on each command."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose output (affects all commands)."
    )
    subparsers = parser.add_subparsers(dest="verb", required=True)

    # stats
    p_stats = subparsers.add_parser("stats", help="Show file statistics.")
    p_stats.add_argument("filename", type=str, help="Path to the ESP/ESM file.")
    

    # list-type
    p_list = subparsers.add_parser("list-type", help="List all records of a given type.")
    p_list.add_argument("filename", type=str)
    p_list.add_argument("type", type=str)

    # parse-type
    p_parse = subparsers.add_parser("parse-type", help="Parse and compare record decoding.")
    p_parse.add_argument("filename", type=str)
    p_parse.add_argument("type", type=str)
    p_parse.add_argument(
        "--parser",
        choices=["manual", "schema", "auto"],
        default="auto",
        help="Force parser mode (manual, schema, or auto)."
    )
    p_parse.add_argument(
        "--parser-load-order",
        type=str,
        default=None,
        help=(
            "Comma-separated list of preferred parser sources or kinds "
            "(e.g. 'schema,manual' or 'bookfixmod,core'). "
            "Overrides built-in priorities temporarily."
        )
    )
    p_parse.add_argument(
        "--describe-parser-registry",
        action="store_true",
        help="Describe parser registry contents before running parse-type."
    )
    p_parse.add_argument(
        "--namespace",
        type=str,
        default="esp4",
        help="Module namespace to search for expansion packs."
    )
    p_parse.add_argument(
        "--game",
        type=str,
        default=None,
        help="Optional game filter (Skyrim, Fallout4, etc.)."
    )
    
    # dump-xml-plugin
    p_dumpxml = subparsers.add_parser("dump-xml-plugin", help="Dump the entire plugin as XML.")
    p_dumpxml.add_argument("filename", type=str, help="Path to the ESP/ESM file.")
    p_dumpxml.add_argument("-o", "--output", type=str, default=None, help="Write XML to this file.")
    
    p_dumpxmltype = subparsers.add_parser("dump-xml-type", help="Dump all records of a given type as XML.")
    p_dumpxmltype.add_argument("filename", type=str, help="Path to the ESP/ESM file.")
    p_dumpxmltype.add_argument("record_type", type=str, help="Record type to extract (e.g., BOOK, ACTI, ARMO).")
    p_dumpxmltype.add_argument("-o", "--output", type=str, default=None, help="Write XML to this file.")
    
    p_dumphextype = subparsers.add_parser("dump-hex-type", help="Dump all records of a given type as xxd-style hex.")
    p_dumphextype.add_argument("filename", type=str, help="Path to the ESP/ESM file.")
    p_dumphextype.add_argument("record_type", type=str, help="Record type to extract (e.g., BOOK, WEAP, ACTI).")
    p_dumphextype.add_argument("-o", "--output", type=str, default=None, help="Write hex dump to this file.")

    sp_sqlize_plugin = subparsers.add_parser("sqlize-plugin", help="Dump entire plugin to SQLite database")
    sp_sqlize_plugin.add_argument("plugin", help="Path to .esp/.esm file")
    sp_sqlize_plugin.add_argument("--db", required=True, help="Path to SQLite database")
    sp_sqlize_plugin.add_argument("--overwrite", action="store_true", help="Drop existing tables first")

    sp_sqlize_type = subparsers.add_parser("sqlize-type", help="Dump one record type to SQLite database")
    sp_sqlize_type.add_argument("plugin", help="Path to .esp/.esm file")
    sp_sqlize_type.add_argument("record_type", help="Record type code (e.g., BOOK, NPC_)")
    sp_sqlize_type.add_argument("--db", required=True, help="Path to SQLite database")
    sp_sqlize_type.add_argument("--overwrite", action="store_true", help="Drop existing table first")


    args = parser.parse_args()
    VerboseMode.enabled = getattr(args, "verbose", True)


    # Expansion module loading
    # ─────────────────────────────
    namespace = getattr(args, "namespace", "esp4")
    game_filter = getattr(args, "game", None)

    ParserRegistry.register(
        "BOOK",
        manual_cls=BookRecord,
        schema=DEMO_SCHEMA_TESVBOOK,
        priority=10,
        source="core",
    )

    global ParserRegistryGlobal
    ParserRegistryGlobal = ParserRegistry
    ParserRegistry.load_expansions(namespace=namespace, game_filter=game_filter)

    # stats
    if args.verb == "stats":
        result = parse_esp_records(args.filename, verbose=VerboseMode.enabled)
        stats = result.get("record_stats", {})
        print(f"\n📊 Record Type Counts — {args.filename}")
        for name, count in sorted(stats.items()):
            print(f"  {name:<8} {count}")
        print(f"\nGroups: {result['groups']}  "
              f"Records: {result['total']}  "
              f"Compressed: {result['compressed']}  "
              f"Uncompressed: {result['uncompressed']}")

    # list-type
    elif args.verb == "list-type":
        result = parse_esp_records(args.filename, verbose=False)
        recs = [
            r for r in iter_all_records(result["records"])
            if r.type == args.type.upper()
        ]
        print(f"Found {len(recs)} record(s) of type {args.type.upper()}.\n")
        for i, r in enumerate(recs, 1):
            print(f"{i:3d}: {r}")
    
    elif args.verb == "dump-xml-plugin":
        dump_xml_plugin(args.filename, args.output, verbose=VerboseMode.enabled)
        
    elif args.verb == "dump-xml-type":
        dump_xml_type(args.filename, args.record_type, args.output, verbose=VerboseMode.enabled)

    elif args.verb == "dump-hex-type":
        dump_hex_type(args.filename, args.record_type, args.output, verbose=VerboseMode.enabled)
    

    elif args.verb == "sqlize-plugin":
        sqlize_plugin(args.plugin, args.db, verbose=VerboseMode.enabled, overwrite=True, parser_registry = ParserRegistry)
  
    elif args.verb == "sqlize-type":
        sqlize_plugin(args.plugin, args.db, verbose=VerboseMode.enabled, overwrite=True, parser_registry = ParserRegistry, record_filter_whitelist=[args.record_type])

    # parse-type
    elif args.verb == "parse-type":
        process_parse_type(args, verbose=True, bPrint=True)





