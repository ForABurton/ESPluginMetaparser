"""
ESPluginConstructionSetConstructionSetConstruction.py
-----------------------------------------------------

Full ESPM-XX meta-runtime with argparse CLI and plugin parsing.

Adds:
 - .espcscsproj project loader
 - CLI subcommands: serve / info / init / emit / nifstream / open / creationkit
 - WikiEmitterRegistry integration
 - NIFRenderPipeline stub streaming
 - PluginLoader using ESPluginMetaParser
 - Creation Kit HTML baseline GUI export
"""

import uuid, json, importlib, inspect, asyncio, sqlite3, argparse, yaml
from pathlib import Path
from fastapi import FastAPI, WebSocket
from typing import Dict, Any, Callable, List

# ---------------------------------------------------------------------------
# Schema + Function Registries
# ---------------------------------------------------------------------------

class SchemaRegistry:
    def __init__(self):
        self.schemas: Dict[str, dict] = {}
        self.guis: Dict[str, str] = {}
        self.emitters: Dict[str, Callable] = {}

    def register_schema(self, name: str, schema: dict, gui=None, emitter=None):
        self.schemas[name] = schema
        if gui:
            self.guis[name] = gui
        if emitter:
            self.emitters[name] = emitter

    def list(self): return list(self.schemas.keys())


class BindingRegistry:
    def __init__(self):
        self.bindings: Dict[str, Callable] = {}

    def register(self, name: str, func: Callable): self.bindings[name] = func
    def list(self): return {n: str(inspect.signature(f)) for n, f in self.bindings.items()}


# ---------------------------------------------------------------------------
# Wiki Emitters + Render Pipeline
# ---------------------------------------------------------------------------

class WikiEmitterRegistry:
    def __init__(self): self.emitters: Dict[str, Callable] = {}

    def register(self, name: str, func: Callable):
        print(f"[Emitter] Registered '{name}'")
        self.emitters[name] = func

    def emit(self, name: str, record, context):
        if name not in self.emitters:
            raise KeyError(f"Emitter '{name}' not registered")
        return self.emitters[name](record, context)


class NIFRenderPipeline:
    def __init__(self): self.handlers = {}
    def register_handler(self, block: str, func: Callable):
        self.handlers[block] = func
    async def render_asset(self, formid: str):
        # Stub placeholder for GLTF output
        return {"formid": formid, "gltf": f"<gltf_stream for {formid}>"}


# ---------------------------------------------------------------------------
# Plugin Loader (Integration with ESPluginMetaParser)
# ---------------------------------------------------------------------------

try:
    from ESPluginMetaParser import parse_esp_records, PluginReadingContext
except ImportError:
    print("[Warning] ESPluginMetaParser not found — plugin parsing disabled.")
    parse_esp_records = None
    PluginReadingContext = None

class PluginLoader:
    """Adapter around ESPluginMetaParser to load one or more .esp/.esm files."""
    def __init__(self, schema_registry):
        self.schema_registry = schema_registry
        self.context = PluginReadingContext() if PluginReadingContext else None

    def load_plugins(self, plugin_paths):
        if not parse_esp_records:
            print("[Loader] No ESPluginMetaParser available.")
            return []
        all_records = []
        for path in plugin_paths:
            try:
                print(f"[Loader] Parsing plugin: {path}")
                with open(path, "rb") as f:
                    data = parse_esp_records(f, self.context, self.schema_registry)
                    all_records.extend(data)
                    print(f"[Loader] Parsed {len(data)} records from {path}")
            except Exception as e:
                print(f"[Loader] Error reading {path}: {e}")
        return all_records


# ---------------------------------------------------------------------------
# Session Runtime
# ---------------------------------------------------------------------------

class SessionRuntime:
    def __init__(self, name: str, plugins: List[str], plugin_files: List[Path] = None):
        self.id = str(uuid.uuid4())
        self.name = name
        self.plugins = plugins
        self.db = sqlite3.connect(":memory:")
        self.schema_registry = SchemaRegistry()
        self.binding_registry = BindingRegistry()
        self.emitter_registry = WikiEmitterRegistry()
        self.render_pipeline = NIFRenderPipeline()
        self.plugin_loader = PluginLoader(self.schema_registry)
        self.records = []
        self.load_plugins()
        if plugin_files:
            self.load_plugin_files(plugin_files)

    def load_plugins(self):
        for modname in self.plugins:
            try:
                module = importlib.import_module(modname)
                if hasattr(module, "register_with_chartdecoder"):
                    module.register_with_chartdecoder(self, self.schema_registry.register_schema)
                if hasattr(module, "register_bindings"):
                    module.register_bindings(self.binding_registry)
                print(f"[Session] Loaded plugin: {modname}")
            except Exception as e:
                print(f"[Session] Failed to load plugin '{modname}': {e}")

    def load_plugin_files(self, plugin_files):
        parsed_records = self.plugin_loader.load_plugins(plugin_files)
        self.records.extend(parsed_records)
        self._populate_sqlite(parsed_records)
        print(f"[Session] Total records loaded: {len(self.records)}")

    def _populate_sqlite(self, records):
        cur = self.db.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS records (formid TEXT, type TEXT, edid TEXT, data TEXT)")
        for rec in records:
            formid = rec.get("formid", "")
            rectype = rec.get("type", "")
            edid = rec.get("fields", {}).get("EDID", "")
            cur.execute("INSERT INTO records VALUES (?, ?, ?, ?)", (formid, rectype, str(edid), json.dumps(rec)))
        self.db.commit()

    def run_sql(self, query: str):
        cur = self.db.cursor(); cur.execute(query)
        return cur.fetchall()

    async def checkout(self, record_type: str, formid: str):
        for rec in self.records:
            if rec.get("type") == record_type and rec.get("formid") == formid:
                return rec
        return {"type": record_type, "formid": formid, "data": {}}

    async def checkin(self, record):
        print(f"[Session {self.id}] Updated {record['type']} {record['formid']}")

    def info(self):
        return {
            "id": self.id, "name": self.name,
            "schemas": self.schema_registry.list(),
            "bindings": list(self.binding_registry.bindings.keys()),
            "records_loaded": len(self.records)
        }


# ---------------------------------------------------------------------------
# FastAPI Server Factory
# ---------------------------------------------------------------------------

def make_server(initial_plugins: List[str] = None):
    app = FastAPI(title="ESPM-XX Construction Set Runtime")
    sessions: Dict[str, SessionRuntime] = {}

    if initial_plugins:
        sess = SessionRuntime("default", initial_plugins)
        sessions[sess.id] = sess
        print(f"[Server] Default session {sess.id}")

    @app.get("/session/{sid}/info")
    async def info(sid: str): return sessions[sid].info()

    @app.post("/session/{sid}/sql")
    async def run_sql(sid: str, payload: Dict[str, str]):
        return sessions[sid].run_sql(payload.get("query","SELECT 1"))

    @app.websocket("/session/{sid}/ws/sql")
    async def ws_sql(ws: WebSocket, sid: str):
        await ws.accept(); sess = sessions[sid]
        while True:
            q = await ws.receive_text()
            try:
                await ws.send_text(json.dumps(sess.run_sql(q)))
            except Exception as e:
                await ws.send_text(json.dumps({"error": str(e)}))
    return app


# ---------------------------------------------------------------------------
# Project Utilities
# ---------------------------------------------------------------------------

def load_project_file(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if "schemas" not in data:
        raise ValueError("Project file missing 'schemas'")
    return data

def init_project_file(name: str, out: Path):
    proj = {
        "project": {"id": str(uuid.uuid4()), "name": name, "version": "0.1"},
        "schemas": ["esp4_expl"],
        "stack": {"base": ["Skyrim.esm"], "active": []},
        "session": {"sql_backend": "sqlite", "enable_nif_render": True},
    }
    out.write_text(yaml.dump(proj, sort_keys=False))
    print(f"[Init] Created {out}")


# ---------------------------------------------------------------------------
# CLI Commands
# ---------------------------------------------------------------------------

def cmd_emit(args):
    proj = load_project_file(args.project)
    sess = SessionRuntime(proj["project"]["name"], proj.get("schemas", []))
    def emit_wiki(record, ctx): 
        return f"== {record['type']} {record['formid']} ==\nData: {record['data']}"
    sess.emitter_registry.register("wiki", emit_wiki)
    record = {"type": "EXPL", "formid": "0x0001A1B2", "data": {"Damage": 120}}
    result = sess.emitter_registry.emit(args.format, record, {})
    out = Path(args.out or f"{record['type']}.{args.format}.txt")
    out.write_text(result)
    print(f"[Emit] Wrote {out}")

def cmd_nifstream(args):
    proj = load_project_file(args.project)
    sess = SessionRuntime(proj["project"]["name"], proj.get("schemas", []))
    stream = asyncio.run(sess.render_pipeline.render_asset(args.formid))
    out = Path(args.out or f"{args.formid}.gltf.json")
    out.write_text(json.dumps(stream, indent=2))
    print(f"[Render] Streamed GLTF stub to {out}")

def cmd_open(args):
    proj = load_project_file(args.project)
    plugin_files = [Path(p) for p in args.plugins]
    sess = SessionRuntime(proj["project"]["name"], proj.get("schemas", []), plugin_files=plugin_files)
    print(json.dumps(sess.info(), indent=2))

def cmd_creationkit(args):
    from jinja2 import Template
    from pathlib import Path
    gui = BaselineWindowsGenerator()
    gui.generate_all()
    html = gui.export_html()
    out = Path(args.out or "creation_kit_preview.html")
    out.write_text(html)
    print(f"[GUI] Creation Kit mock-up written to {out}")


# ---------------------------------------------------------------------------
# Main Entry with argparse
# ---------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description="ESPM-XX ConstructionSetConstructionSet runtime")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("serve", help="Run FastAPI server")
    s.add_argument("--project", type=Path, required=True)

    i = sub.add_parser("info", help="Inspect project file")
    i.add_argument("--project", type=Path, required=True)

    n = sub.add_parser("init", help="Create new project")
    n.add_argument("--name", required=True)
    n.add_argument("--out", type=Path, default=Path(".espcscsproj"))

    e = sub.add_parser("emit", help="Run wiki/markdown emitter")
    e.add_argument("--project", type=Path, required=True)
    e.add_argument("--format", default="wiki", choices=["wiki","markdown"])
    e.add_argument("--out", type=str, help="Output file path")

    r = sub.add_parser("nifstream", help="Stream a GLTF asset from formid")
    r.add_argument("--project", type=Path, required=True)
    r.add_argument("--formid", required=True)
    r.add_argument("--out", type=str, help="Output file")

    o = sub.add_parser("open", help="Open and parse one or more .esp/.esm plugins")
    o.add_argument("--project", type=Path, required=True)
    o.add_argument("--plugins", nargs="+", type=str, required=True)

    c = sub.add_parser("creationkit", help="Export HTML Creation Kit baseline")
    c.add_argument("--out", type=str, help="Output file")

    args = p.parse_args()

    if args.cmd == "init":
        init_project_file(args.name, args.out)
    elif args.cmd == "info":
        print(json.dumps(load_project_file(args.project), indent=2))
    elif args.cmd == "serve":
        import uvicorn
        proj = load_project_file(args.project)
        app = make_server(initial_plugins=proj.get("schemas", []))
        uvicorn.run(app, host="127.0.0.1", port=8000)
    elif args.cmd == "emit":
        cmd_emit(args)
    elif args.cmd == "nifstream":
        cmd_nifstream(args)
    elif args.cmd == "open":
        cmd_open(args)
    elif args.cmd == "creationkit":
        cmd_creationkit(args)
    else:
        p.print_help()

if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# GUI Baseline (unchanged)
# ---------------------------------------------------------------------------

from typing import Dict, List
from jinja2 import Template

BASELINE_WINDOWS = [
    {"id": "explosion", "title": "Explosion", "template": "explosion_window.html"},
    {"id": "cellview", "title": "Cell View", "template": "cellview_window.html"},
    {"id": "sqlforms", "title": "SQL Query Forms", "template": "sql_window.html"},
    {"id": "graph", "title": "Dynamic Graph Visualization", "template": "graph_window.html"},
    {"id": "object", "title": "Object Window", "template": "object_window.html"},
    {"id": "data", "title": "Data", "template": "data_window.html"},
    {"id": "render", "title": "Render Window", "template": "render_window.html"},
]

class BaselineWindowsGenerator:
    def __init__(self, window_server=None):
        self.window_server = window_server
        self.windows: Dict[str, dict] = {}

    def generate_all(self):
        for entry in BASELINE_WINDOWS:
            html = self.render_window(entry["id"], entry["title"])
            self.windows[entry["id"]] = {"title": entry["title"], "html": html, "zIndex": 1}
        return self.windows

    def render_window(self, win_id: str, title: str) -> str:
        html_template = Template("""
        <div id="{{ win_id }}" class="window bg-white border border-gray-300 rounded-2xl shadow-lg">
          <div class="drag-handle bg-gray-50 border-b border-gray-200 rounded-t-2xl px-3 py-2 font-semibold text-gray-800">
            {{ title }}
          </div>
          <div class="p-4 text-sm space-y-3">
            <p class="text-gray-600 italic">Placeholder content for {{ title }} window.</p>
          </div>
        </div>
        """)
        return html_template.render(win_id=win_id, title=title)

    def export_html(self) -> str:
        base_html = Template("""
        <!DOCTYPE html>
        <html lang="en">
        <head>
          <meta charset="UTF-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1.0">
          <title>ESPM Baseline Windows</title>
          <script src="https://cdn.tailwindcss.com"></script>
          <script src="https://unpkg.com/three@0.165.0/build/three.min.js"></script>
          <script src="https://unpkg.com/three@0.165.0/examples/js/controls/OrbitControls.js"></script>
          <style>
            .window { position: absolute; resize: both; overflow: auto; min-width: 280px; min-height: 200px; }
            .drag-handle { cursor: move; }
            canvas { display: block; }
          </style>
        </head>
        <body class="bg-gray-100 h-screen overflow-hidden">
          {% for id, w in windows.items() %}
            {{ w.html | safe }}
          {% endfor %}
          <script>
            document.querySelectorAll('.window').forEach(win => {
              const header = win.querySelector('.drag-handle');
              let isDragging = false, offsetX = 0, offsetY = 0;
              header.addEventListener('mousedown', e => {
                isDragging = true;
                offsetX = e.clientX - win.offsetLeft;
                offsetY = e.clientY - win.offsetTop;
                win.style.zIndex = 999;
              });
              document.addEventListener('mousemove', e => {
                if (!isDragging) return;
                win.style.left = e.clientX - offsetX + 'px';
                win.style.top = e.clientY - offsetY + 'px';
              });
              document.addEventListener('mouseup', () => isDragging = false);
            });

            const canvas = document.createElement('canvas');
            canvas.id = 'renderCanvas';
            document.body.appendChild(canvas);
            const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
            renderer.setClearColor(0xf3f4f6);
            const scene = new THREE.Scene();
            const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 1000);
            camera.position.set(3, 3, 3);
            const controls = new THREE.OrbitControls(camera, renderer.domElement);
            const light = new THREE.DirectionalLight(0xffffff, 0.8);
            light.position.set(5, 10, 7.5);
            scene.add(light, new THREE.AmbientLight(0xffffff, 0.6));
            const cube = new THREE.Mesh(new THREE.BoxGeometry(1,1,1),
              new THREE.MeshStandardMaterial({ color: 0x007bff }));
            scene.add(cube);
            function renderLoop() {
              requestAnimationFrame(renderLoop);
              cube.rotation.y += 0.01;
              controls.update();
              renderer.render(scene, camera);
            }
            renderLoop();
          </script>
        </body>
        </html>
        """)
        return base_html.render(windows=self.windows)


from abc import ABC, abstractmethod
from typing import Dict, Any
from jinja2 import Template

# ---------------------------------------------------------------------------
# Abstract Base Class
# ---------------------------------------------------------------------------

class BaselineWindowGeneratorABC(ABC):
    """
    Abstract base for all window generators.
    Each subclass must implement render() to return an HTML fragment,
    and may expose parameters for interactivity or data binding.
    """

    def __init__(self, window_id: str, title: str, position=(100, 100), size=(640, 480)):
        self.window_id = window_id
        self.title = title
        self.position = position
        self.size = size

    @abstractmethod
    def render(self, **kwargs) -> str:
        """Return the HTML string for this window."""
        pass

    def _base_style(self) -> str:
        """Generate base inline CSS for size/position."""
        left, top = self.position
        width, height = self.size
        return f"top:{top}px; left:{left}px; width:{width}px; height:{height}px;"


# ---------------------------------------------------------------------------
# Data Window
# ---------------------------------------------------------------------------

class DataWindowGenerator(BaselineWindowGeneratorABC):
    """
    Generates an interactive Data Window showing plugins, metadata,
    and parent masters, parameterized via keyword arguments.
    """

    def render(
        self,
        plugin_files: Dict[str, str],
        active_file: str,
        created_by: str = "",
        summary: str = "",
        created_on: str = "",
        modified_on: str = "",
        parent_masters: list[str] = None
    ) -> str:
        parent_masters = parent_masters or []
        tmpl = Template("""
        <div id="{{ id }}" class="window bg-white border border-gray-300 rounded-2xl shadow-lg"
             style="{{ style }}">
          <div class="drag-handle bg-gray-50 border-b border-gray-200 rounded-t-2xl px-3 py-2 font-semibold text-gray-800">
            {{ title }}
          </div>

          <div class="p-4 text-sm space-y-4">
            <div class="grid grid-cols-3 gap-4">

              <!-- Left Panel -->
              <div class="col-span-1 border border-gray-300 rounded-md overflow-y-auto bg-gray-50">
                <table class="w-full text-sm text-left border-collapse">
                  <thead class="bg-gray-100 sticky top-0">
                    <tr>
                      <th class="px-2 py-1 border-b font-medium">Filename</th>
                      <th class="px-2 py-1 border-b font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {% for fname, status in plugin_files.items() %}
                    <tr class="{% if fname == active_file %}bg-blue-50{% endif %}">
                      <td class="px-2 py-1 border-b {% if fname == active_file %}text-blue-600 font-semibold{% endif %}">
                        <input type="checkbox" {% if fname == active_file %}checked{% endif %} class="mr-2">{{ fname }}
                      </td>
                      <td class="px-2 py-1 border-b">{{ status }}</td>
                    </tr>
                    {% endfor %}
                  </tbody>
                </table>
              </div>

              <!-- Middle Panel -->
              <div class="col-span-1 border border-gray-300 rounded-md p-3 space-y-2 bg-white">
                <div>
                  <label class="block text-gray-700 font-medium text-sm">Created By</label>
                  <input type="text" value="{{ created_by }}" class="w-full border border-gray-300 rounded-md px-2 py-1 text-sm" />
                </div>
                <div>
                  <label class="block text-gray-700 font-medium text-sm">Summary</label>
                  <textarea class="w-full h-32 border border-gray-300 rounded-md px-2 py-1 text-sm">{{ summary }}</textarea>
                </div>
                <div class="border-t pt-2 text-xs text-gray-600 space-y-1">
                  <div class="flex justify-between"><span>Created On:</span><span>{{ created_on }}</span></div>
                  <div class="flex justify-between"><span>Last Modified:</span><span>{{ modified_on }}</span></div>
                </div>
              </div>

              <!-- Right Panel -->
              <div class="col-span-1 border border-gray-300 rounded-md bg-gray-50">
                <div class="border-b bg-gray-100 px-2 py-1 font-medium text-gray-700">Parent Masters</div>
                <table class="w-full text-sm text-left">
                  <thead><tr><th class="px-2 py-1 border-b">Filename</th></tr></thead>
                  <tbody>
                    {% for pm in parent_masters %}
                    <tr><td class="px-2 py-1 border-b">{{ pm }}</td></tr>
                    {% endfor %}
                  </tbody>
                </table>
              </div>

            </div>

            <!-- Bottom Buttons -->
            <div class="flex justify-between border-t pt-3">
              <div class="space-x-2">
                <button class="px-3 py-1 bg-gray-200 hover:bg-gray-300 rounded-md text-sm">Set as Active File</button>
                <button class="px-3 py-1 bg-gray-200 hover:bg-gray-300 rounded-md text-sm">Details...</button>
              </div>
              <div class="space-x-2">
                <button class="px-4 py-1.5 bg-blue-600 hover:bg-blue-700 text-white rounded-md text-sm">OK</button>
                <button class="px-4 py-1.5 bg-gray-200 hover:bg-gray-300 rounded-md text-sm">Cancel</button>
              </div>
            </div>
          </div>
        </div>
        """)
        return tmpl.render(
            id=self.window_id,
            title=self.title,
            style=self._base_style(),
            plugin_files=plugin_files,
            active_file=active_file,
            created_by=created_by,
            summary=summary,
            created_on=created_on,
            modified_on=modified_on,
            parent_masters=parent_masters,
        )


# ---------------------------------------------------------------------------
# Example Standalone HTML Export
# ---------------------------------------------------------------------------

def export_data_window_demo(output_path: str = "data_window_demo.html"):
    """Export a demo of the Data Window as standalone HTML page."""
    generator = DataWindowGenerator("dataWindow", "Data", position=(48, 48), size=(720, 520))
    html_fragment = generator.render(
        plugin_files={
            "Fallout4.esm": "Master File",
            "DLCRobot.esm": "Master File",
            "DLCWorkshop01.esm": "Master File",
            "MushroomTower.esp": "Active File"
        },
        active_file="MushroomTower.esp",
        created_by="Sellus Gravius",
        summary="Visit the CreationKit.com/Fallout4 website.",
        created_on="12/20/2020 1:50 PM",
        modified_on="12/25/2021 1:50 PM",
        parent_masters=["Fallout4.esm"]
    )

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Data Window Demo</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    .window {{
      position: absolute;
      resize: both;
      overflow: auto;
      min-width: 480px;
      min-height: 360px;
    }}
    .drag-handle {{
      cursor: move;
    }}
  </style>
</head>
<body class="bg-gray-100 h-screen overflow-hidden p-6">
{html_fragment}
<script>
const win = document.getElementById('{generator.window_id}');
const header = win.querySelector('.drag-handle');
let isDragging = false, offsetX = 0, offsetY = 0;
header.addEventListener('mousedown', e => {{
  isDragging = true;
  offsetX = e.clientX - win.offsetLeft;
  offsetY = e.clientY - win.offsetTop;
  win.style.zIndex = 999;
}});
document.addEventListener('mousemove', e => {{
  if (!isDragging) return;
  win.style.left = e.clientX - offsetX + 'px';
  win.style.top = e.clientY - offsetY + 'px';
}});
document.addEventListener('mouseup', () => isDragging = false);
</script>
</body>
</html>
"""
    Path(output_path).write_text(full_html, encoding="utf-8")
    print(f"[GUI] Exported {output_path}")


from typing import Dict, List, Any
from jinja2 import Template
from baseline_window_generators import BaselineWindowGeneratorABC

class CellViewWindowGenerator(BaselineWindowGeneratorABC):
    """
    Generates an interactive Cell View window.
    Supports:
      - Worldspace dropdown
      - Coordinate input (X,Y) and "Go" button
      - Left table of cells (EditorID + Name)
      - Right table of objects in selected cell
      - Responsive interactivity (click to select cell)
    """

    def render(
        self,
        worldspaces: List[str],
        selected_worldspace: str,
        coords: Dict[str, int] = None,
        loaded_at_top: bool = True,
        cells: List[Dict[str, Any]] = None,
        objects: Dict[str, List[Dict[str, str]]] = None,
        selected_cell: str = "",
    ) -> str:
        coords = coords or {"x": 0, "y": 0}
        cells = cells or []
        objects = objects or {}

        tmpl = Template("""
        <div id="{{ id }}" class="window bg-white border border-gray-300 rounded-2xl shadow-lg"
             style="{{ style }}">
          <div class="drag-handle bg-gray-50 border-b border-gray-200 rounded-t-2xl px-3 py-2 font-semibold text-gray-800">
            {{ title }}
          </div>

          <div class="p-4 text-sm space-y-4">
            <!-- Top Controls -->
            <div class="flex items-center space-x-4">
              <div class="flex items-center space-x-2">
                <label class="text-sm font-medium text-gray-700">World Space</label>
                <select id="worldSelect" class="border border-gray-300 rounded-md px-2 py-1 text-sm focus:ring focus:ring-blue-300">
                  {% for w in worldspaces %}
                  <option value="{{ w }}" {% if w == selected_worldspace %}selected{% endif %}>{{ w }}</option>
                  {% endfor %}
                </select>
              </div>

              <div class="flex items-center space-x-2">
                <label class="text-sm font-medium text-gray-700">X</label>
                <input id="coordX" type="number" value="{{ coords.x }}" class="w-16 border border-gray-300 rounded-md px-2 py-1 text-sm" />
                <label class="text-sm font-medium text-gray-700">Y</label>
                <input id="coordY" type="number" value="{{ coords.y }}" class="w-16 border border-gray-300 rounded-md px-2 py-1 text-sm" />
                <button id="goBtn" class="px-3 py-1 text-sm rounded-md bg-gray-200 hover:bg-gray-300 font-medium">Go</button>
              </div>

              <label class="flex items-center space-x-2 ml-auto text-sm text-gray-700">
                <input id="loadedTopChk" type="checkbox" {% if loaded_at_top %}checked{% endif %}/>
                <span>Loaded at top</span>
              </label>
            </div>

            <!-- Split Columns -->
            <div class="grid grid-cols-2 gap-4">
              <!-- Left Column -->
              <div class="border border-gray-300 rounded-md">
                <div class="bg-gray-50 border-b border-gray-200 px-2 py-1 text-sm font-medium text-gray-800">
                  Editor ID
                </div>
                <div class="h-64 overflow-y-auto text-sm">
                  <table class="w-full text-left border-collapse" id="cellTable">
                    <thead class="bg-gray-100">
                      <tr>
                        <th class="px-2 py-1 border-b border-gray-200 font-medium">Editor ID</th>
                        <th class="px-2 py-1 border-b border-gray-200 font-medium">Name</th>
                      </tr>
                    </thead>
                    <tbody>
                      {% for c in cells %}
                      <tr data-cell="{{ c.editor_id }}" class="cursor-pointer {% if c.editor_id == selected_cell %}bg-blue-50{% else %}hover:bg-gray-50{% endif %}">
                        <td class="px-2 py-1 border-b border-gray-100 {% if c.editor_id == selected_cell %}text-blue-600 font-semibold{% endif %}">
                          {{ c.editor_id }}
                        </td>
                        <td class="px-2 py-1 border-b border-gray-100">{{ c.name }}</td>
                      </tr>
                      {% endfor %}
                    </tbody>
                  </table>
                </div>
              </div>

              <!-- Right Column -->
              <div class="border border-gray-300 rounded-md">
                <div id="objectTitle" class="bg-gray-50 border-b border-gray-200 px-2 py-1 text-sm font-medium text-gray-800">
                  {% if selected_cell %}{{ selected_cell }} Objects{% else %}Objects{% endif %}
                </div>
                <div class="h-64 overflow-y-auto text-sm" id="objectTable">
                  <table class="w-full text-left border-collapse">
                    <thead class="bg-gray-100">
                      <tr>
                        <th class="px-2 py-1 border-b border-gray-200 font-medium">Editor ID</th>
                        <th class="px-2 py-1 border-b border-gray-200 font-medium">Form ID</th>
                      </tr>
                    </thead>
                    <tbody>
                      {% for o in objects.get(selected_cell, []) %}
                      <tr class="hover:bg-gray-50 cursor-pointer">
                        <td class="px-2 py-1 border-b border-gray-100">{{ o.editor_id }}</td>
                        <td class="px-2 py-1 border-b border-gray-100">{{ o.form_id }}</td>
                      </tr>
                      {% endfor %}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <!-- Footer Buttons -->
            <div class="flex justify-end space-x-3">
              <button class="px-4 py-1.5 rounded-md bg-gray-200 hover:bg-gray-300 text-sm font-medium">Cancel</button>
              <button class="px-4 py-1.5 rounded-md bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium">OK</button>
            </div>
          </div>

          <script>
          const cellRows = document.querySelectorAll('#cellTable tbody tr');
          const objectTitle = document.getElementById('objectTitle');
          const objectTable = document.getElementById('objectTable');
          const data = {{ objects | tojson }};
          
          cellRows.forEach(row => {
            row.addEventListener('click', () => {
              cellRows.forEach(r => r.classList.remove('bg-blue-50'));
              row.classList.add('bg-blue-50');
              const cell = row.dataset.cell;
              const objs = data[cell] || [];
              objectTitle.textContent = cell + ' Objects';
              const tbody = objectTable.querySelector('tbody');
              tbody.innerHTML = '';
              objs.forEach(o => {
                const tr = document.createElement('tr');
                tr.className = 'hover:bg-gray-50 cursor-pointer';
                tr.innerHTML = `<td class="px-2 py-1 border-b border-gray-100">${o.editor_id}</td>
                                <td class="px-2 py-1 border-b border-gray-100">${o.form_id}</td>`;
                tbody.appendChild(tr);
              });
            });
          });
          </script>
        </div>
        """)
        return tmpl.render(
            id=self.window_id,
            title=self.title,
            style=self._base_style(),
            worldspaces=worldspaces,
            selected_worldspace=selected_worldspace,
            coords=coords,
            loaded_at_top=loaded_at_top,
            cells=cells,
            objects=objects,
            selected_cell=selected_cell,
        )


# ---------------------------------------------------------------------------
# Example demo exporter
# ---------------------------------------------------------------------------

def export_cell_view_demo(output_path="cell_view_demo.html"):
    gen = CellViewWindowGenerator("cellView", "Cell View", position=(64, 64), size=(720, 520))
    html_fragment = gen.render(
        worldspaces=["Interiors", "Tamriel", "Solstheim"],
        selected_worldspace="Tamriel",
        coords={"x": 10, "y": -3},
        loaded_at_top=True,
        cells=[
            {"editor_id": "BleakFallsBarrow01", "name": "Bleak Falls Barrow"},
            {"editor_id": "BleakFallsBarrow02", "name": "Bleak Falls Barrow Upper"},
            {"editor_id": "BleakcoastCave01", "name": "Bleakcoast Cave"},
        ],
        selected_cell="BleakFallsBarrow01",
        objects={
            "BleakFallsBarrow01": [
                {"editor_id": "NavMesh (2069 Tris)", "form_id": "00038373"},
                {"editor_id": "AMBDungeonCaveDrips2D", "form_id": "000171A2"},
                {"editor_id": "AMBDungeonCaveWindRad", "form_id": "000171A5"},
                {"editor_id": "AMBRumbleBLP", "form_id": "000171AF"},
            ]
        },
    )

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Cell View Demo</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    .window {{
      position: absolute;
      resize: both;
      overflow: auto;
      min-width: 480px;
      min-height: 360px;
    }}
    .drag-handle {{
      cursor: move;
    }}
  </style>
</head>
<body class="bg-gray-100 h-screen overflow-hidden p-6">
{html_fragment}
<script>
const win = document.getElementById('{gen.window_id}');
const header = win.querySelector('.drag-handle');
let isDragging = false, offsetX = 0, offsetY = 0;
header.addEventListener('mousedown', e => {{
  isDragging = true;
  offsetX = e.clientX - win.offsetLeft;
  offsetY = e.clientY - win.offsetTop;
  win.style.zIndex = 999;
}});
document.addEventListener('mousemove', e => {{
  if (!isDragging) return;
  win.style.left = e.clientX - offsetX + 'px';
  win.style.top = e.clientY - offsetY + 'px';
}});
document.addEventListener('mouseup', () => isDragging = false);
</script>
</body>
</html>"""
    from pathlib import Path
    Path(output_path).write_text(full_html, encoding="utf-8")
    print(f"[GUI] Exported {output_path}")


from typing import Dict, List
from jinja2 import Template
from baseline_window_generators import BaselineWindowGeneratorABC

class ObjectWindowGenerator(BaselineWindowGeneratorABC):
    """
    Generates an interactive Object Window.
    Includes:
      - Category tree view (with selectable categories)
      - Search filter for table
      - Sortable / clickable item list
      - Layout switcher
    """

    def render(
        self,
        layout_options: List[str],
        selected_layout: str,
        categories: Dict[str, List[str]],
        selected_category: str,
        items: List[Dict[str, str]],
        filter_text: str = ""
    ) -> str:
        tmpl = Template("""
        <div id="{{ id }}" class="window bg-white border border-gray-300 rounded-2xl shadow-lg"
             style="{{ style }}">
          <div class="drag-handle bg-gray-50 border-b border-gray-200 rounded-t-2xl px-3 py-2 font-semibold text-gray-800">
            {{ title }}
          </div>

          <div class="p-4 text-sm space-y-4">
            <!-- Top Controls -->
            <div class="flex items-center space-x-4">
              <div class="flex items-center space-x-2">
                <label class="text-sm font-medium text-gray-700">Layout</label>
                <select id="layoutSelect" class="border border-gray-300 rounded-md px-2 py-1 text-sm focus:ring focus:ring-blue-300">
                  {% for opt in layout_options %}
                  <option value="{{ opt }}" {% if opt == selected_layout %}selected{% endif %}>{{ opt }}</option>
                  {% endfor %}
                </select>
              </div>

              <div class="flex items-center space-x-2">
                <label class="text-sm font-medium text-gray-700">Filter</label>
                <input id="filterInput" type="text" placeholder="Search..." value="{{ filter_text }}"
                       class="border border-gray-300 rounded-md px-2 py-1 text-sm w-48 focus:ring focus:ring-blue-300" />
              </div>
            </div>

            <!-- Main Split Layout -->
            <div class="grid grid-cols-3 gap-4">
              <!-- Left Sidebar -->
              <div class="col-span-1 border border-gray-300 rounded-md h-[500px] overflow-y-auto bg-gray-50 text-sm">
                <ul id="categoryTree" class="pl-2 py-2 space-y-1 text-gray-800">
                  {% for cat, subcats in categories.items() %}
                    <li class="font-semibold">
                      {% if subcats %}
                        <details {% if selected_category in subcats or selected_category == cat %}open{% endif %}>
                          <summary class="cursor-pointer">{{ cat }}</summary>
                          <ul class="pl-4 py-1 space-y-1 text-gray-700">
                            {% for sub in subcats %}
                              <li data-cat="{{ sub }}" class="cursor-pointer {% if sub == selected_category %}text-blue-600 font-semibold{% endif %}">
                                {{ sub }}
                              </li>
                            {% endfor %}
                          </ul>
                        </details>
                      {% else %}
                        <span data-cat="{{ cat }}" class="cursor-pointer {% if cat == selected_category %}text-blue-600 font-semibold{% endif %}">{{ cat }}</span>
                      {% endif %}
                    </li>
                  {% endfor %}
                </ul>
              </div>

              <!-- Right Table -->
              <div class="col-span-2 border border-gray-300 rounded-md h-[500px] overflow-y-auto text-sm">
                <table id="objectTable" class="w-full border-collapse">
                  <thead class="bg-gray-100 border-b border-gray-200 sticky top-0">
                    <tr>
                      <th class="px-2 py-1 text-left font-medium">Editor ID</th>
                      <th class="px-2 py-1 text-left font-medium">Form ID</th>
                      <th class="px-2 py-1 text-left font-medium">Count</th>
                      <th class="px-2 py-1 text-left font-medium">Users</th>
                      <th class="px-2 py-1 text-left font-medium">Model</th>
                      <th class="px-2 py-1 text-left font-medium">Size</th>
                      <th class="px-2 py-1 text-left font-medium">Name</th>
                    </tr>
                  </thead>
                  <tbody>
                    {% for item in items %}
                    <tr class="hover:bg-gray-50 cursor-pointer">
                      <td class="px-2 py-1 border-b border-gray-100 {% if loop.first %}text-blue-600 font-semibold{% endif %}">
                        {{ item.editor_id }}
                      </td>
                      <td class="px-2 py-1 border-b border-gray-100">{{ item.form_id }}</td>
                      <td class="px-2 py-1 border-b border-gray-100">{{ item.count }}</td>
                      <td class="px-2 py-1 border-b border-gray-100">{{ item.users }}</td>
                      <td class="px-2 py-1 border-b border-gray-100">{{ item.model }}</td>
                      <td class="px-2 py-1 border-b border-gray-100">{{ item.size }}</td>
                      <td class="px-2 py-1 border-b border-gray-100">{{ item.name }}</td>
                    </tr>
                    {% endfor %}
                  </tbody>
                </table>
              </div>
            </div>

            <!-- Footer Buttons -->
            <div class="flex justify-end space-x-3 pt-2">
              <button class="px-4 py-1.5 rounded-md bg-gray-200 hover:bg-gray-300 text-sm font-medium">Cancel</button>
              <button class="px-4 py-1.5 rounded-md bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium">OK</button>
            </div>
          </div>

          <script>
          const filterInput = document.getElementById('filterInput');
          const tableRows = Array.from(document.querySelectorAll('#objectTable tbody tr'));
          filterInput.addEventListener('input', () => {
            const val = filterInput.value.toLowerCase();
            tableRows.forEach(row => {
              const visible = row.textContent.toLowerCase().includes(val);
              row.style.display = visible ? '' : 'none';
            });
          });

          document.querySelectorAll('#categoryTree [data-cat]').forEach(el => {
            el.addEventListener('click', () => {
              document.querySelectorAll('#categoryTree [data-cat]').forEach(e => e.classList.remove('text-blue-600', 'font-semibold'));
              el.classList.add('text-blue-600', 'font-semibold');
              console.log('Category selected:', el.dataset.cat);
            });
          });
          </script>
        </div>
        """)
        return tmpl.render(
            id=self.window_id,
            title=self.title,
            style=self._base_style(),
            layout_options=layout_options,
            selected_layout=selected_layout,
            categories=categories,
            selected_category=selected_category,
            items=items,
            filter_text=filter_text,
        )


# ---------------------------------------------------------------------------
# Example Demo Exporter
# ---------------------------------------------------------------------------

def export_object_window_demo(output_path="object_window_demo.html"):
    gen = ObjectWindowGenerator("objectWindow", "Object Window", position=(80, 80), size=(900, 600))
    html_fragment = gen.render(
        layout_options=["Default", "Compact"],
        selected_layout="Default",
        categories={
            "Actors": [],
            "Audio": [],
            "Character": [],
            "Items": [
                "Ammo", "Armor", "ArmorAddon", "Book",
                "Constructible Object", "Holotape",
                "Ingredient", "Key", "LeveledItem",
                "MiscItem", "Object Mod", "Outfit", "Weapon"
            ],
            "Magic": [],
            "Miscellaneous": [],
            "SpecialEffect": [],
            "WorldData": [],
            "WorldObjects": [],
            "*All": []
        },
        selected_category="Weapon",
        items=[
            {"editor_id": "BaseballBat", "form_id": "0008E736", "count": 51, "users": 10, "model": "Weapons/BaseballBat", "size": 28, "name": "Baseball Bat"},
            {"editor_id": "Knife", "form_id": "000913CA", "count": 51, "users": 9, "model": "Weapons/Knife", "size": 23, "name": "Combat Knife"},
            {"editor_id": "fragGrenade", "form_id": "000EEBED", "count": 46, "users": 46, "model": "Weapons/GrenadeFrag", "size": 30, "name": "Fragmentation Grenade"},
            {"editor_id": "Machete", "form_id": "00033FE0", "count": 34, "users": 8, "model": "Weapons/Machete", "size": 35, "name": "Machete"},
            {"editor_id": "Sledgehammer", "form_id": "00074B9", "count": 33, "users": 6, "model": "Weapons/Sledgehammer", "size": 31, "name": "Sledgehammer"}
        ]
    )

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Object Window Demo</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    .window {{
      position: absolute;
      resize: both;
      overflow: auto;
      min-width: 600px;
      min-height: 400px;
    }}
    .drag-handle {{
      cursor: move;
    }}
  </style>
</head>
<body class="bg-gray-100 h-screen overflow-hidden p-6">
{html_fragment}
<script>
const win = document.getElementById('{gen.window_id}');
const header = win.querySelector('.drag-handle');
let isDragging = false, offsetX = 0, offsetY = 0;
header.addEventListener('mousedown', e => {{
  isDragging = true;
  offsetX = e.clientX - win.offsetLeft;
  offsetY = e.clientY - win.offsetTop;
  win.style.zIndex = 999;
}});
document.addEventListener('mousemove', e => {{
  if (!isDragging) return;
  win.style.left = e.clientX - offsetX + 'px';
  win.style.top = e.clientY - offsetY + 'px';
}});
document.addEventListener('mouseup', () => isDragging = false);
</script>
</body>
</html>"""
    from pathlib import Path
    Path(output_path).write_text(full_html, encoding="utf-8")
    print(f"[GUI] Exported {output_path}")



from jinja2 import Template
from baseline_window_generators import BaselineWindowGeneratorABC


# ---------------------------------------------------------------------------
# SQL Query Forms Window
# ---------------------------------------------------------------------------

class SQLQueryFormsWindowGenerator(BaselineWindowGeneratorABC):
    """
    Generates an interactive SQL Query window with:
      - database & table selectors
      - query editor
      - live result area
    """

    def render(
        self,
        databases=None,
        tables=None,
        selected_db=None,
        selected_table=None,
        default_query="SELECT * FROM users LIMIT 10;",
        results=None,
    ) -> str:
        databases = databases or ["main_database", "analytics_db"]
        tables = tables or ["users", "orders", "events"]
        results = results or []

        tmpl = Template("""
        <div id="{{ id }}" class="window bg-white border border-gray-300 rounded-2xl shadow-lg"
             style="{{ style }}">
          <div class="drag-handle bg-gray-50 border-b border-gray-200 rounded-t-2xl px-3 py-2 font-semibold text-gray-800">
            {{ title }}
          </div>

          <div class="p-4 text-sm space-y-4">
            <!-- Connection Controls -->
            <div class="flex space-x-2">
              <select id="dbSelect" class="border border-gray-300 rounded-md px-2 py-1 text-sm flex-1">
                {% for db in databases %}
                <option value="{{ db }}" {% if db == selected_db %}selected{% endif %}>{{ db }}</option>
                {% endfor %}
              </select>
              <select id="tableSelect" class="border border-gray-300 rounded-md px-2 py-1 text-sm flex-1">
                {% for t in tables %}
                <option value="{{ t }}" {% if t == selected_table %}selected{% endif %}>{{ t }}</option>
                {% endfor %}
              </select>
              <button id="connectBtn" class="px-3 py-1 bg-blue-600 text-white rounded-md hover:bg-blue-700 text-sm">Connect</button>
            </div>

            <!-- Query Input -->
            <div>
              <label class="block font-medium text-gray-700 mb-1">SQL Query</label>
              <textarea id="sqlInput" class="w-full h-32 border border-gray-300 rounded-md px-2 py-1 font-mono text-xs"
                        placeholder="SELECT * FROM users WHERE active = 1;">{{ default_query }}</textarea>
            </div>

            <!-- Action Buttons -->
            <div class="flex justify-end space-x-2">
              <button id="runQuery" class="px-4 py-1.5 bg-blue-600 text-white rounded-md hover:bg-blue-700 text-sm">Run Query</button>
              <button id="clearQuery" class="px-4 py-1.5 bg-gray-200 rounded-md hover:bg-gray-300 text-sm">Clear</button>
            </div>

            <!-- Results -->
            <div class="border-t pt-3">
              <label class="block font-medium text-gray-700 mb-2">Results</label>
              <div id="queryResults" class="border border-gray-200 rounded-md bg-gray-50 h-32 overflow-auto p-2 text-xs font-mono text-gray-700">
                {% if results %}
                  <table class="w-full border-collapse">
                    <thead><tr>{% for col in results[0].keys() %}<th class="border-b text-left pr-2">{{ col }}</th>{% endfor %}</tr></thead>
                    <tbody>
                      {% for row in results %}
                        <tr>{% for val in row.values() %}<td class="pr-2">{{ val }}</td>{% endfor %}</tr>
                      {% endfor %}
                    </tbody>
                  </table>
                {% else %}
                  <span class="text-gray-500 italic">No results yet.</span>
                {% endif %}
              </div>
            </div>
          </div>

          <script>
          document.getElementById('runQuery').addEventListener('click', () => {
            const query = document.getElementById('sqlInput').value.trim();
            const results = document.getElementById('queryResults');
            results.innerHTML = '<span class="text-gray-500 italic">Running query: ' + query + ' ...</span>';
            setTimeout(() => {
              results.innerHTML = '<span class="text-green-700">[Simulated Result]</span><br>Query completed successfully.';
            }, 800);
          });

          document.getElementById('clearQuery').addEventListener('click', () => {
            document.getElementById('sqlInput').value = '';
            document.getElementById('queryResults').innerHTML = '<span class="text-gray-500 italic">Cleared.</span>';
          });
          </script>
        </div>
        """)
        return tmpl.render(
            id=self.window_id,
            title=self.title,
            style=self._base_style(),
            databases=databases,
            tables=tables,
            selected_db=selected_db,
            selected_table=selected_table,
            default_query=default_query,
            results=results,
        )


# ---------------------------------------------------------------------------
# Dynamic Graph Visualization Window
# ---------------------------------------------------------------------------

class GraphVisualizationWindowGenerator(BaselineWindowGeneratorABC):
    """
    Generates a graph visualization window using Canvas API.
    Includes simple node/edge drawing animation.
    """

    def render(self) -> str:
        tmpl = Template("""
        <div id="{{ id }}" class="window bg-white border border-gray-300 rounded-2xl shadow-lg overflow-hidden"
             style="{{ style }}">
          <div class="drag-handle bg-gray-50 border-b border-gray-200 rounded-t-2xl px-3 py-2 font-semibold text-gray-800">
            {{ title }}
          </div>
          <div class="relative w-full h-[calc(100%-40px)]">
            <canvas id="graphCanvas" class="absolute inset-0"></canvas>
          </div>

          <script>
          const canvas = document.getElementById('graphCanvas');
          const ctx = canvas.getContext('2d');
          function resize() {{
            canvas.width = canvas.clientWidth;
            canvas.height = canvas.clientHeight;
          }}
          window.addEventListener('resize', resize);
          resize();

          const nodes = Array.from({{length: 10}}, (_, i) => ({
            x: Math.random() * canvas.width,
            y: Math.random() * canvas.height,
            vx: (Math.random() - 0.5) * 2,
            vy: (Math.random() - 0.5) * 2
          }));

          function render() {{
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            ctx.strokeStyle = 'rgba(100,100,255,0.3)';
            ctx.lineWidth = 1;
            for (let i=0;i<nodes.length;i++) {{
              for (let j=i+1;j<nodes.length;j++) {{
                const dx = nodes[i].x - nodes[j].x;
                const dy = nodes[i].y - nodes[j].y;
                const dist = Math.sqrt(dx*dx + dy*dy);
                if (dist < 150) {{
                  ctx.beginPath();
                  ctx.moveTo(nodes[i].x, nodes[i].y);
                  ctx.lineTo(nodes[j].x, nodes[j].y);
                  ctx.stroke();
                }}
              }}
            }}
            ctx.fillStyle = '#2563eb';
            for (const n of nodes) {{
              ctx.beginPath();
              ctx.arc(n.x, n.y, 6, 0, 2*Math.PI);
              ctx.fill();
              n.x += n.vx; n.y += n.vy;
              if (n.x < 0 || n.x > canvas.width) n.vx *= -1;
              if (n.y < 0 || n.y > canvas.height) n.vy *= -1;
            }}
            requestAnimationFrame(render);
          }}
          render();
          </script>
        </div>
        """)
        return tmpl.render(id=self.window_id, title=self.title, style=self._base_style())


# ---------------------------------------------------------------------------
# Render Window (Three.js)
# ---------------------------------------------------------------------------

class RenderWindowGenerator(BaselineWindowGeneratorABC):
    """
    Generates a 3D render window with Three.js setup.
    Includes orbit controls and rotating cube demo.
    """

    def render(self) -> str:
        tmpl = Template("""
        <div id="{{ id }}" class="window bg-white border border-gray-300 rounded-2xl shadow-lg overflow-hidden"
             style="{{ style }}">
          <div class="drag-handle bg-gray-50 border-b border-gray-200 rounded-t-2xl px-3 py-2 font-semibold text-gray-800">
            {{ title }}
          </div>
          <div class="relative w-full h-[calc(100%-40px)]">
            <canvas id="threeCanvas" class="absolute inset-0"></canvas>
          </div>

          <script src="https://unpkg.com/three@0.165.0/build/three.min.js"></script>
          <script src="https://unpkg.com/three@0.165.0/examples/js/controls/OrbitControls.js"></script>
          <script>
          const canvas = document.getElementById('threeCanvas');
          const renderer = new THREE.WebGLRenderer({canvas, antialias: true});
          const scene = new THREE.Scene();
          const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 1000);
          const controls = new THREE.OrbitControls(camera, renderer.domElement);
          camera.position.set(3, 3, 3);
          scene.add(new THREE.AmbientLight(0xffffff, 0.5));
          const light = new THREE.DirectionalLight(0xffffff, 0.8);
          light.position.set(5, 10, 7.5);
          scene.add(light);

          const cube = new THREE.Mesh(
            new THREE.BoxGeometry(1, 1, 1),
            new THREE.MeshStandardMaterial({color: 0x007bff})
          );
          scene.add(cube);

          function resizeRenderer() {{
            const {clientWidth, clientHeight} = canvas;
            if (canvas.width !== clientWidth || canvas.height !== clientHeight) {{
              renderer.setSize(clientWidth, clientHeight, false);
              camera.aspect = clientWidth / clientHeight;
              camera.updateProjectionMatrix();
            }}
          }}

          function animate() {{
            resizeRenderer();
            cube.rotation.y += 0.01;
            controls.update();
            renderer.render(scene, camera);
            requestAnimationFrame(animate);
          }}
          animate();
          </script>
        </div>
        """)
        return tmpl.render(id=self.window_id, title=self.title, style=self._base_style())


