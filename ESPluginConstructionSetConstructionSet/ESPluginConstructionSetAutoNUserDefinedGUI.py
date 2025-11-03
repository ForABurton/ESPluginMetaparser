"""
ESPluginConstructionSetAutoNUserDefinedGUI.py
---------------------------------------------

Dynamic schema-aware GUI synthesis and runtime user-defined GUI management.

Provides:
 - Schema-driven HTML generation using Tailwind templates
 - User-defined override registration (custom GUI templates)
 - Two-way data binding between GUI and record data
 - Validation against schema field types
 - Async dropdown (formid) population via SQL endpoints
 - Baseline GUI synthesis for any record type
"""

import uuid, json, inspect
from typing import Any, Callable, Dict, List, Optional
from jinja2 import Template

# ─────────────────────────────────────────────
# Registries
# ─────────────────────────────────────────────

class GUIRegistry:
    """Central registry for auto-generated and user-defined GUIs."""
    def __init__(self):
        self.schemas: Dict[str, dict] = {}
        self.templates: Dict[str, str] = {}   # record_type -> custom Jinja template
        self.generators: Dict[str, Callable] = {}  # record_type -> callable builder
        self.windows: Dict[str, dict] = {}    # window_id -> {schema, html, data}

    def register_schema(self, name: str, schema: dict):
        self.schemas[name] = schema

    def register_template(self, record_type: str, template_html: str):
        """Register a custom HTML template override."""
        self.templates[record_type] = template_html

    def register_generator(self, record_type: str, func: Callable):
        """Register a Python-based generator override."""
        self.generators[record_type] = func

    def synthesize_window(self, record_type: str, record_data: dict):
        """Create GUI window for a record type."""
        schema = self.schemas.get(record_type)
        if not schema:
            raise KeyError(f"No schema registered for '{record_type}'")

        if record_type in self.templates:
            html = self._render_custom_template(record_type, record_data)
        elif record_type in self.generators:
            html = self.generators[record_type](record_data, schema)
        else:
            html = SchemaGUIBuilder(schema).render(record_data)

        wid = f"{record_type}_{uuid.uuid4().hex[:6]}"
        self.windows[wid] = {"record_type": record_type, "html": html, "data": record_data}
        return wid, html

    def _render_custom_template(self, record_type, record_data):
        tmpl = Template(self.templates[record_type])
        return tmpl.render(record=record_data, record_type=record_type)

# ─────────────────────────────────────────────
# Schema → GUI synthesis engine
# ─────────────────────────────────────────────

class SchemaGUIBuilder:
    """Default auto-generator that converts schema definitions into editable HTML."""
    def __init__(self, schema: dict):
        self.schema = schema

    def render(self, record: dict) -> str:
        """Render an entire record as a Tailwind-based form."""
        tmpl = Template(BASE_GUI_TEMPLATE)
        fields_html = "\n".join([
            self._render_field(fname, fdef, record.get(fname))
            for fname, fdef in self.schema["fields"].items()
        ])
        return tmpl.render(
            title=self.schema.get("record", "Record"),
            fields_html=fields_html,
            record=json.dumps(record)
        )

    def _render_field(self, name: str, fdef: dict, value: Any) -> str:
        ftype = fdef.get("type")
        desc = fdef.get("desc", name)
        val = "" if value is None else value

        # Basic type mapping
        if ftype in ("zstring", "string", "str"):
            return FIELD_TEMPLATES["text"].format(label=desc, name=name, value=val)
        elif ftype in ("uint32", "int32", "float", "float32", "int", "number"):
            return FIELD_TEMPLATES["number"].format(label=desc, name=name, value=val)
        elif ftype in ("bool", "boolean", "flag"):
            checked = "checked" if val else ""
            return FIELD_TEMPLATES["checkbox"].format(label=desc, name=name, checked=checked)
        elif ftype.endswith("[]"):
            return FIELD_TEMPLATES["array"].format(label=desc, name=name)
        elif ftype == "formid":
            # These get async-populated from the backend
            return FIELD_TEMPLATES["formid"].format(label=desc, name=name)
        elif ftype == "construct":
            return f'<fieldset class="border p-2 rounded-md"><legend>{desc}</legend><pre class="text-xs">{val}</pre></fieldset>'
        else:
            return f'<!-- Unknown field type {ftype} ({name}) -->'

# ─────────────────────────────────────────────
# Validation
# ─────────────────────────────────────────────

class GUIValidator:
    """Schema-based validation of edited record data."""
    def __init__(self, schema: dict):
        self.schema = schema

    def validate(self, record: dict) -> List[str]:
        errors = []
        for name, fdef in self.schema["fields"].items():
            val = record.get(name)
            ftype = fdef.get("type")
            if fdef.get("cardinality") == "+" and val in (None, "", []):
                errors.append(f"{name} is required.")
            if ftype in ("int", "int32", "uint32") and not isinstance(val, int):
                errors.append(f"{name} must be integer.")
            if ftype.startswith("float") and not isinstance(val, (float, int)):
                errors.append(f"{name} must be float.")
        return errors

# ─────────────────────────────────────────────
# Templates
# ─────────────────────────────────────────────

BASE_GUI_TEMPLATE = """
<div class="mx-auto bg-white shadow-lg rounded-2xl p-6 space-y-4 border border-gray-200 w-[520px]">
  <h2 class="text-lg font-semibold text-gray-800">{{ title }}</h2>
  <form class="space-y-3" data-record='{{ record|safe }}'>
    {{ fields_html | safe }}
    <div class="flex justify-end space-x-3 pt-4 border-t">
      <button type="button" class="px-4 py-1.5 rounded-md bg-gray-200 hover:bg-gray-300 text-sm font-medium">Cancel</button>
      <button type="submit" class="px-4 py-1.5 rounded-md bg-blue-600 text-white hover:bg-blue-700 text-sm font-medium">OK</button>
    </div>
  </form>
</div>

<script>
document.querySelectorAll('select[data-formid-source]').forEach(sel => {
  const targetType = sel.dataset.sourceType;
  fetch(`/records/formids/${targetType}`)
    .then(r => r.json())
    .then(opts => {
      sel.innerHTML = opts.map(o => `<option value="${o.value}">${o.label}</option>`).join('');
    });
});
</script>
"""

FIELD_TEMPLATES = {
    "text": """
    <div>
      <label class="block text-sm font-medium text-gray-700">{label}</label>
      <input name="{name}" type="text" value="{value}" class="w-full border border-gray-300 rounded-md px-2 py-1 text-sm" />
    </div>
    """,
    "number": """
    <div>
      <label class="block text-sm font-medium text-gray-700">{label}</label>
      <input name="{name}" type="number" value="{value}" step="any" class="w-full border border-gray-300 rounded-md px-2 py-1 text-sm" />
    </div>
    """,
    "checkbox": """
    <label class="flex items-center space-x-2 text-sm text-gray-700">
      <input type="checkbox" name="{name}" {checked} />
      <span>{label}</span>
    </label>
    """,
    "formid": """
    <div>
      <label class="block text-sm font-medium text-gray-700">{label}</label>
      <select name="{name}" data-formid-source data-source-type="Generic"
        class="w-full border border-gray-300 rounded-md px-2 py-1 text-sm">
        <option>Loading...</option>
      </select>
    </div>
    """,
    "array": """
    <fieldset class="border p-2 rounded-md space-y-1">
      <legend class="text-sm font-semibold text-gray-800">{label}</legend>
      <textarea name="{name}" class="w-full border border-gray-300 rounded-md px-2 py-1 text-xs"
        placeholder="Enter values separated by commas"></textarea>
    </fieldset>
    """
}

# ─────────────────────────────────────────────
# User-Defined Extensibility Hooks
# ─────────────────────────────────────────────

def register_user_gui(record_type: str, template: Optional[str] = None, generator: Optional[Callable] = None):
    """Convenience API for plugin authors to inject GUI overrides."""
    def decorator(func=None):
        if generator and func:
            raise ValueError("Specify either generator or decorator, not both.")
        target = generator or func
        GUI_GLOBAL_REGISTRY.register_generator(record_type, target)
        if template:
            GUI_GLOBAL_REGISTRY.register_template(record_type, template)
        return target
    return decorator

# Global instance
GUI_GLOBAL_REGISTRY = GUIRegistry()

