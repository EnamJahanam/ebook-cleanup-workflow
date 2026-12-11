from scan_ids import extract_ids


def test_issn_requires_literal_prefix():
    assert extract_ids("ISSN 0737-8939")["issn"] == ["0737-8939"]
    assert extract_ids("call us: 0737-8939")["issn"] == []


def test_isbn_valid_and_invalid():
    ids = extract_ids("ISBN 978-0-486-24898-1 and junk 978-0-486-24898-2")
    assert ids["isbn"] == ["9780486248981"]


def test_no_ids():
    assert extract_ids("nothing here") == {"issn": [], "isbn": []}
