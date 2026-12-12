from dedupe import find_duplicates, write_review_csv


def ent(path, md5, title="", pages=None, size=1000, text=""):
    return {"path": path, "ext": ".pdf", "size": size, "md5": md5,
            "pages": pages, "meta": {"title": title} if title else {},
            "first_text": text, "error": ""}


def test_exact_duplicates_grouped():
    inv = [ent("a.pdf", md5="h1"), ent("b.pdf", md5="h1"), ent("c.pdf", md5="h2")]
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
    inv = [ent("a.pdf", md5="h1", title="Same"), ent("b.pdf", md5="h1", title="Same")]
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
