import io, os, struct, zlib, json
from pathlib import Path
from typing import Dict, List, Tuple, Union, Callable, Any
from ESPluginConstructionSetConstructionSetConstruction import NIFRenderPipeline


# ============================================================
# BSA Archive Reader
# ============================================================

class BSAArchiveIO:
    HEADER_STRUCT = struct.Struct("<4sIIIIIIIIIHH")
    FOLDER_RECORD_STRUCT = struct.Struct("<QII")
    FILE_RECORD_STRUCT = struct.Struct("<QII")

    def __init__(self, path: Union[str, Path]):
        self.path = Path(path)
        self.version = None
        self.flags = None
        self.folder_count = 0
        self.file_count = 0
        self.file_flags = 0
        self.endian = "<"
        self.folders: Dict[str, Dict[str, dict]] = {}
        self.file_index: Dict[str, Tuple[int, int, bool]] = {}
        self._data: bytes = b""
        self._stream = None
        self._parse_archive()

    def _parse_archive(self):
        with open(self.path, "rb") as f:
            self._data = f.read()

        stream = io.BytesIO(self._data)
        self._stream = stream
        header_data = stream.read(self.HEADER_STRUCT.size)
        header = self.HEADER_STRUCT.unpack(header_data)
        file_id = header[0]
        if file_id != b"BSA\x00":
            raise ValueError(f"{self.path} is not a valid BSA archive")

        (
            _id,
            version,
            offset,
            flags,
            folder_count,
            file_count,
            total_folder_name_length,
            total_file_name_length,
            file_flags,
            _pad1,
            _pad2,
        ) = header

        self.version = version
        self.flags = flags
        self.folder_count = folder_count
        self.file_count = file_count
        self.file_flags = file_flags
        self.endian = ">" if (flags & 0x40) else "<"
        self._parse_folders(stream, total_file_name_length)

    def _parse_folders(self, stream: io.BytesIO, total_file_name_length: int):
        folders = []
        for _ in range(self.folder_count):
            rec = stream.read(self.FOLDER_RECORD_STRUCT.size)
            name_hash, file_count, offset = struct.unpack(self.endian + "QII", rec)
            folders.append((name_hash, file_count, offset))

        folder_names = []
        if self.flags & 0x1:
            for _ in range(self.folder_count):
                name = self._read_bzstring(stream)
                folder_names.append(name)
        else:
            folder_names = [f"folder_{i}" for i in range(self.folder_count)]

        for i, (name_hash, fcount, offset) in enumerate(folders):
            folder_name = folder_names[i]
            self.folders[folder_name] = {}
            stream.seek(offset)
            for _ in range(fcount):
                file_hash, size, foffset = struct.unpack(self.endian + "QII", stream.read(self.FILE_RECORD_STRUCT.size))
                compressed = bool(size & 0x40000000)
                size &= 0x3FFFFFFF
                self.folders[folder_name][foffset] = {
                    "size": size,
                    "compressed": compressed,
                    "folder": folder_name,
                }
                self.file_index[f"{folder_name}/{foffset:08X}"] = (foffset, size, compressed)

    def extract(self, offset: int, size: int, compressed: bool) -> bytes:
        self._stream.seek(offset)
        blob = self._stream.read(size)
        if compressed:
            return zlib.decompress(blob)
        return blob

    def get(self, relpath: str) -> bytes:
        rec = self.file_index.get(relpath)
        if not rec:
            raise KeyError(f"File not found: {relpath}")
        offset, size, compressed = rec
        return self.extract(offset, size, compressed)

    def _read_bzstring(self, stream: io.BytesIO) -> str:
        length = struct.unpack("<B", stream.read(1))[0]
        data = stream.read(length)
        return data.decode("utf-8", errors="ignore").rstrip("\x00")

    def list_files(self) -> List[str]:
        out = []
        for folder, files in self.folders.items():
            for off in files:
                out.append(f"{folder}/{off:08X}")
        return out

    def info(self) -> dict:
        return {
            "path": str(self.path),
            "version": self.version,
            "flags": hex(self.flags),
            "folders": len(self.folders),
            "files": self.file_count,
        }


# ============================================================
# Transform Registry
# ============================================================

class TransformRegistry:
    """
    Registry for NIF → intermediate → GLTF transform steps.
    Allows registration of named callable transforms.
    Each transform must accept and return a dictionary.
    """

    def __init__(self):
        self.transforms: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {}

    def register(self, name: str, func: Callable[[Dict[str, Any]], Dict[str, Any]]):
        print(f"[TransformRegistry] Registered transform '{name}'")
        self.transforms[name] = func

    def list(self) -> List[str]:
        return list(self.transforms.keys())

    def apply_all(self, nif_data: dict, context: dict = None) -> dict:
        result = dict(nif_data)
        for name, func in self.transforms.items():
            try:
                result = func(result, context or {})
            except Exception as e:
                print(f"[TransformRegistry] Transform '{name}' failed: {e}")
        return result


# ============================================================
# NIF Decoder and GLTF Conversion
# ============================================================

class NIFDecoder:
    def __init__(self, transform_registry: TransformRegistry = None):
        self.transform_registry = transform_registry or TransformRegistry()

    def parse(self, data: bytes):
        # Minimal stub parser
        nif_data = {"version": "20.2.0.7", "nodes": [], "geometry": []}
        if self.transform_registry:
            nif_data = self.transform_registry.apply_all(nif_data)
        return nif_data

    def to_gltf(self, nif_data: dict, lossy=True):
        gltf_stub = {"asset": {"version": "2.0"},
                     "nodes": [{"name": "root", "translation": [0, 0, 0]}]}
        if lossy:
            gltf_stub["metadata"] = {"note": "Lossy conversion for viewport render"}
        if self.transform_registry:
            gltf_stub = self.transform_registry.apply_all(gltf_stub, context={"stage": "gltf"})
        return gltf_stub


# ============================================================
# NIF Asset Pipeline
# ============================================================

class NIFAssetPipeline:
    def __init__(self):
        self.archives: List[BSAArchiveIO] = []
        self.transforms = TransformRegistry()
        self.decoder = NIFDecoder(self.transforms)
        self.render_cache = {}

    def mount_bsas(self, bsa_paths):
        for p in bsa_paths:
            archive = BSAArchiveIO(p)
            self.archives.append(archive)
            print(f"[NIFPipeline] Mounted {p} ({archive.file_count} files)")

    def get_file(self, relpath: str) -> bytes:
        for archive in self.archives:
            try:
                return archive.get(relpath)
            except KeyError:
                continue
        raise FileNotFoundError(relpath)

    async def load_and_render(self, relpath_or_formid):
        if relpath_or_formid in self.render_cache:
            return self.render_cache[relpath_or_formid]

        # Load and decode
        for archive in self.archives:
            try:
                nif_bytes = archive.get(relpath_or_formid)
                break
            except KeyError:
                continue
        else:
            raise FileNotFoundError(relpath_or_formid)

        nif_data = self.decoder.parse(nif_bytes)
        gltf = self.decoder.to_gltf(nif_data, lossy=True)
        self.render_cache[relpath_or_formid] = gltf
        return gltf


# ============================================================
# Example Custom Transforms
# ============================================================

def transform_simplify_geometry(data: dict, context: dict):
    """Example transform: simplify geometry for viewport."""
    data["metadata"] = data.get("metadata", {})
    data["metadata"]["simplified"] = True
    return data

def transform_add_bounds(data: dict, context: dict):
    """Example transform: add dummy bounding box."""
    data["bounds"] = {"min": [0, 0, 0], "max": [1, 1, 1]}
    return data


# ============================================================
# Example registration
# ============================================================

if __name__ == "__main__":
    pipe = NIFAssetPipeline()
    pipe.transforms.register("simplify", transform_simplify_geometry)
    pipe.transforms.register("bounds", transform_add_bounds)
    # Example of dynamic plugin registration:
    # pipe.mount_bsas(["Skyrim - Meshes.bsa"])
    fake_nif = b"\x00\x01\x02"
    out = pipe.decoder.to_gltf(pipe.decoder.parse(fake_nif))
    print(json.dumps(out, indent=2))

