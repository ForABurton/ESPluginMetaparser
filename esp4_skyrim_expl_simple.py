# esp4_expl.py

# Mark this module as an ESP4 plugin
ESP4_PLUGIN = True

# Declare supported games (Skyrim in this case)
SUPPORTED_GAMES = ["Skyrim"]

# Example schema for EXPL records
EXPL_SCHEMA = {
    "record": "EXPL",
    "fields": {
        "EDID": {"type": "zstring", "desc": "Editor ID", "cardinality": "+"},
        "OBND": {"type": "struct", "desc": "Object bounds", "layout": [
            ("min_x", "short"),
            ("min_y", "short"),
            ("min_z", "short"),
            ("max_x", "short"),
            ("max_y", "short"),
            ("max_z", "short"),
        ], "cardinality": "+"},
        "FULL": {"type": "zstring", "desc": "Full name", "cardinality": "-"},
        "MODL": {"type": "zstring", "desc": "Model path", "cardinality": "-"},
        "MODT": {"type": "struct", "desc": "Model data (3 floats per chunk)", "layout": [
            ("x", "float"),
            ("y", "float"),
            ("z", "float"),
        ], "cardinality": "+"},
        "EITM": {"type": "formid", "desc": "Enchantment formid", "cardinality": "-"},
        "MNAM": {"type": "formid", "desc": "Modifier formid", "cardinality": "-"},
        "DATA": {"type": "struct", "desc": "Custom data (52 bytes)", "layout": [
            ("field_1", "ubyte"),
            ("field_2", "ubyte"),
            ("field_3", "ubyte"),
            ("field_4", "ubyte"),
            ("field_5", "ubyte"),
            ("field_6", "ubyte"),
            ("field_7", "ubyte"),
            ("field_8", "ubyte"),
            ("field_9", "ubyte"),
            ("field_10", "ubyte"),
            ("field_11", "ubyte"),
            ("field_12", "ubyte"),
        ], "cardinality": "+"}
    }
}

KYWD_SCHEMA = {
    "record": "KYWD",
    "fields": {
        "EDID": {
            "type": "zstring",
            "desc": "Editor ID",
            "info": "Max 0x200 bytes including null terminator",
            "cardinality": "+"
        },
        "CNAM": {
            "type": "rgb",
            "desc": "Color used to identify keywords in the editor",
            "cardinality": "-"
        },
        # Optional inclusion in other records
        "KSIZ": {
            "type": "uint32",
            "desc": "KYWD count (number of keyword formids)",
            "cardinality": "-"
        },
        "KWDA": {
            "type": "formid[]",
            "desc": "List of KYWD formids, numbering KSIZ uint32 in total",
            "cardinality": "-"
        }
    }
}

AACT_SCHEMA = {
    "record": "AACT",
    "desc": "Action record. Defines animation-action roots, includes editor ID and marker color.",
    "fields": {
        # ────────────── Core Identity ──────────────
        "EDID": {
            "type": "zstring",
            "desc": "Action name (Editor ID)",
            "cardinality": "+"
        },

        # ────────────── Color Marker ──────────────
        "CNAM": {
            "type": "rgb",
            "desc": "Marker color (RGB hex). Format: Red, Green, Blue, Unused(0x00).",
            "layout": [
                ("red",   "ubyte"),
                ("green", "ubyte"),
                ("blue",  "ubyte"),
                ("unused","ubyte")
            ],
            "cardinality": "-"
        },
    }
}

#@ChartDecoderDissector.register("CNAM")
#def cnam_dissector(blob: bytes):
#    if len(blob) != 4:
#        return {"_error": "expected 4 bytes", "_raw": blob.hex()}
#    r, g, b, _ = blob
#    return {"red": r, "green": g, "blue": b}


def register_with_chartdecoder(core_self, parser_registry_function):
    """
    Register the EXPL dissector and parser with the ChartDecoder system.
    """
    # Register the EXPL dissector function with the ChartDecoderDissector
    #core_self.register("EXPL", expl_dissector)
    
    # Register the EXPL parser with the ParserRegistry
    parser_registry_function(
        'EXPL',
        schema = EXPL_SCHEMA,
        priority=10,  # Adjust priority based on your system
    )
    
    parser_registry_function(
        "KYWD",
        schema=KYWD_SCHEMA,
        priority=10
    )


