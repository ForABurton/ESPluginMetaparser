# ESPluginMetaparser

**ESPluginMetaparser** is a modular Python framework and command-line utility for decoding, validating, and reconstructing **Bethesda Creation Engine plugin files** (`.ESP`, `.ESM`, `.ESL`).  
It supports games such as *Skyrim*, *Fallout 4*, and *Starfield*, providing a flexible, schema-driven system for introspection and transformation of game records.

---

## 🧩 Core Capabilities

- Provides a metaparsing framework to assist in **binary-accurate parsing** of all standard plugin records and groups (only a couple are included for Skyrim at present to provide you an idea of how these parser plugins can work.
- **Schema-based decoding** using Python dictionaries or [Construct](https://construct.readthedocs.io/) layouts or optionally your own Python modules per record type, or dissector exits within schemas for complex data types.
- **Dynamic parser plugin discovery** via "expansion pack" modules.
- **SQL, XML, and JSON export** and **offset-aware xxd style hex printouts** for downstream analysis or integration.
- **Schema validation metadata and expects** to ease documenting new record types in new games, DLC, mod projects, or ESP-style reimplementations or bridges in other game engines.
- **Multi-stage parsing**: groups, records, fields, and header are handled first, and records decoding lazily deferred with unknown type field payload support so that you can still parse the broader file and build a vocabulary of record types as your project needs.
- **Command-line interface** with multiple verbs for inspection, parsing, and data conversion.

---

## ⚙️ Installation

**Requirements**
- Python ≥ 3.8.10 
- `sqlalchemy`, `construct` (dependency on this is light if you don't want to use construct in any of your discoverable record type parser plugins)

---

## 🧭 Command-Line Usage

The CLI provides several verbs for common operations.  
Run `python -m ESPluginMetaparser -h` for global options.

```bash
usage: ESPluginMetaparser [-h] [-v]
       {stats,list-type,parse-type,dump-xml-plugin,dump-xml-type,
        dump-hex-type,sqlize-plugin,sqlize-type} ...
```

### Global options

| Option | Description |
|---------|-------------|
| `-v`, `--verbose` | Enable verbose output for all commands (currently also shows binary frame reads) |

---

## 🔍 Verbs

### **stats**

Show high-level statistics for a plugin file.

```bash
ESPluginMetaparser stats MyMod.esp
```

**Output includes**
- Counts per record type  
- Total groups, records, compressed vs. uncompressed sections

---

### **list-type**

List all records of a given type.

```bash
ESPluginMetaparser list-type MyMod.esp BOOK
```

Displays record instances with their basic metadata.

---

### **parse-type**

Parse and optionally compare decoding for a specific record type.

```bash
ESPluginMetaparser parse-type MyMod.esp BOOK
```

**Options**

| Flag | Description |
|------|--------------|
| `--parser {manual,schema,auto}` | Force parser mode (default: auto). |
| `--parser-load-order <list>` | Comma-separated order of parser sources (e.g. `schema,manual`). |
| `--describe-parser-registry` | Dump available parsers before parsing. |
| `--namespace <name>` | Module namespace to search for expansion packs (default: `esp4`). |
| `--game <name>` | Restrict to specific game (e.g., `Skyrim`, `Fallout4`). |

---

### **dump-xml-plugin**

Dump an entire plugin as XML.

```bash
ESPluginMetaparser dump-xml-plugin MyMod.esp -o MyMod.xml
```

Generates an XML tree containing every record and subrecord.

---

### **dump-xml-type**

Dump all records of one type as XML.

```bash
ESPluginMetaparser dump-xml-type MyMod.esp BOOK -o books.xml
```

Useful for extracting structured datasets for analysis.

---

### **dump-hex-type**

Render all records of one type as xxd-style hexadecimal output.

```bash
ESPluginMetaparser dump-hex-type MyMod.esp WEAP -o weapons.hex
```

A debugging aid for low-level record comparison or reverse-engineering.

---

### **sqlize-plugin**

Export the entire plugin into a **SQLite database**.

```bash
ESPluginMetaparser sqlize-plugin MyMod.esp --db MyMod.sqlite [--overwrite]
```

**Arguments**

| Flag | Description |
|------|--------------|
| `--db` | Path to SQLite database. |
| `--overwrite` | Drop existing tables before writing. |

Each record type becomes a separate table with field columns.

---

### **sqlize-type**

Export a single record type to SQLite.

```bash
ESPluginMetaparser sqlize-type MyMod.esp NPC_ --db MyNPCs.sqlite [--overwrite]
```

This allows incremental or selective database builds.

---

## 🧩 Expansion Modules

ESPluginMetaparser supports external “expansion packs” written in Python.  
Each plugin defines new record schemas or dissectors.

Conceptual example (see `esp4_skyrim_expl_simple.py` or `esp4_skyrim_expl_construct.py`):

```python
ESP4_PLUGIN = True
SUPPORTED_GAMES = ["Skyrim"]

EXPL_SCHEMA = {
    "record": "EXPL",
    "fields": {
        "EDID": {"type": "zstring"},
        "OBND": {"type": "struct", "layout": [("min_x","short"),("max_x","short")]},
        "DATA": {"type": "bytes", "desc": "Explosion parameters"},
    },
}

def register_with_chartdecoder(core, register):
    register("EXPL", schema=EXPL_SCHEMA, priority=10)
```

Place such modules in the namespace path (e.g. `esp4/`) and they will be auto-loaded.
When launched, ESPluginMetaparser scans Python modules on sys.path whose names begin with the given namespace (default: esp4). This includes the current directory.
Any module that defines ESP4_PLUGIN = True or implements a function register_with_chartdecoder(core_self, parser_registry_function) is treated as an expansion module.
If the module also defines SUPPORTED_GAMES, it will only load when the --game filter matches.
Each discovered module is imported and its register_with_chartdecoder is called automatically to register new schemas or dissectors.

---

## 🧠 Architecture

| Component | Description |
|------------|--------------|
| **LEReader / RecordWriter** | Handles little-endian binary parsing and reconstruction. |
| **ParserRegistry** | Global registry for record decoders (manual or schema-based). |
| **ChartDecoderDissector** | Plug-in registry for bytefield interpreters. |
| **ChartEncoder / ChartDecoder** | Translates between binary blobs and structured Python dicts. Plugin writing with group and record tree retracing and TES4 record emission is planned for the future. |
| **ORM Reflection** | Auto-generates SQLAlchemy models from schemas. |

---

## 🧪 Examples

### Parse and export to XML

```bash
python -m ESPluginMetaparser dump-xml-plugin Skyrim.esm -o Skyrim.xml
```

### Analyze record counts

```bash
python -m ESPluginMetaparser stats Fallout4.esm
```

### Convert plugin to database

```bash
python -m ESPluginMetaparser sqlize-plugin MyMod.esp --db mymod.sqlite
```

---

## 🗺️ Roadmap

ESPluginMetaparser is intentionally a "Stone Soup" style bring-your-own-record-types toolkit for making your own lean ESP handling for your objective-specific-tool but should continue evolving toward a fully bidirectional and game-agnostic toolkit for Creation Engine plugins.
Upcoming priorities include:

Schema Coverage Expansion — Add comprehensive NPC_, WEAP, ARMO, and other record definitions for Skyrim, Fallout 4, and Starfield.

Writable Pipelines — Extend the decoder to support safe re-encoding, diffing, and patch generation for modified records.

Database & Export Enhancements — Improve SQL/ORM reflection, add richer XML / JSON exports, and generate formal JSON Schema outputs.

CLI Improvements — Introduce new verbs for schema introspection, record diffing, and automated plugin discovery.

Visualization & Integration — Provide graphical or web-based record browsers and integrate with external modding frameworks for validation and data exchange.


## Future: ESPluginConstructionSetConstructionSet

The ESPluginConstructionSetConstructionSet module (still conceptually sketched at present) envisions ESPluginMetaparser evolving into providing the low-level capabilities underlying a fully schema-driven, on-demand, plugin-stack-oriented web runtime — a collaborative, browser-based environment where parsing, authoring, visualization, and documentation merge into a single live workspace.

At its foundation lies a unified schema aggregation that defines not only records, but also GUI layout, asset rendering, and data binding. Both built-in and external schemas can dynamically specify how data should appear, behave, and interact across the interface. This shared specification layer governs every system: BSA-to-NIF stream-to-GLTF-stream ad lib rendering pipelines (for animation-lossy, low-poly conversions for lighter preview rendering of cells and scenes, possibly with Python extensions to speed this up), SQL query forms, visualization panels, and documentation emitters. Over time, it could dissolve the boundary between code, data, and presentation, eliminating hardcoded layouts and fixed record types in favor of declarative schema control, and enabling better interoperation with other game engines and their ecosystems and ECS/type systems.

At runtime, each schema describes how a record or object renders, how it maps to wiki-ready documentation, and how its properties generate GUI panels automatically within a Window Server–like system reminiscent of Smalltalk environments, the Xerox Alto, and X forwarding. This modularity enables users or external projects to register new schema fragments for entirely different games, formats, or toolchains, defining custom data structures, visual behaviors, and interface arrangements declaratively.

As the system matures, ESPluginMetaparser becomes a live, collaborative “construction-set-as-a-service” platform, where record definitions, visual contexts, and authored content exist as editable, possibly generative resources. The multiplugin, multischema backend will interoperate with LLM-driven orchestration, SQL query, and network-science tools surfaced to the user and used internally by the Form windows supplied by the customizer, bridging traditional Creation Kit–style workflows with modern semantic editing and data-aware visualization.

All interfaces communicate through local or remote API routes, REST calls, or SQL-accessible sessions. Each “window” or editing surface can check records in or out over the network (potentially over WebSockets in addition to HTTP), supporting multiplayer editing and real-time collaboration. Multiple contributors may query, modify, or lock shared records simultaneously, with transactional updates and schema validation managed by the stood-up server runtime.

This distributed architecture transforms the Construction Set into a hybrid of database, editor, and studio, where each schema defines structure, behavior, permissions, and synchronization semantics for every editable entity.

A new portable manifest format, .espcscsproj, will encapsulate complete Construction Set projects: including schema bindings, GUI layouts, runtime configuration, resource mounts (BSA archives, render pipelines), and API endpoints. Each manifest acts as a declarative blueprint for a workspace (fully reproducible, shareable, and composable) enabling the Construction Set to operate as both a local IDE and a networked collaborative runtime.

Together with a tool like ReedPapyri (for automatically generating Papyrus documentation wikis for entire new games or mod projects) and standard Papyrus tools like a compiler, decompiler, and IDE as used in the community, this system could enable rapid documentation of entire games, mod projects, or load-order modpacks or collections, and better enable research (data science, ML, software anthropology) projects on rich world data or quest compilation and ontology.
