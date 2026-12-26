from dedupe import find_duplicates, write_review_csv


def ent(path, md5, title="", pages=None, size=1000, text="", sha256=None):
    return {"path": path, "ext": "." + path.rsplit(".", 1)[1], "size": size, "md5": md5, "sha256": sha256,
            "pages": pages, "meta": {"title": title} if title else {},
            "first_text": text, "error": ""}


def test_exact_duplicates_grouped():
    inv = [ent("a.pdf", md5="h1", sha256="a" * 64), ent("b.pdf", md5="h1", sha256="a" * 64),
           ent("c.pdf", md5="h1", sha256="b" * 64)]
    res = find_duplicates(inv)
    assert res["exact_duplicates"] == [["a.pdf", "b.pdf"]]


def test_near_duplicates_prefer_better_text():
    inv = [
        ent("good.pdf", md5="h1", title="The Book", pages=100, text="hello world " * 50),
        ent("bad.pdf", md5="h2", title="The Book", pages=100, text="\u0001\u0002" * 10),
    ]
    res = find_duplicates(inv)
    assert len(res["near_duplicates"]) == 1
    assert res["near_duplicates"][0]["suggested_keep"] == "good.pdf"


def test_unrelated_files_not_grouped():
    inv = [ent("a.pdf", md5="h1", title="Alpha"), ent("b.pdf", md5="h2", title="Beta")]
    res = find_duplicates(inv)
    assert res["near_duplicates"] == []


def test_identical_files_are_not_near_duplicates():
    inv = [ent("a.pdf", md5="h1", title="Same", sha256="a" * 64),
           ent("b.pdf", md5="h1", title="Same", sha256="a" * 64)]
    assert find_duplicates(inv)["near_duplicates"] == []


def test_review_csv_written(tmp_path):
    res = {"exact_duplicates": [["a.pdf", "b.pdf"]],
           "near_duplicates": [{"key": "book", "files": ["x.pdf", "y.pdf"],
                                "suggested_keep": "x.pdf", "reason": "better text",
                                "details": []}]}
    out = tmp_path / "review.csv"
    write_review_csv(res, out)
    rows = out.read_text(encoding="utf-8").splitlines()
    assert len(rows) == 5                        # header + 2 exact + 2 near
    assert rows[0].startswith("group_type")


def test_manifest_isbn_merges_different_titles():
    inv = [ent("a.pdf", md5="h1", title="Junk One"), ent("b.pdf", md5="h2", title="Other Name")]
    man = [{"src": "a.pdf", "title": "Startup Evolution Curve", "author": "D. Jonikas",
            "isbn": "9781544809182"},
           {"src": "b.pdf", "title": "Startup Evolution Curve From Idea", "author": "D. Jonikas",
            "isbn": "9781544809182"}]
    res = find_duplicates(inv, man)
    assert len(res["near_duplicates"]) == 1
    assert sorted(res["near_duplicates"][0]["files"]) == ["a.pdf", "b.pdf"]


def test_manifest_title_overrides_junk_metadata():
    inv = [ent("a.pdf", md5="h1", title="Final"), ent("b.pdf", md5="h2", title="Final")]
    assert len(find_duplicates(inv)["near_duplicates"]) == 1   # junk titles collide
    man = [{"src": "a.pdf", "title": "Book One", "author": "A", "isbn": ""},
           {"src": "b.pdf", "title": "Book Two", "author": "B", "isbn": ""}]
    assert find_duplicates(inv, man)["near_duplicates"] == []  # real titles separate them


def test_legacy_md5_requires_rehash_before_confirmation(tmp_path):
    inv = [ent("a.pdf", "legacy"), ent("b.pdf", "legacy")]
    res = find_duplicates(inv)
    assert not res["exact_duplicates"]
    assert res["legacy_md5_candidates"][0]["files"] == ["a.pdf", "b.pdf"]
    for name in ("a.pdf", "b.pdf"):
        (tmp_path / name).write_bytes(b"identical bytes")
    assert find_duplicates(inv, source=tmp_path)["exact_duplicates"] == [["a.pdf", "b.pdf"]]


def test_distinct_unicode_titles_keep_their_identity():
    inventory = [ent("a.pdf", "one"), ent("b.pdf", "two")]
    manifest = [
        {"src": "a.pdf", "title": "東京記行", "author": "Sam", "isbn": "9780486248981"},
        {"src": "b.pdf", "title": "上海記行", "author": "Sam", "isbn": "9783945749401"},
    ]
    assert find_duplicates(inventory, manifest)["near_duplicates"] == []


def test_missing_isbn_cannot_bridge_two_editions():
    inventory = [ent("a.pdf", "one"), ent("b.pdf", "two"), ent("c.pdf", "three")]
    manifest = [dict(src=row["path"], title="東京記行", author="Sam", isbn=isbn)
                for row, isbn in zip(inventory, ("9780486248981", "", "9783945749401"))]
    result = find_duplicates(inventory, manifest)
    assert result["near_duplicates"] == []
    assert result["conflicts"][0]["matching_fields"] == ["title"]
    assert result["conflicts"][0]["conflicting_fields"] == ["isbn"]
    assert [detail["isbn"] for detail in result["conflicts"][0]["details"]] == [
        "9780486248981", None, "9783945749401",
    ]


def test_accented_authors_match_across_formats_without_suggesting_disposal():
    inventory = [ent("a.pdf", "one"), ent("b.epub", "two")]
    manifest = [{"src": "a.pdf", "title": "Carnet", "author": "José Crès"},
                {"src": "b.epub", "title": "CARNET", "author": "Jose\u0301 Cre\u0300s"}]
    group, = find_duplicates(inventory, manifest)["near_duplicates"]
    assert group["matching_fields"] == ["title", "author"]
    assert group["relation"] == "same_work_different_formats" and group["suggested_keep"] is None
    assert group["details"][0]["author"] == "José Crès"


def test_regional_issues_are_distinct():
    inventory = [ent("a.pdf", "one", "T3 - January 2016 (UK)"),
                 ent("b.pdf", "two", "T3 - January 2016 (MY)")]
    assert find_duplicates(inventory)["near_duplicates"] == []


def test_author_boundaries_prevent_false_title_matches():
    inventory = [ent("a.epub", "one"), ent("b.epub", "two")]
    manifest = [{"src": "a.epub", "title": "Guide", "authors": ["A & B"]},
                {"src": "b.epub", "title": "Guide", "authors": ["A", "B"]}]
    result = find_duplicates(inventory, manifest)
    assert not result["near_duplicates"]
    assert result["conflicts"][0]["conflicting_fields"] == ["author"]


def test_r08_pdf_author_boundaries_prevent_false_title_matches():
    inventory = [ent("a.pdf", "one"), ent("b.pdf", "two")]
    manifest = [{"src": "a.pdf", "title": "Guide", "authors": ["A & B"]},
                {"src": "b.pdf", "title": "Guide", "authors": ["A", "B"]}]
    result = find_duplicates(inventory, manifest)
    assert not result["near_duplicates"]
    assert result["conflicts"][0]["conflicting_fields"] == ["author"]


def test_identical_comic_archives_are_exact_duplicates():
    item = {"ext": ".cbz", "sha256": "b" * 64, "md5": "c" * 32, "pages": 3, "size": 10, "meta": {}, "epub_meta": {}}
    result = find_duplicates([dict(item, path="a.cbz"), dict(item, path="copy/a.cbz")])
    assert result["exact_duplicates"] == [["a.cbz", "copy/a.cbz"]]


def test_cpp_and_csharp_titles_are_distinct():
    inventory = [ent("a.pdf", "one"), ent("b.pdf", "two")]
    manifest = [{"src": "a.pdf", "title": "Programming C++", "author": "Sam"},
                {"src": "b.pdf", "title": "Programming C#", "author": "Sam"}]
    assert find_duplicates(inventory, manifest)["near_duplicates"] == []


def test_plus_signs_used_as_spaces_in_a_file_name_still_match():
    inventory = [ent("Programming+in+Python.pdf", "one"), ent("Programming in Python.pdf", "two")]
    group, = find_duplicates(inventory)["near_duplicates"]
    assert group["files"] == ["Programming in Python.pdf", "Programming+in+Python.pdf"]
