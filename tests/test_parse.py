"""Uji parser Markdown, normalizer produksi, dan parser JSON dual-table (Joint Strip & Mesin MILL)."""
import json

from app.parse import (
    build_dual_result,
    build_result,
    clean_cell,
    combine_page_tables,
    norm_coil_pisau,
    norm_date,
    norm_date_mill,
    norm_decimal,
    norm_dimension,
    norm_machine,
    norm_number_only,
    norm_shift,
    norm_time,
    parse_markdown_tables,
    split_case_core_holder,
)
from app.prompts import JOINT_HEADERS, MILL_HEADERS


def test_clean_cell_collapses_tabs_and_newlines():
    assert clean_cell("  a\tb\nc\r\n ") == "a b c"
    assert clean_cell(None) == ""


def test_parse_markdown_tables_keeps_empty_cells_and_skips_separator():
    text = (
        "Judul\n"
        "| No | Nama | Nilai |\n"
        "|---|---|---|\n"
        "| 1 | | 1.500.000 |\n"
        "| 2 | Budi | [TIDAK_TERBACA] |\n"
    )
    assert parse_markdown_tables(text) == [
        [
            ["No", "Nama", "Nilai"],
            ["1", "", "1.500.000"],
            ["2", "Budi", "[TIDAK_TERBACA]"],
        ]
    ]


def test_combine_page_tables_drops_repeated_header_and_pads():
    p1 = [[["No", "Nama", "Nilai"], ["1", "A", "10"]]]
    p3 = [[["No", "Nama", "Nilai"], ["2", "B"]]]
    rows, has_header = combine_page_tables([p1, [], p3])
    assert has_header is True
    assert rows == [["No", "Nama", "Nilai"], ["1", "A", "10"], ["2", "B", ""]]
    assert combine_page_tables([[], []]) == ([], False)


def test_build_result_adds_page_markers_for_multipage():
    res = build_result(
        [
            "| A | B |\n|---|---|\n| 1 | x |",
            "| A | B |\n|---|---|\n| 2 | y |",
        ],
        failed_pages=[3],
    )
    assert res["page_count"] == 2
    assert res["failed_pages"] == [3]
    assert res["has_header_row"] is True
    assert res["table_rows"] == [["A", "B"], ["1", "x"], ["2", "y"]]
    assert "=== HALAMAN 1 ===" in res["full_text"]
    assert "=== HALAMAN 2 ===" in res["full_text"]


def test_normalizers_match_production_rules():
    assert norm_machine("MILL 509") == "K9"
    assert norm_machine("Mill 501") == "K1"
    assert norm_machine("M4") == "K4"
    assert norm_machine("04") == "K4"
    assert norm_shift("I") == "1"
    assert norm_shift("II") == "2"
    assert norm_shift("III") == "3"
    assert norm_shift("Shift 2") == "2"

    assert norm_date("21-10-2026") == "21/10/2026"
    assert norm_date("5/3/26") == "05/03/2026"
    assert norm_date_mill("21-10-2026") == "21-Okt"
    assert norm_date_mill("2026-08-10") == "10-Agu"
    assert norm_date_mill("10 agt") == "10-Agu"
    assert norm_date_mill("5 may") == "05-Mei"

    assert norm_coil_pisau("5240025 I 04") == "5240025I04"
    assert norm_coil_pisau("5240025-I04") == "5240025I04"
    assert norm_coil_pisau("201283E16") == "201283E 16"
    assert norm_coil_pisau("201283-E-16") == "201283E 16"

    assert norm_decimal("3.96 mm") == "3,96"
    assert norm_decimal("12.5 L/mnt") == "12,5"
    assert norm_decimal("45%") == "45"
    assert norm_number_only("70/35") == "70"
    assert norm_number_only("12.5 L/mnt") == "12,5"
    assert norm_time("12:50") == "12.50"
    assert norm_time("8.5") == "08.05"


def test_dimension_and_split_case_core_holder():
    assert norm_dimension("Ø275×125*250 mm") == "275 x 125 x 250"
    assert split_case_core_holder("IMP 275 x 125 x 250", "23X200", "") == ("275 x 125 x 250", "23 x 200", "")
    assert split_case_core_holder("IMP 34", "23 x 200", "") == ("34", "23 x 200", "")
    assert split_case_core_holder("IMP 34", "ME 3", "") == ("IMP 34", "", "ME 3")
    assert split_case_core_holder("IMP 34; ME 3", "", "") == ("IMP 34", "", "ME 3")
    assert split_case_core_holder("IMP 34", "", "ME 3 / 275 x 125 x 250") == ("34", "", "275 x 125 x 250")
    assert split_case_core_holder("B/P 14", "", "ME 14") == ("B/P 14", "", "ME 14")


def test_build_dual_result_enforces_rules_propagation_and_reconciliation():
    payload = {
        "jointstrip": [
            {
                "mesin": "MILL 509",
                "shift": "I",
                "tanggal": "21-10-2026",
                "asal_coil": "Krakatau Posco",
                "no_coil_pisau": "5240025 I 04",
                "tebal_pisau": "3.96",
                "ampere": "245",
                "speed": "490",
                "jenis_bahan": "",
                "posisi_strip": "--",
                "nama_operator": "Wiwit",
            },
            {
                "mesin": "",
                "shift": "",
                "tanggal": "",
                "asal_coil": '"',
                "no_coil_pisau": "201283E16",
                "tebal_pisau": "3,96",
                "ampere": "",
                "speed": "sda",
                "jenis_bahan": "",
                "posisi_strip": "",
                "nama_operator": "Budi",
            },
        ],
        "mesin_mill": [
            {
                "tanggal": "21-10-2026",
                "shift": "I",
                "pa": "Wiwit",
                "mesin": "509",
                "od_mm": "60.3",
                "t_mm": "3.96",
                "panjang_mm": "6000",
                "customer": "STOCK",
                "impeder_case_mm": "IMP 34",
                "core_mm": "ME 3",
                "holder_remove": "",
                "id_work_coil_mm": "70/35",
                "radius_pahat_luas": "35",
                "tipe": "HITACHI",
                "spec_material": "API 5L L245M PSL 2",
                "jam_cek": "12:50",
                "p_current_pct": "32%",
                "e_phase_voltase": "45%",
                "speed_mill": "11.2",
                "hasil_uji_pipa": "",
                "impeder_waterflow": "12.5 L/mnt",
                "temperature_sigma": "1315",
            },
            {
                "jam_cek": "14:00",
                "p_current_pct": "33",
                "e_phase_voltase": "46",
                "speed_mill": "11.3",
                "impeder_waterflow": "12 L/min",
                "temperature_sigma": "1300",
            },
        ],
        "notes": "Halaman 2 dan 4 terbaca jelas",
    }
    raw = "<think>cek</think>\n```json\n" + json.dumps(payload) + "\n```"
    result, warnings = build_dual_result(raw, page_count=5)

    assert warnings == []
    assert result["has_header_row"] is False
    assert result["page_count"] == 5
    joint = result["tables"]["jointstrip"]
    mill = result["tables"]["mesin_mill"]
    assert len(joint) == 2 and all(len(r) == len(JOINT_HEADERS) for r in joint)
    assert len(mill) == 2 and all(len(r) == len(MILL_HEADERS) for r in mill)

    assert joint[0] == [
        "K9", "1", "21/10/2026", "Krakatau Posco", "5240025I04",
        "3,96", "245", "490", "API 5L L245M PSL 2", "TEMPEL", "",
    ]
    # ampere kosong tidak di-copy dari atas; speed pakai ditto; posisi_strip & nama_operator dikunci
    assert joint[1][3] == "Krakatau Posco"
    assert joint[1][4] == "201283E 16"
    assert joint[1][6] == ""
    assert joint[1][7] == "490"
    assert joint[1][8] == "API 5L L245M PSL 2"
    assert joint[1][9] == "TEMPEL"
    assert joint[1][10] == ""

    assert mill[0][0] == "21-Okt"
    assert mill[0][2] == ""
    assert mill[0][8:12] == ["IMP 34", "", "ME 3", "70"]
    assert mill[0][15] == "12.50"
    assert mill[0][19] == "OK"
    assert mill[0][20] == "12,5"
    # Propagasi header & pasangan (core, holder) ke baris kedua sebelum split IMP/ME
    assert mill[1][0] == "21-Okt"
    assert mill[1][5] == "3,96"
    assert mill[1][8:12] == ["IMP 34", "", "ME 3", "70"]
    assert mill[1][15] == "14.00"
    assert mill[1][19] == "OK"
    assert mill[1][20] == "12"
    assert "Halaman 2 dan 4" in result["full_text"]


def test_build_dual_result_warnings_k3_mismatch_and_invalid_json():
    payload = {
        "jointstrip": [
            {"mesin": "503", "shift": "1", "tanggal": "21/10/2026", "tebal_pisau": "39.6", "jenis_bahan": "SS400"}
        ],
        "mesin_mill": [
            {"mesin": "K3", "shift": "1", "tanggal": "21-Okt", "t_mm": "3.96", "spec_material": "API 5L"}
        ],
    }
    _, warnings = build_dual_result(json.dumps(payload), page_count=2)
    assert any("K3" in w for w in warnings)
    assert any(">= 10" in w for w in warnings)
    assert any("jenis bahan" in w for w in warnings)
    assert any("tebal pisau" in w for w in warnings)

    res_empty, warn_empty = build_dual_result("bukan json valid", page_count=1)
    assert res_empty["tables"] == {"jointstrip": [], "mesin_mill": []}
    assert warn_empty and "Tidak ada baris" in warn_empty[0]
    assert "bukan json valid" in res_empty["full_text"]
