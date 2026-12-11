from build_manifest import build_entries, normalize_magazine


def test_normalize_country_and_spacing():
    assert normalize_magazine("T3 Magazine - October 2016  UK") == "T3 - October 2016 (UK)"


def test_normalize_chip_casing():
    assert normalize_magazine("Chip - August 2016  MY") == "CHIP - August 2016 (MY)"


def test_normalize_issue_number():
    assert normalize_magazine("3D Artist 97 - 2016  UK") == "3D Artist - Issue 97 (2016, UK)"


def test_normalize_date_order():
    assert normalize_magazine("Computeractive - August 31, 2016  UK") == "Computeractive - 31 August 2016 (UK)"


def test_build_entries_routes_by_ext(tmp_path):
    inv = [
        {"path": "x/T3 - September 2016  UK.pdf", "ext": ".pdf", "error": ""},
        {"path": "y/book.epub", "ext": ".epub", "error": ""},
    ]
    entries = build_entries(inv)
    assert entries[0]["dst"] == "Magazines/T3 - September 2016 (UK).pdf"
    assert entries[0]["type"] == "magazine"
    assert entries[1]["dst"] == "Books/book.epub"
