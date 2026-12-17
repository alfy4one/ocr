from app.parse import clean_text, extract_rows, merge_tables, to_tsv


def test_rows_keep_empty_cells_and_skip_separator():
    text = "Judul\n| No | Nama | Nilai |\n|---|---|---|\n| 1 | | 1.500.000 |\n| 2 | Budi | [TIDAK_TERBACA] |"
    rows = extract_rows(text)
    assert rows == [["No", "Nama", "Nilai"], ["1", "", "1.500.000"], ["2", "Budi", "[TIDAK_TERBACA]"]]


def test_escaped_pipe_and_fences():
    assert clean_text("```text\nabc\n```") == "abc"
    assert extract_rows(r"| a\|b | c |") == [["a|b", "c"]]


def test_merge_drops_repeated_header_and_pads():
    p1 = [["No", "Nama", "Nilai"], ["1", "A", "10"]]
    p2 = [["No", "Nama", "Nilai"], ["2", "B"]]
    assert merge_tables([p1, [], p2]) == [["No", "Nama", "Nilai"], ["1", "A", "10"], ["2", "B", ""]]


def test_tsv_cleans_tabs_and_newlines_in_cells():
    assert to_tsv([["a\tb", "c\nd", ""], ["1", "2", "3"]]) == "a b\tc d\t\n1\t2\t3"
