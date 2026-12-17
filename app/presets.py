"""Registry preset OCR yang sinkron dengan prompts.py & parse.py (2 tabel: Joint Strip & Mesin MILL)."""
from dataclasses import dataclass, field

from .prompts import JOINT_HEADERS, MILL_HEADERS, PRESET_LABELS

DUAL_PRESET_SYSTEM = (
    "Kamu adalah mesin ekstraksi data manufaktur presisi tinggi untuk laporan produksi pipa "
    "(tulisan tangan dan cetakan formulir). Baca seluruh halaman secara serentak dan kembalikan "
    "HANYA objek JSON valid sesuai skema yang diminta tanpa teks pembuka, penutup, atau markdown."
)

PRESET_ALIASES = {
    "sambung_strip_k1_k9": "joint_strip_mesin_mill",
}


@dataclass(frozen=True)
class PresetSpec:
    id: str
    label: str
    description: str
    ready: bool
    dual_table: bool = False
    columns: list[str] = field(default_factory=list)
    mill_columns: list[str] = field(default_factory=list)
    system_prompt: str = ""


PRESETS: dict[str, PresetSpec] = {
    "joint_strip_mesin_mill": PresetSpec(
        id="joint_strip_mesin_mill",
        label=PRESET_LABELS["joint_strip_mesin_mill"],
        description="Ekstrak 2 tabel sekaligus: Joint Strip (11 kolom) dan Mesin MILL (22 kolom) lintas halaman.",
        ready=True,
        dual_table=True,
        columns=list(JOINT_HEADERS),
        mill_columns=list(MILL_HEADERS),
        system_prompt=DUAL_PRESET_SYSTEM,
    ),
    "slitter": PresetSpec(
        id="slitter",
        label="Slitter",
        description="Slot preset Slitter (belum aktif, menunggu pemetaan kolom).",
        ready=False,
    ),
    "general": PresetSpec(
        id="general",
        label=PRESET_LABELS["general"],
        description="Salin seluruh teks dan tabel markdown apa adanya tanpa template khusus.",
        ready=True,
    ),
}


def get_preset(preset_id: str) -> PresetSpec | None:
    key = (preset_id or "").strip().lower()
    key = PRESET_ALIASES.get(key, key)
    return PRESETS.get(key)


def list_presets() -> list[dict]:
    return [
        {
            "id": p.id,
            "label": p.label,
            "description": p.description,
            "ready": p.ready,
            "dual_table": p.dual_table,
            "columns": p.columns,
            "mill_columns": p.mill_columns,
        }
        for p in PRESETS.values()
    ]
