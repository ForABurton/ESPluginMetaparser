"""
esp4_expl.py — Skyrim EXPL, KYWD, and AACT schemas using Construct.
"""

from construct import Struct, Int16sl, Int32ul, Float32l, Byte, Array
from ESPluginMetaparser import ChartDecoderDissector


from construct import Container, ListContainer
import io

def normalize_construct(obj):
    """Recursively convert Construct objects to plain JSON-safe structures."""
    if isinstance(obj, Container):
        # Convert Construct.Container -> dict
        return {str(k): normalize_construct(v) for k, v in obj.items()}
    elif isinstance(obj, ListContainer) or isinstance(obj, list):
        # Convert Construct.ListContainer -> list
        return [normalize_construct(v) for v in obj]
    elif isinstance(obj, (bytes, bytearray)):
        return obj.hex()
    elif isinstance(obj, io.BytesIO):
        return obj.getvalue().hex()
    elif isinstance(obj, (int, float, str)) or obj is None:
        return obj
    else:
        # Catch-all for anything exotic
        return str(obj)



# ─────────────────────────────────────────────
# Plugin metadata
# ─────────────────────────────────────────────
ESP4_PLUGIN = True
ESP4_AUTO_REGISTER = True
SUPPORTED_GAMES = ["Skyrim"]

PLUGIN_INFO = {
    "id": "esp4_expl",
    "version": "2.1",
    "description": "Construct-based EXPL, KYWD, and AACT record schemas for Skyrim.",
    "author": "Your Name",
}

# ─────────────────────────────────────────────
# Construct definitions
# ─────────────────────────────────────────────
OBND_CONSTRUCT = Struct(
    "min_x" / Int16sl,
    "min_y" / Int16sl,
    "min_z" / Int16sl,
    "max_x" / Int16sl,
    "max_y" / Int16sl,
    "max_z" / Int16sl,
)

MODT_CONSTRUCT = Array(1, Struct(
    "x" / Float32l,
    "y" / Float32l,
    "z" / Float32l,
))

DATA_CONSTRUCT = Struct(
    "field_1" / Byte,
    "field_2" / Byte,
    "field_3" / Byte,
    "field_4" / Byte,
    "field_5" / Byte,
    "field_6" / Byte,
    "field_7" / Byte,
    "field_8" / Byte,
    "field_9" / Byte,
    "field_10" / Byte,
    "field_11" / Byte,
    "field_12" / Byte,
)

CNAM_CONSTRUCT = Struct(
    "red" / Byte,
    "green" / Byte,
    "blue" / Byte,
    "unused" / Byte,
)

# ─────────────────────────────────────────────
# Schemas
# ─────────────────────────────────────────────
EXPL_SCHEMA = {
    "record": "EXPL",
    "fields": {
        "EDID": {"type": "zstring", "desc": "Editor ID", "cardinality": "+"},
        "OBND": {"type": "construct", "construct": OBND_CONSTRUCT, "desc": "Object bounds"},
        "FULL": {"type": "zstring", "desc": "Full name"},
        "MODL": {"type": "zstring", "desc": "Model path"},
        "MODT": {"type": "construct", "construct": MODT_CONSTRUCT, "desc": "Model data (floats)"},
        "EITM": {"type": "formid", "desc": "Enchantment formid"},
        "MNAM": {"type": "formid", "desc": "Modifier formid"},
        "DATA": {"type": "construct", "construct": DATA_CONSTRUCT, "desc": "Custom data (52 bytes)"},
    },
}

KYWD_SCHEMA = {
    "record": "KYWD",
    "fields": {
        "EDID": {"type": "zstring", "desc": "Editor ID"},
        "CNAM": {"type": "construct", "construct": CNAM_CONSTRUCT, "desc": "Keyword color"},
        "KSIZ": {"type": "uint32", "desc": "KYWD count"},
        "KWDA": {"type": "formid[]", "desc": "List of KYWD formIDs"},
    },
}

AACT_SCHEMA = {
    "record": "AACT",
    "desc": "Action record defining animation roots and marker color.",
    "fields": {
        "EDID": {"type": "zstring", "desc": "Action name (Editor ID)", "cardinality": "+"},
        "CNAM": {"type": "construct", "construct": CNAM_CONSTRUCT,
                 "desc": "Marker color (RGB + unused byte)", "cardinality": "-"},
    },
}

# ─────────────────────────────────────────────
# Dissectors (optional; supplement Construct)
# ─────────────────────────────────────────────
@ChartDecoderDissector.register("CNAM")
def cnam_dissector(blob: bytes):
    """Simple dissector for CNAM (RGB + unused)."""
    try:
        result = CNAM_CONSTRUCT.parse(blob)
        return normalize_construct(result)
    except Exception as e:
        return {"_error": str(e), "_raw": blob.hex()}

# ─────────────────────────────────────────────
# Auto-registration for ParserRegistry
# ─────────────────────────────────────────────
RECORD_TYPE = "EXPL"
LOAD_PRIORITY = 10
SCHEMA = EXPL_SCHEMA

def register_with_chartdecoder(core_self, parser_registry_function):
    parser_registry_function("EXPL", schema=EXPL_SCHEMA, priority=10)
    parser_registry_function("KYWD", schema=KYWD_SCHEMA, priority=12)
    parser_registry_function("AACT", schema=AACT_SCHEMA, priority=15)

