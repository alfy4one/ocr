"""Registry preset ekstraksi terstruktur berbasis prompts.py dan parse.py."""
from dataclasses import dataclass
from typing import Callable

from .parse import build_dual_result
from .prompts import JOINT_HEADERS, MILL_HEADERS, PRESET_LABELS, normalize_preset, preset_batch_prompt


@dataclass(frozen=True)
class PresetSpec:
    id: str
    label: str
    description: str
    ready: bool
    columns: list[str]
    headers: dict[str, list[str]] | None = None
    user_prompt_fn: Callable[[int], str] | None = None
    parse_fn: Callable[[str, int], tuple[dict, list[str]]] | None = None


def _dual_user_prompt(total_pages: int) -> str:
    return preset_batch_prompt("joint_strip_mesin_mill", total_pages)


DUAL_PRESET = PresetSpec(
    id="joint_strip_mesin_mill",
    label=PRESET_LABELS["joint_strip_mesin_mill"],
    description="Ekstrak 2 tabel sekaligus: Joint Strip (11 kolom) dan Mesin MILL (22 kolom) lintas halaman.",
    ready=True,
    columns=list(JOINT_HEADERS),
    headers={"jointstrip": list(JOINT_HEADERS), "mesin_mill": list(MILL_HEADERS)},
    user_prompt_fn=_dual_user_prompt,
    parse_fn=build_dual_result,
)

PRESETS: dict[str, PresetSpec] = {
    "general": PresetSpec(
        id="general",
        label=PRESET_LABELS["general"],
        description="Salin seluruh teks dan tabel markdown apa adanya tanpa template khusus.",
        ready=True,
        columns=[],
    ),
    "joint_strip_mesin_mill": DUAL_PRESET,
    "produksi_k1_k9": PresetSpec(
        id="produksi_k1_k9",
        label="Dept. Tubing — Laporan Produksi (Mill K1–K9)",
        description="Slot preset Laporan Produksi Mill 501–509 (belum aktif, menunggu pemetaan kolom).",
        ready=False,
        columns=[],
    ),
    "slitter_501_502": PresetSpec(
        id="slitter_501_502",
        label="Dept. Tubing — Slitter 501 & 502",
        description="Slot preset Mesin Slitter 501 & 502 (belum aktif, menunggu pemetaan kolom).",
        ready=False,
        columns=[],
    ),
}


def get_preset(preset_id: str) -> PresetSpec | None:
    if preset_id in PRESETS:
        return PRESETS[preset_id]
    if normalize_preset(preset_id) == "joint_strip_mesin_mill":
        return DUAL_PRESET
    return None


def list_presets() -> list[dict]:
    return [
        {
            "id": p.id,
            "label": p.label,
            "description": p.description,
            "ready": p.ready,
            "columns": p.columns,
            **({"headers": p.headers} if p.headers else {}),
        }
        for p in PRESETS.values()
    ]