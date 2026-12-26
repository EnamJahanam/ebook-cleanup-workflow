import html
import json
import shutil
import time
import zipfile

import pymupdf
import pytest
from lxml import etree

import apply
import build_manifest
import inventory
import preflight
import preview
import publish
import render_pages
import verify
from metadata import _sibling_temp, read_pdf_stores
from preview import effects, html_preview
from run_state import plan_digest, prepare
from test_metadata_epub import CONTAINER, make_epub
from test_review_regressions import Run, call, pdf, read
from title_check import (check_book, check_comic, check_magazine, check_row, comic_parts, epub_pages_text,
                         find_author, find_phrase, find_run, is_checked, locate, pdf_pages_text, readings,
                         title_finder, unproven, Hit, LOOSE)

COVER = [(1, "cover"), (2, "THE ART OF\nElectronics\nThird Edition\nPaul Horowitz")]


def find_words(name, pages):
    hit = find_author(name, pages)
    return hit.page if hit and hit.proven else None


def test_title_found_across_line_break_and_case():
    assert find_run("The Art of Electronics", COVER) == 2


def test_title_needs_whole_words():
    assert find_run("Art", [(1, "Party time")]) is None
    assert find_run("", COVER) is None and find_run("?!", COVER) is None


def test_ligature_in_page_text():
    assert find_run("The Office", [(1, "The O\ufb03ce")]) == 1


def test_script_without_spaces_matches_inside_a_line():
    assert find_run("東京", [(1, "東京の本")]) == 1
    assert find_run("東京", [(1, "京都の本")]) is None


def test_author_words_in_any_order():
    assert find_words("John Smith", [(1, "SMITH, John")]) == 1
    assert find_words("J. R. R. Tolkien", [(3, "by JRR Tolkien")]) == 3
    assert find_words("John Smith", [(1, "John"), (2, "Smith")]) is None
    assert find_words("X", [(1, "X marks the spot")]) is None


def title(value, *pages, authors=("Frank Herbert",), front=10, subtitle=""):
    found = locate(title_finder(list(authors), front, subtitle), value, list(pages), [])
    return found["status"], found.get("note", "")


LONGER, OTHERS, LATER = ("printed only inside a longer phrase", "printed only in a list of other books",
                         "printed only after the front pages")


@pytest.mark.parametrize("value, pages, note", [
    ("Dune Messiah", [(1, "DUNE\nFrank Herbert"), (2, "Copyright\nAlso by Frank Herbert\nDune Messiah")], OTHERS),
    ("Dune Messiah", [(1, "DUNE"), (400, "Dune Messiah\nby Frank Herbert")], LATER),
    ("Dune", [(11, "DUNE")], LATER),
    ("The Art", [(1, "THE ART OF\nElectronics")], LONGER),
    ("The Art", [(1, "The Art\nof Electronics")], LONGER),
    ("Dune", [(1, "DUNE MESSIAH\nFrank Herbert")], LONGER),
    ("Hobbit", [(1, "THE\nHOBBIT")], LONGER),
    ("Introduction", [(3, "Contents\nIntroduction 1")], "too general to prove a title")])
def test_a_title_that_is_printed_but_proves_nothing(value, pages, note):
    assert title(value, *pages) == ("uncertain", note)


@pytest.mark.parametrize("value, page", [
    ("Dune", "DUNE\nFrank Herbert"), ("Dune", "Dune by Frank Herbert"), ("Dune", "24 DUNE\ntext\nDUNE"),
    ("Dune", "DUNE\nAlso by Frank Herbert\nDune Messiah"), ("The Hobbit", "THE HOBBIT\nor There and Back Again"),
    ("Gone with the Wind", "GONE\nWITH THE\nWIND"), ("Rome: A History", "ROME: A HISTORY"),
    ("The Art of Electronics", "The Art of Electronics Third Edition"), ("Ender's Game", "Ender\u2019s Game"),
    ("Programming in C++", "Programming\nin C++"), ("\u6771\u4eac", "\u6771\u4eac\u306e\u672c"),
    ("\u0412\u043e\u0439\u043d\u0430 \u0438 \u043c\u0438\u0440", "\u0412\u041e\u0419\u041d\u0410 \u0418 \u041c\u0418\u0420"),
    ("The Encyclopedia", "The Ency\u00adclo\u00adpedia"), ("Dune", "DUNE")])
def test_a_title_printed_as_a_whole(value, page):
    assert title(value, (10, page)) == ("book_text", "")


@pytest.mark.parametrize("value, page", [
    ("The Art of Electronics", "The Art of Elec-\ntronics"), ("Dune", "D U N E"),
    ("War & Peace", "WAR AND PEACE"), ("L'\u00c9tranger", "L'ETRANGER")])
def test_a_title_printed_with_another_spelling(value, page):
    assert title(value, (1, page)) == ("book_text", "the printed spelling differs")


def author(name, page, title=""):
    found = locate(lambda value, pages: find_author(value, pages, title), name, [(1, page)], [])
    return found["status"], found.get("note", "")


@pytest.mark.parametrize("name, page, status", [
    ("John Smith", "Mary Smith and John Brown", "not_found"), ("John Smith", "Mary Smith, John Brown", "not_found"),
    ("John Smith", "Mary Smith\nJohn Brown", "not_found"), ("Q. Herbert", "DUNE\nFrank Herbert", "not_found"),
    ("Neil Gaiman", "Praise for the book\nNeil Gaiman, author of Stardust", "not_found"),
    ("Stephen King", "THE RITUAL\nA triumph, Stephen King", "uncertain"),
    ("Stephen King", "\u201cA triumph\u201d\n\u2014 Stephen King", "uncertain")])
def test_an_author_who_is_not_the_author(name, page, status):
    assert author(name, page)[0] == status


@pytest.mark.parametrize("name, page, note", [
    ("John Smith", "SMITH, John", ""), ("John Smith", "JOHN\nSMITH", ""), ("John Smith", "John Q. Smith", ""),
    ("John Smith", "John Adam Smith", ""), ("John Q. Smith", "John Smith", ""), ("Herbert, Frank", "Frank Herbert", ""),
    ("J. R. R. Tolkien", "J.R.R. TOLKIEN", ""), ("J. R. R. Tolkien", "John Ronald Reuel Tolkien", ""),
    ("Winfield Hill", "Paul Horowitz, Winfield Hill", ""), ("Frank Herbert", "Dune, Frank Herbert", ""),
    ("Martin Luther King, Jr.", "Martin Luther King, Jr.", ""), ("Voltaire", "CANDIDE\nVoltaire", ""),
    ("Ursula K. Le Guin", "URSULA K. LE GUIN", ""), ("Research & Development Council", "Research & Development Council", ""),
    ("Paul Horowitz", "P. Horowitz", "printed with initials"),
    ("Paul Horowitz", "Paul Horowitz\u00b9, Winfield Hill\u00b2", "the printed spelling differs"),
    ("J\u00f6rg M\u00fcller", "JORG MULLER", "the printed spelling differs")])
def test_an_author_printed_in_a_usual_form(name, page, note):
    assert author(name, page) == ("book_text", note)


# Found by the review of the rules above.

NUMBER, OTHER_ORDER = "printed only beside a number", "printed in the other order"
LONGER_NAME, QUOTED = "printed only as part of a longer name", "printed only as the source of a quotation"
HELPER = "printed after words such as translated, introduction, notes or cover"
SPELLING = "the printed spelling differs"


@pytest.mark.parametrize("name", [
    "Robert E. Howard", "Donald E. Knuth", "Raymond E. Feist", "E. B. White", "E. M. Forster", "E. Nesbit",
    "T. E. Lawrence", "W. E. B. Du Bois", "Y. K. Lee", "Jos\u00e9 Ortega y Gasset", "Santiago Ram\u00f3n y Cajal",
    "Dr. Seuss", "Emily St. John Mandel", "Philip St. John", "Marks and Spencer", "Simon and Schuster",
    "Centers for Disease Control and Prevention", "Merriam-Webster, Inc."])
def test_a_name_printed_as_proposed_is_proven(name):
    for printed in (name, name.upper(), f"by {name}", f"DUNE\n{name}\n1965"):
        assert author(name, printed) == ("book_text", ""), printed


@pytest.mark.parametrize("name, page, note", [
    ("Donald Knuth", "DONALD E. KNUTH", ""), ("Donald Knuth", "DONALD E KNUTH", ""),
    ("Gabriel Garc\u00eda M\u00e1rquez", "Garc\u00eda M\u00e1rquez, Gabriel", ""),
    ("Vincent van der Berg", "van der Berg, Vincent", ""), ("Malcolm X", "Malcolm X and Alex Haley", ""),
    ("Ana Silva", "Ana Silva e Rui Costa", ""), ("Rui Costa", "Ana Silva e Rui Costa", ""),
    ("Jane Doe", "Dr. Jane Doe", ""), ("Jane Doe", "Jane Doe PhD", ""), ("Jane Doe", "Jane Doe & John Roe", ""),
    ("Jane Doe", "Edited by Jane Doe", ""), ("Jane Doe", "Written by Jane Doe", ""),
    ("Jane Doe", "Illustrated by\nJane Doe", ""), ("JRR Tolkien", "J. R. R. Tolkien", ""),
    *(("Jane Doe", page, "") for page in (
        "Edited with an introduction by Jane Doe", "Edited, with an introduction by\nJane Doe",
        "Edited with an\nintroduction by Jane Doe", "Edited and translated by Jane Doe",
        "Edited\nwith an introduction\nby Jane Doe", "Translated by Ann Lee\nJane Doe",
        "Translated by Ann Lee\nJohn Roe and Jane Doe", "With an introduction by the author\nJane Doe",
        "Jane Doe   John Roe", "John Roe\tJane Doe")),
    ("Mary Smith-Jones", "Mary Smith\u2013Jones", SPELLING), ("Mary Smith-Jones", "Mary Smith\u2012Jones", SPELLING),
    ("Kurt Vonnegut", "Kurt Vonnegut Jr.", ""), ("Plato", "word " * 40 + "by Plato", ""),
    ("John Smith", "\u201cgood\u201d Stephen King\nJohn Smith", ""),
    ("King Stephen", "STEPHEN KING", OTHER_ORDER),
    ("\u0645\u062d\u0645\u0651\u062f \u0639\u0644\u064a", "\u0645\u062d\u0645\u062f \u0639\u0644\u064a", SPELLING)])
def test_an_author_printed_in_another_usual_form(name, page, note):
    assert author(name, page) == ("book_text", note)


@pytest.mark.parametrize("name, page, note", [
    ("Gabriel Garc\u00eda", "GABRIEL GARC\u00cdA M\u00c1RQUEZ", LONGER_NAME), ("Martin Luther", "Martin Luther King, Jr.", LONGER_NAME),
    ("Paul Sartre", "Jean-Paul Sartre", LONGER_NAME), ("J. Smith", "Mary J. Smith", LONGER_NAME),
    ("John Smith", "John Smith-Jones", LONGER_NAME), ("John Smith", "MARY JOHN\nSMITH ALAN", LONGER_NAME),
    ("John Mandel", "Emily St. John Mandel", LONGER_NAME), ("Wells", "H. G. Wells", LONGER_NAME),
    ("\uae40\uc601\ud558", "\uae40\uc601\ud558 \uc9c0\uc74c", LONGER_NAME),
    ("Stephen King", "\"A masterpiece.\"\nStephen King", QUOTED), ("Stephen King", "\u201cA triumph.\u201d\n\nSTEPHEN KING", QUOTED),
    ("Stephen King", "\u2018A masterpiece.\u2019 Stephen King", QUOTED), ("Stephen King", "\u2018A masterpiece!\u2019\nStephen King", QUOTED),
    ("Stephen King", "A masterpiece \u2014 Stephen King", QUOTED), ("Stephen King", "A masterpiece. - Stephen King", QUOTED),
    ("Stephen King", "Stephen Fry loved it \u201cgreat\u201d Stephen King", QUOTED),
    *(("Jane Doe", f"MY BOOK\nJohn Roe\n{role} by{space}Jane Doe", HELPER) for space in (" ", "\n") for role in (
        "Translated", "Translation", "Foreword", "Preface", "With an introduction", "Afterword", "Cover", "Cover design",
        "Cover art", "Designed", "Translated from the French", "Translated from French",
        "Edited by Ann Lee\nIntroduction", "Edited by Ann Lee. Introduction"))])
def test_an_author_who_is_only_part_of_what_is_printed(name, page, note):
    assert author(name, page) == ("uncertain", note)


@pytest.mark.parametrize("name, page", [
    ("Gregory Rabassa", "TRANSLATED FROM THE SPANISH\nBY GREGORY RABASSA"), ("Jane Doe", "With an introduction\n\nby Jane Doe"),
    ("Jane Doe", "Translated by Ann Lee and Jane Doe"), ("Jane Doe", "Translated by Ann Lee, J. Poe and Jane Doe"),
    ("Jane Doe", "Translated by\nAnn Lee\nand Jane Doe"),
    ("Richard Pevear", "Translated and Annotated by\nRichard Pevear and Larissa Volokhonsky"),
    ("Larissa Volokhonsky", "Translated and Annotated by\nRichard Pevear and Larissa Volokhonsky"),
    ("Gregory Hays", "A NEW TRANSLATION,\nWITH AN INTRODUCTION,\nBY GREGORY HAYS"),
    ("Jane Doe", "Introduction and notes by Jane Doe"), ("Jane Doe", "Translated from the Ancient Greek by Jane Doe"),
    ("Jane Doe", "Foreword by Dr. Jane Doe"), ("Jane Doe", "Introduction by Jane Doe"),
    ("Jane Doe", "With a short introduction\nby Jane Doe"), ("Jane Doe", "Notes and an introduction by Jane Doe"),
    ("Jane Doe", "With a new introduction by Jane Doe"), ("Jane Doe", "A new introduction by Jane Doe"),
    ("Jane Doe", "featuring a new introduction by Jane Doe"),
    *(("Jane Doe", f"{lead}ntroduction to the text by Jane Doe") for lead in (
        "With an i", "With a short critical i", "With critical i", "Notes and i", "Notes & i", "Translated by Ann Lee, i",
        "Translated by Ann Lee, a short critical i", "A new i", "A new  i"))])
def test_a_translator_or_foreword_writer_in_any_layout(name, page):
    assert author(name, page) == ("uncertain", HELPER)


@pytest.mark.parametrize("value, page", [
    ("Introduction to Algorithms", "INTRODUCTION TO\nALGORITHMS\nby Jane Doe"),
    ("Notes from Underground", "Notes from Underground\nby Jane Doe"), ("Emma: An Introduction", "EMMA\nAn Introduction\nby Jane Doe"),
    ("Emma", "Translated from the French\nEMMA\nby Jane Doe")])
def test_a_role_word_in_the_title_names_no_translator(value, page):
    assert author("Jane Doe", page, value) == ("book_text", "")


@pytest.mark.parametrize("page", [
    "POLITICAL PHILOSOPHY\nAn Introduction\nby Jane Doe", "LOGIC\nAN INTRODUCTION BY JANE DOE",
    "ETHICS: A SHORT INTRODUCTION\nBy Jane Doe", "ETHICS\nA Very Short Introduction\nby Jane Doe",
    "ETHICS\nA Brief Introduction\nby Jane Doe", "ETHICS\nA Critical Introduction\nby Jane Doe",
    "LOGIC\nA Practical Introduction\nby Jane Doe", "LOGIC\nA GENTLE INTRODUCTION BY JANE DOE",
    "LOGIC, AN INTRODUCTION\nby Jane Doe", "LOGIC\nA Beginner's Introduction to Reasoning\nby Jane Doe",
    "LOGIC\nA Beginner\u2019s Introduction\nto Reasoning\nby Jane Doe", "LOGIC\nIntroduction to Reasoning\nby Jane Doe",
    "LOGIC\nA Hands-On, Project-Based Introduction to Reasoning\nby Jane Doe",
    "LOGIC, A BEGINNER'S INTRODUCTION TO REASONING\nby Jane Doe"])
def test_an_introduction_as_a_subtitle_names_no_helper(page):
    assert author("Jane Doe", page, "Logic") == ("book_text", "")


def test_wide_spaces_split_two_names_but_not_one_spaced_name():
    assert author("Gabriel Garcia", "GABRIEL   GARCIA   MARQUEZ") == ("uncertain", LONGER_NAME)
    assert author("Gabriel Garcia Marquez", "GABRIEL   GARCIA   MARQUEZ") == ("book_text", "")
    assert author("Rumi", "JALAL   RUMI") == ("uncertain", LONGER_NAME)
    assert title("Gone Girl", (1, "GONE   GIRL")) == ("book_text", "")
    assert title("Gone", (1, "GONE   GIRL")) == ("uncertain", LONGER)


def test_the_title_beside_an_author_is_not_part_of_the_name():
    assert author("Frank Herbert", "DUNE FRANK HERBERT") == ("uncertain", LONGER_NAME)
    assert find_author("Frank Herbert", [(1, "DUNE FRANK HERBERT")]).note == LONGER_NAME      # the title is optional
    for page in ("DUNE FRANK HERBERT", "Dune \u2014 Frank Herbert", "\u201cDune\u201d\nFrank Herbert"):
        assert author("Frank Herbert", page, "Dune") == ("book_text", ""), page
    assert author("Frank Herbert", "I loved Dune \u2014 Frank Herbert", "Dune") == ("uncertain", QUOTED)
    row = {"src": "a.pdf", "dst": "Books/Frank Herbert - Dune.pdf", "title": "Dune", "authors": ["Frank Herbert"],
           "action": "clean"}
    assert unproven(check_row(row, [(1, "DUNE FRANK HERBERT")], [])) == []


@pytest.mark.parametrize("value, subtitle, page", [
    ("Outliers", "The Story of Success", "OUTLIERS\nTHE STORY OF SUCCESS"),
    ("Quiet", "The Power of Introverts", "Quiet\n\nThe Power of Introverts"),
    ("Calculus", "For Engineers", "CALCULUS\nFor Engineers"), ("Rome", "A History", "ROME A HISTORY")])
def test_a_title_may_be_followed_by_its_own_subtitle(value, subtitle, page):
    assert title(value, (1, page), subtitle=subtitle) == ("book_text", "")
    row = {"src": "a.pdf", "dst": f"Books/{value}.pdf", "title": f"{value}: {subtitle}", "action": "clean"}
    assert unproven(check_row(row, [(1, page)], [])) == []


@pytest.mark.parametrize("value, page", [
    ("Books by the Fire", "BOOKS BY THE FIRE\nJane Roe"), ("Coming Soon", "Jane Roe\nCOMING SOON"),
    ("Other Works", "OTHER WORKS\nJane Roe"), ("Forthcoming", "FORTHCOMING"),
    ("The Other Books of Moses", "THE OTHER BOOKS OF MOSES"), ("Selected Novels", "SELECTED NOVELS\nby Jane Roe"),
    ("Dune", "DUNE\n\nTo my parents"), ("Dune", "DUNE\n\nFor Anna"), ("Dune", "DUNE\n\nThe first book of the series"),
    ("Dune", "Dune, Frank Herbert"), ("Emma", "Emma, 2nd Edition"), ("Emma", "EMMA,\na novel"), ("Dune", "DUNE, 1965"),
    ("Walden", "WALDEN,\nOR LIFE IN THE WOODS"), ("Candide", "CANDIDE, OR OPTIMISM"),
    ("Dune", "DUNE,\nby Frank Herbert"), ("Dune", "DUNE,"), ("Rome", "ROME: LATIN AND GREEK"),
    ("Emma", "The heroine is also in love\nEMMA"), ("Emma", "This book is also available as an ebook\nEMMA"),
    ("Dune", "DUNE 40th Anniversary Edition"), ("Emma", "Emma Revised Edition"), ("Emma", "Emma Third Revised Edition"),
    ("Outliers", "OUTLIERS\nTHE STORY OF SUCCESS"), ("Emma", "EMMA\nTHE INTERNATIONAL BESTSELLER"),
    ("Emma", "PENGUIN BOOKS\nby Jane Roe\nEMMA"), ("Emma", "Emma 2020 Edition"), ("Lord of", "LORD OF"),
    ("The World We Live In", "THE WORLD WE LIVE IN\nFrank Herbert"), ("Emma", "Emma 2nd Edition"), ("Emma", "Emma Sixth Edition"), ("Emma", "EMMA A Novel"),
    ("Emma", "EMMA A Novel by Jane Roe")])
def test_more_titles_printed_as_a_whole(value, page):
    assert title(value, (1, page)) == ("book_text", "")


@pytest.mark.parametrize("value, page", [
    ("Dune", "DUNE\u00b9"), ("The Encyclopedia", "The Ency-\r\nclopedia"), ("Dune", "D\u00a0U\u00a0N\u00a0E")])
def test_more_titles_printed_with_another_spelling(value, page):
    assert title(value, (1, page)) == ("book_text", SPELLING)


@pytest.mark.parametrize("value, page, note", [
    ("Guns", "GUNS, GERMS, AND STEEL", LONGER), ("Eats", "EATS, SHOOTS & LEAVES", LONGER),
    ("The Lion", "THE LION,\nTHE WITCH\nAND THE\nWARDROBE", LONGER), ("Thinking", "THINKING,\nFAST AND SLOW", LONGER),
    ("Lord of", "LORD OF\nTHE RINGS", LONGER), ("Man in", "MAN IN\n\nTHE HIGH CASTLE", LONGER),
    ("Man in", "MAN IN THE HIGH CASTLE", LONGER), ("Emma", "EMMA 2020", NUMBER), ("Dune", "24 DUNE\ntext", NUMBER), ("Catch", "CATCH 22", NUMBER), ("Foundation", "SECOND FOUNDATION", LONGER),
    ("Season", "THE FIFTH SEASON", LONGER), ("Emma", "EMMA A Novel Approach", LONGER), ("Hobbit", "THE\n\nHOBBIT", LONGER),
    ("Pride", "PRIDE\n\nAND PREJUDICE", LONGER), ("Pride", "PRIDE\nAND PREJUDICE", LONGER),
    ("Pride", "PRIDE\n&\nPREJUDICE", LONGER), ("War", "WAR\n& PEACE\nLeo Tolstoy", LONGER), ("Peace", "WAR &\nPEACE", LONGER),
    *(("Stardust", f"{marker}\nStardust", OTHERS) for marker in (
        "ALSO\nBY NEIL GAIMAN", "ALSO  BY  NEIL GAIMAN", "BY THE\nSAME AUTHOR", "ALSO IN THIS SERIES", "Previous titles",
        "Also available", "DU MEME AUTEUR", "Works by Neil Gaiman", "Novels by Neil Gaiman", "Books  by Neil Gaiman"))])
def test_more_titles_that_prove_nothing(value, page, note):
    assert title(value, (1, page)) == ("uncertain", note)


def test_works_by_is_a_marker_only_at_the_start_of_a_line():
    assert title("Dune", (1, "Illustrated with works by Ann Lee\nDUNE")) == ("book_text", "")


def test_a_title_beside_a_number_is_proven_by_a_clean_one_on_another_page():
    assert title("Dune", (1, "24 DUNE"), (2, "DUNE")) == ("book_text", "")


def test_the_printed_line_shown_always_holds_the_match():
    long = "word " * 60
    for found in (title_finder([], 10)("Dune", [(1, f"{long}(Dune) {long}")]), find_author("Dune", [(1, f"{long}by Dune, {long}")]),
                  title_finder([], 10)("Dune", [(1, f"{long}\nDune\n{long}")])):
        assert found.proven and "Dune" in found.line and len(found.line) <= 160


@pytest.mark.parametrize("value, page, beside", [
    ("Dune", "DUNE\nMESSIAH", {"below": "MESSIAH"}), ("Gatsby", "THE GREAT\nGATSBY", {"above": "THE GREAT"}),
    ("Dune", "Frank Herbert\n \n\n  DUNE\n\n\t\n  MESSIAH  \n1969", {"above": "Frank Herbert", "below": "MESSIAH"}),
    ("The Lord of the Rings", "The Lord of the Rings\nThe Two Towers", {"below": "The Two Towers"}),
    ("The Two Towers", "The Lord of the Rings\nThe Two Towers", {"above": "The Lord of the Rings"}),
    ("The Two Towers", "Tolkien\nThe Two\nTowers\n1954", {"above": "Tolkien", "below": "1954"}),
    ("Dune", "D U N E\nMESSIAH", {"below": "MESSIAH"}), ("Dune", "DUNE", {}), ("Dune", "\n \nDUNE\n \n", {}),
    ("Dune", f"{'a' * 300}bc\nDUNE\nde{'f' * 300}", {"above": "a" * 158 + "bc", "below": "de" + "f" * 158})])
def test_the_lines_above_and_below_a_proven_title_are_shown(value, page, beside):
    found = locate(title_finder([], 10), value, [(1, page)], [])
    assert found["status"] == "book_text"
    assert {key: found[key] for key in ("above", "below") if key in found} == beside


def file_name(value, authors, stem):
    return check_book({"src": "a.pdf", "title": value, "authors": authors, "dst": f"Books/{stem}.pdf"}, [], [])[-1]


def test_a_file_name_may_hold_nothing_else():
    wrong = file_name("Dune", ["Frank Herbert"], "Frank Herbert - Dune Messiah 2nd Edition")
    assert wrong["status"] == "differs" and wrong["note"] == "words not in the title or authors: messiah 2nd edition"
    assert file_name("Dune", ["Frank Herbert"], "Frank Herbert & Wrong Man - Dune")["status"] == "differs"
    short, nobody = "the name does not hold the whole main title", "no author in the name"
    for stem, note in (("Frank Herbert - Dune", short), ("Dune Messiah", nobody), ("Dune", f"{short}; {nobody}"),
                       ("Dune Two", f"words not in the title or authors: two; {short}; {nobody}")):
        assert file_name("Dune Messiah", ["Frank Herbert"], stem)["note"] == note
    assert "note" not in file_name("Dune", ["Frank Herbert"], "Frank Herbert - Dune")
    for value, names, stem in (("Rome: A History", ["Ann Bee", "Carl Dee"], "Ann Bee & Carl Dee - Rome - A History"),
                               ("Rome: A History", ["Ann Bee", "Carl Dee"], "Ann Bee et al - Rome"),
                               ("War & Peace", ["Leo Tolstoy"], "Leo Tolstoy - War & Peace")):
        assert file_name(value, names, stem)["status"] == "matches", stem


# Many PDF fonts give an ordinary visible hyphen as U+00AD, the soft hyphen.

@pytest.mark.parametrize("value, page", [
    ("Self-Help", "Self\u00adHelp"), ("The Encyclopedia", "The Ency\u00ad\nclopedia")])
def test_a_title_whose_hyphen_is_a_soft_hyphen(value, page):
    assert title(value, (1, page)) == ("book_text", "the printed spelling differs")


def test_an_author_or_phrase_whose_hyphen_is_a_soft_hyphen():
    assert author("Jean-Paul Sartre", "Jean\u00adPaul Sartre") == ("book_text", "the printed spelling differs")
    assert find_phrase("Self-Help", [(2, "Self\u00adHelp")]) == Hit(2, "", "the printed spelling differs")


def test_a_book_printed_with_soft_hyphens_is_proven():
    row = {"src": "a.pdf", "dst": "Books/Jean-Paul Sartre - Self-Help.pdf", "title": "Self-Help: A Well-Known Guide",
           "authors": ["Jean-Paul Sartre"], "action": "clean"}
    page = "Self\u00adHelp\nA Well\u00adKnown Guide\nJean\u00adPaul Sartre"
    check = check_row(row, [(1, page)], [])
    assert unproven(check) == [] and [f["field"] for f in check["fields"]] == ["title", "subtitle", "author", "file_name"]


def test_a_proven_reading_wins_over_an_uncertain_match_in_the_book_text():
    finder, book = title_finder(["Frank Herbert"], 10), [(1, "DUNE MESSIAH")]
    assert locate(finder, "Dune", book, [(2, "DUNE")]) == {"status": "ai_reading", "page": 2, "line": "DUNE"}
    assert locate(finder, "Dune", book, [(2, "DUNE MESSIAH")]) == {
        "status": "uncertain", "page": 1, "source": "book_text", "line": "DUNE MESSIAH", "note": LONGER}
    assert locate(finder, "Dune", [], [(2, "DUNE MESSIAH")])["source"] == "ai_reading"


def test_a_long_section_that_repeats_the_title_is_read_quickly():
    page = "a dune is\n" * 15000                                 # a whole book in one EPUB section
    started = time.monotonic()
    assert title("Dune", (1, page)) == ("uncertain", LONGER)
    assert time.monotonic() - started < 12           # 0.2 s, or 19 s if each match splits the page again


@pytest.mark.parametrize("blank", ["\n", " ", "\t", "\u00a0", " \n"])
def test_a_page_of_blanks_is_read_quickly(blank):
    page = f"by{blank * 200000}DUNE{blank * 200000}Frank Herbert"
    started = time.monotonic()
    title("Dune", (1, page)), author("Frank Herbert", page), find_phrase("Dune Messiah", [(1, page)])
    assert time.monotonic() - started < 15


def test_a_title_that_is_itself_a_marker_is_read_quickly():
    page = "coming soon x\n" * 15000
    started = time.monotonic()
    assert title("Coming Soon", (1, page)) == ("uncertain", LONGER)
    assert time.monotonic() - started < 5            # 0.3 s, or 10 s if each marker is compared with each title


@pytest.mark.parametrize("names", ["a  ,  " * 40 + "x", "Roland " * 40 + ".", "Roland " * 5000 + "."])
def test_a_long_list_of_translators_is_read_quickly(names):
    page = f"translated by {names}\nJane Doe"
    started = time.monotonic()
    assert author("Jane Doe", page) == ("book_text", "")
    assert time.monotonic() - started < 5


def test_only_the_first_five_epub_sections_are_front_pages():
    row = {"src": "a.epub", "dst": "Books/Dune.epub", "title": "Dune", "action": "clean"}
    assert unproven(check_row(row, [(5, "DUNE")], [])) == []
    assert unproven(check_row(row, [(7, "DUNE")], [])) == [f"title ({LATER})"]
    assert unproven(check_row(dict(row, src="a.pdf", dst="Books/Dune.pdf"), [(7, "DUNE")], [])) == []


def test_book_fields_and_sources():
    row = {"src": "a.pdf", "dst": "Books/Paul Horowitz - The Art of Electronics.pdf",
           "title": "The Art of Electronics: Third Edition",
           "authors": ["Paul Horowitz", "Winfield Hill"]}
    fields = check_book(row, COVER, [(1, "Winfield Hill"), (2, "The Art of Electronics")])
    assert [(f["field"], f["value"], f["status"], f.get("page")) for f in fields] == [
        ("title", "The Art of Electronics", "book_text", 2),      # book text wins over the reading
        ("subtitle", "Third Edition", "book_text", 2),
        ("author", "Paul Horowitz", "book_text", 2),
        ("author", "Winfield Hill", "ai_reading", 1),
        ("file_name", "Paul Horowitz - The Art of Electronics", "matches", None)]


def test_epub_components_keep_a_colon_in_the_main_title():
    row = {"src": "a.epub", "dst": "Books/Rome_ A History.epub", "title": "Rome: A History: Volume 1",
           "main_title": "Rome: A History", "subtitle": "Volume 1", "author": ""}
    fields = check_book(row, [(1, "ROME: A HISTORY")], [])
    assert [(f["field"], f["status"]) for f in fields] == [
        ("title", "book_text"), ("subtitle", "not_found"), ("file_name", "matches")]


def test_file_name_must_carry_title_and_one_author():
    row = {"src": "a.pdf", "dst": "Books/Someone Else - Other Book.pdf", "title": "Dune", "author": "Frank Herbert"}
    assert check_book(row, [(1, "Dune Frank Herbert")], [])[-1]["status"] == "differs"


def statuses(fields):
    return {f["field"]: f["status"] for f in fields}


def test_magazine_parts_are_checked_separately():
    row = {"src": "t3.pdf", "dst": "Magazines/T3 - October 2016 (UK).pdf", "title": "T3 - October 2016 (UK)"}
    assert statuses(check_magazine(row, [(4, "Published Oct 2016")], [(1, "T3")])) == {
        "masthead": "ai_reading", "date": "book_text", "file_name": "matches"}   # no region field, no issue field
    assert statuses(check_magazine(row, [(1, "T3"), (4, "2016")], []))["date"] == "not_found"


def test_magazine_issue_number_needs_an_issue_pattern():
    row = {"src": "r.pdf", "dst": "Magazines/RasPi - Issue 25 (2016, UK).pdf", "title": "RasPi - Issue 25 (2016, UK)"}
    assert statuses(check_magazine(row, [(1, "RasPi"), (3, "No. 25 2016")], []))["issue_number"] == "book_text"
    assert statuses(check_magazine(row, [(1, "RasPi 25 2016")], []))["issue_number"] == "not_found"


def test_comic_name_forms():
    assert comic_parts("Saga - Issue 012 (2016)") == {"series": "Saga", "kind": "issue", "number": 12, "year": 2016}
    assert comic_parts("Maus - Volume 01") == {"series": "Maus", "kind": "volume", "number": 1, "year": None}
    assert comic_parts("Watchmen (1987)") == {"series": "Watchmen", "kind": None, "number": None, "year": 1987}


def test_comic_number_by_pattern_or_beside_the_series_name():
    row = {"src": "s.pdf", "dst": "Comics/Saga - Issue 012 (2016).pdf", "title": "Saga - Issue 012 (2016)", "type": "comic"}
    assert statuses(check_comic(row, [], [(1, "SAGA\n12"), (2, "(c) 2016 Image Comics")])) == {
        "series": "ai_reading", "number": "ai_reading", "year": "ai_reading", "file_name": "matches"}
    assert statuses(check_comic(row, [], [(1, "SAGA"), (2, "page 12")]))["number"] == "not_found"
    assert statuses(check_comic(row, [], [(1, "SAGA"), (2, "SAGA #12")]))["number"] == "ai_reading"


def magazine(name, *pages):
    row = {"src": "m.pdf", "title": name, "dst": f"Magazines/{name}.pdf"}
    return statuses(check_magazine(row, list(enumerate(pages, 1)), []))


def comic(name, *pages):
    row = {"src": "c.cbz", "title": name, "dst": f"Comics/{name}.cbz"}
    return statuses(check_comic(row, [], list(enumerate(pages, 1))))


IMPRINT = "No part may be reproduced. Copyright 2016 Future. 14 York Street"


@pytest.mark.parametrize("name, pages, field, status", [
    ("T3 - 14 May 2016 (UK)", ["T3 October 2016", IMPRINT], "date", "not_found"),
    ("RasPi - Issue 26", ["RasPi\nIssue 25", "Issue 26 on sale 12 October"], "issue_number", "not_found"),
    ("RasPi - Issue 26", ["RasPi\nIssue 25", "NEXT ISSUE\nIssue 26"], "issue_number", "not_found"),
    ("RasPi - Issue 24", ["RasPi\nIssue 25", "Back issues: Issue 24, Issue 23"], "issue_number", "uncertain"),
    ("T3 - October 2016 (UK)", ["T3\nOCTOBER 2016"], "date", "book_text"),
    ("Micro Mart - 14 May 2016", ["MICRO MART\n14-20 May 2016"], "date", "book_text"),
    ("Time - 14 May 2016", ["TIME\nMAY 14, 2016"], "date", "book_text"),
    ("Wired - October 2016", ["WIRED\nOctober/November 2016"], "date", "book_text"),
    ("RasPi - Issue 25", ["RasPi\nNo 25"], "issue_number", "book_text"),
    ("RasPi - Issue 25", ["RasPi\n#25"], "issue_number", "book_text")])
def test_magazine_date_and_number(name, pages, field, status):
    assert magazine(name, *pages)[field] == status


@pytest.mark.parametrize("name, pages, status", [
    ("Saga - Issue 001", ["SAGA\n12\n#1 New York Times bestseller"], "not_found"),
    ("Saga - Issue 013", ["SAGA\n12", "NEXT: Saga issue #13 on sale June"], "not_found"),
    ("Saga - Issue 013", ["SAGA\n12", "NEXT:\nSaga issue #13"], "not_found"),
    ("Saga - Issue 013", ["SAGA #12", "Saga #13 is great"], "uncertain"),
    ("Saga - Issue 012", ["SAGA\n12\n#1 New York Times bestseller"], "ai_reading"),
    ("Saga - Issue 012", ["SAGA", "SAGA #12, April 2013"], "ai_reading"),
    ("Saga - Issue 012", ["SAGA No. 12"], "ai_reading"), ("Saga - Volume 03", ["SAGA\nVOL. 3"], "ai_reading")])
def test_comic_number(name, pages, status):
    assert comic(name, *pages)["number"] == status


@pytest.mark.parametrize("name, pages, status", [
    ("RasPi - Issue 1", ["RasPi\nThe #1 Raspberry Pi magazine\nIssue 25"], "not_found"),
    ("RasPi - Issue 1", ["RasPi\nBRITAIN'S NO. 1 MAGAZINE"], "not_found"),
    ("RasPi - Issue 1", ["RasPi\nBritain's No 1 magazine"], "not_found"),
    ("RasPi - Issue 25", ["RasPi\nThe #1 Raspberry Pi magazine", "Issue 25"], "book_text"),
    ("RasPi - Issue 1", ["RasPi\nIssue #1 The first robots"], "book_text"),
    ("RasPi - Issue 1", ["RasPi\nNo. 1 October 2016"], "book_text"),
    ("RasPi - Issue 24", ["RasPi\nIn issue 24 we built a robot", "Issue 25"], "not_found"),
    ("RasPi - Issue 25", ["RasPi\nIn issue 24 we built a robot", "Issue 25"], "book_text"),
    ("RasPi - Issue 24", ["RasPi\nWe built a robot back in #24"], "not_found"),
    ("RasPi - Issue 25", ["RasPi\n6 News\n98 Next month\nIssue 25"], "book_text"),
    ("RasPi - Issue 25", ["RasPi\nNews 6\nNext issue ..... 98\nIssue 25"], "book_text"),
    ("RasPi - Issue 26", ["RasPi\nNext month: Issue 26\nMore in Issue 26"], "not_found"),
    ("RasPi - Issue 25", ["RasPi\nIssue 25/26"], "book_text"), ("RasPi - Issue 26", ["RasPi\nIssue 25/26"], "book_text"),
    ("RasPi - Issue 25", ["RasPi\nIssue 25-26"], "book_text"), ("RasPi - Issue 26", ["RasPi\nIssue 25-26"], "book_text"),
    ("RasPi - Issue 25", ["RasPi\nIssues 25 & 26"], "book_text"),
    ("RasPi - Issue 26", ["RasPi\nIssues 25 & 26"], "book_text"),
    ("RasPi - Issue 12", ["RasPi\nIssue 25 - 12 October 2016"], "not_found"),
    ("RasPi - Issue 1", ["RasPi\nVol 12 No 1 Winter 2016"], "book_text"),
    ("RasPi - Issue 25", ["RasPi\nWHAT'S IN ISSUE 25"], "book_text"),
    ("RasPi - Issue 25", ["RasPi\nWhat\u2019s in issue 25"], "book_text")])
def test_a_number_that_does_not_name_this_magazine_issue(name, pages, status):
    assert magazine(name, *pages)["issue_number"] == status


@pytest.mark.parametrize("name, page, status", [
    ("Saga - Issue 001", "SAGA\n#1 New York Times bestseller", "not_found"),
    ("Saga - Issue 001", "SAGA #1", "ai_reading"), ("Saga - Issue 001", "SAGA #1 APRIL 2013", "ai_reading"),
    ("Saga - Issue 001", "SAGA #1 2013", "ai_reading"), ("Saga - Issue 001", "#1\nSAGA", "ai_reading"),
    ("Saga - Issue 001", "SAGA #1 OF 6", "ai_reading"), ("Saga - Issue 001", "SAGA #1 COVER A", "ai_reading"),
    ("Saga - Issue 001", "SAGA #1 VARIANT COVER", "ai_reading"),
    ("Saga - Issue 012", "SAGA\n12\n#1 comic in America", "ai_reading"),
    ("Saga - Issue 011", "SAGA #12\nAs seen in #11", "not_found")])
def test_a_number_that_does_not_name_this_comic_issue(name, page, status):
    assert comic(name, page)["number"] == status


@pytest.mark.parametrize("date, page, status", [
    ("14 May 2016", "28 April - 14 May 2016", "book_text"), ("28 April 2016", "28 April - 14 May 2016", "book_text"),
    ("14 April 2016", "28 April - 14 May 2016", "not_found"), ("28 May 2016", "28 April - 14 May 2016", "not_found"),
    ("28 May 2016", "May 28 - June 3, 2016", "book_text"), ("3 May 2016", "May 28 - June 3, 2016", "not_found"),
    ("30 November 2016", "Subscribe before 30 November 2016", "not_found"),
    ("November 2016", "Offer ends November 30, 2016", "not_found"),
    ("30 November 2016", "Offer closes on 30 November 2016", "not_found"),
    ("14 May 2016", "VOL. 187, NO. 18 | MAY 14, 2016", "book_text"),
    ("18 May 2016", "VOL. 187, NO. 18 | MAY 14, 2016", "not_found"),
    ("14 May 2016", "$4.99 MAY 14, 2016", "book_text"), ("14 May 2016", "ISSUE 25 14 MAY 2016", "book_text"),
    ("October 2016", "OCTOBER 2016 ON SALE NOW", "book_text"),
    ("3 March 2016", "Issue 25 | On sale 3 March 2016", "not_found")])
def test_a_day_belongs_to_its_month_and_a_closing_date_is_not_the_issue_date(date, page, status):
    assert magazine(f"Time - {date}", f"TIME\n{page}")["date"] == status


@pytest.mark.parametrize("page, day", [
    ("ISSUE 25 MAY 2016", "25 May"), ("Issue 25 | May 2016", "25 May"), ("#25\nMAY 2016", "25 May"),
    ("$5.25 MAY 2016", "25 May"), ("VOL. 25 MAY 2016", "25 May"), ("VOL 12 NO 3 MARCH 2016", "3 March"),
    ("ISSUE 25/26 MAY 2016", "26 May")])
def test_an_issue_number_or_a_price_is_no_day(page, day):
    assert magazine(f"RasPi - {day} 2016", f"RasPi\n{page}")["date"] == "not_found"
    assert magazine(f"RasPi - {day.split()[1]} 2016", f"RasPi\n{page}")["date"] == "book_text"


def test_a_day_after_an_issue_number_is_a_day():
    page = "RasPi\nIssue 25 - 26 October 2016"
    assert magazine("RasPi - 26 October 2016", page)["date"] == "book_text"
    assert magazine("RasPi - Issue 26", page)["issue_number"] == "not_found"


@pytest.mark.parametrize("page, proven, unproven_number, status", [
    ("Issue 25\nIN THIS ISSUE\n6 News", 25, 6, "not_found"),
    ("IN THIS ISSUE\n50 best projects\nISSUE\n25", 25, 50, "not_found"),
    ("Issue 1,412", 1412, 1, "not_found"), ("No 3,074", 3074, 3, "not_found"),
    ("NEXT-GEN\nIssue 25", 25, 26, "not_found"),
    ("Issue 25\nBack issues: Issue 24, Issue 23", 25, 24, "uncertain"),
    ("Issue 25\nSubscribe today and start with Issue 26", 25, 26, "uncertain"),
    ("Issue 25/26\nIssue 24", 26, 24, "uncertain"),
    ("Issue 25\nISSUE 26\nON SALE 12 OCTOBER 2016", 25, 26, "not_found"),
    ("Issue 25\nISSUE 26\nON SALE\n12 OCTOBER 2016", 25, 26, "not_found"),
    ("ISSUE 25\nON SALE NOW", 25, 26, "not_found"), ("ISSUE 25\nON SALE\nNOW", 25, 26, "not_found"),
    ("Issue: 25", 25, 26, "not_found"), ("Issue Number 25", 25, 26, "not_found"),
    ("VOLUME 12, NUMBER 3", 3, 12, "not_found"),
    ("Vol. 3, No. 4 (Issue 25)", 25, 4, "not_found"), ("No 10 Downing Street\nIssue 25", 25, 10, "not_found"),
    ("The number 2 magazine\nIssue 25", 25, 2, "not_found"),
    ("Company number 2008885\nIssue 25", 25, 2008885, "not_found"),
    ("BRITAIN'S NUMBER 1 MAGAZINE\nIssue 25", 25, 1, "not_found")])
def test_the_number_of_this_magazine_issue(page, proven, unproven_number, status):
    assert magazine(f"RasPi - Issue {proven}", f"RasPi\n{page}")["issue_number"] == "book_text"
    assert magazine(f"RasPi - Issue {unproven_number}", f"RasPi\n{page}")["issue_number"] == status


@pytest.mark.parametrize("name, page, field, status", [
    ("RasPi - Issue 25", "RasPi\nIssue 25\nIssue 26 on sale 12 October", "issue_number", "book_text"),
    ("RasPi - Issue 25", "OCTOBER 2016 ISSUE 25\nIssue 26 on sale 12 October", "issue_number", "book_text"),
    ("RasPi - October 2016", "OCTOBER 2016 ISSUE 25\nIssue 26 on sale 12 October", "date", "book_text"),
    ("Linux Format - Issue 211", "Issue 211\nLXF212 will be on sale Tuesday 31 May", "issue_number", "book_text"),
    ("RasPi - Issue 25", "Issue 25\nThe November edition goes on sale 12 October", "issue_number", "book_text"),
    ("RasPi - Issue 26", "ISSUE 26\nON SALE 12 OCTOBER 2016", "issue_number", "not_found"),
    ("RasPi - Issue 26", "ISSUE 26\nON SALE\n12 OCTOBER 2016", "issue_number", "not_found"),
    ("New Scientist - 17 December 2016", "DOUBLE ISSUE\n17-30 December 2016\nNo 3104/5", "date", "book_text"),
    ("New Scientist - Issue 3104", "DOUBLE ISSUE\n17-30 December 2016\nNo 3104/5", "issue_number", "book_text"),
    ("New Scientist - Issue 17", "DOUBLE ISSUE\n17-30 December 2016\nNo 3104/5", "issue_number", "not_found"),
    ("T3 - 14 May 2016", "SPECIAL ISSUE\n14 May 2016", "date", "book_text"),
    ("T3 - Issue 25", "SPECIAL ISSUE\n50 BEST GADGETS\nNo 25", "issue_number", "book_text"),
    ("T3 - Issue 25", "THE MUSIC ISSUE\n100 best songs\nIssue 25", "issue_number", "book_text"),
    ("Vogue - Issue 800", "THE SEPTEMBER ISSUE\n800 PAGES", "issue_number", "not_found"),
    ("RasPi - Issue 25", "ISSUE\n25", "issue_number", "book_text"),
    ("RasPi - Issue 26", "ISSUE\n25/26\nOctober 2016", "issue_number", "book_text"),
    ("RasPi - Issue 1412", "ISSUE\n1,412\nOctober 2016", "issue_number", "book_text"),
    ("RasPi - May 2016", "ISSUE\n25 MAY 2016", "date", "book_text"),
    ("RasPi - Issue 25", "RasPi\nISSUE\n25 MAY 2016", "issue_number", "book_text"),
    ("RasPi - 25 May 2016", "RasPi\nISSUE\n25 MAY 2016", "date", "not_found"),
    ("RasPi - Issue 25", " Issue No. \n 25 MAY 2016", "issue_number", "book_text"),
    ("RasPi - Issue 25", "ISSUE\n25 \u00a34.99", "issue_number", "book_text"),
    ("RasPi - Issue 25", "ISSUE\n25 | OCTOBER 2016", "issue_number", "book_text"),
    ("RasPi - October 2016", "ISSUE\n25 | OCTOBER 2016", "date", "book_text"),
    ("RasPi - Issue 6", "IN THIS\nISSUE\n6 News", "issue_number", "not_found")])
def test_a_line_end_after_issue_and_a_line_with_on_sale(name, page, field, status):
    assert magazine(name, page)[field] == status


def test_a_comma_inside_a_number_of_the_name_is_left_alone():
    assert set(magazine("Top 1,000 Games - October 2016", "TOP 1,000 GAMES\nOctober 2016").values()) == {
        "book_text", "matches"}
    assert magazine("T3 - 1,000 Gadgets - October 2016", "T3\n1,000 GADGETS\nOctober 2016")["other_words"] == "book_text"
    assert "other_words" not in magazine("RasPi - Issue 1,412", "RasPi Issue 1,412")


@pytest.mark.parametrize("page", ["ISSUE 26\nON SALE 12 OCTOBER 2016", "ISSUE 26\nON SALE\n12 OCTOBER 2016"])
def test_the_date_of_the_next_issue_is_not_this_date(page):
    assert magazine("RasPi - 12 October 2016", f"RasPi\n{page}")["date"] == "not_found"


@pytest.mark.parametrize("series, page, proven, other, status", [
    ("Saga", "SAGA\n12\nIN THIS ISSUE\n6 pages of letters", 12, 6, "not_found"),
    ("Amazing Spider-Man", "AMAZING SPIDER-MAN\n12\nLGY#813", 12, 813, "not_found"),
    ("Amazing Spider-Man", "AMAZING SPIDER-MAN #12 (LGY #813)", 12, 813, "not_found"),
    ("Saga", "SAGA\n12\nTO BE CONTINUED IN SAGA #13!", 12, 13, "not_found"),
    ("Saga", "SAGA\n12\nTO BE CONTINUED IN\nSAGA #13!", 12, 13, "not_found"),
    ("Saga", "SAGA #12\nSaga #13 is great", 12, 13, "uncertain"),
    ("Saga", "SAGA #12\nSAGA #13 on sale May 15", 12, 13, "not_found"),
    ("Saga", "SAGA #1 IMAGE COMICS", 1, 2, "not_found"),
    ("Saga", "SAGA, Volume 2, Number 12", 12, 2, "not_found"),
    ("Batman", "BATMAN #1 Part One: I Am Gotham", 1, 2, "not_found")])
def test_the_number_of_this_comic_issue(series, page, proven, other, status):
    assert comic(f"{series} - Issue {proven:03}", page)["number"] == "ai_reading"
    assert comic(f"{series} - Issue {other:03}", page)["number"] == status


def test_a_collected_range_names_no_issue():
    pages = ["BATMAN\nVOL. 1 I AM GOTHAM", "Originally published in single magazine form in BATMAN #1-6"]
    assert comic("Batman - Issue 001", *pages)["number"] == "not_found"
    assert comic("Batman - Volume 01", *pages)["number"] == "ai_reading"


def test_an_earlier_number_in_the_other_source_makes_a_number_uncertain():
    row = {"src": "m.pdf", "title": "RasPi - Issue 24", "dst": "Magazines/RasPi - Issue 24.pdf"}
    for sources in (([(3, "Issue 24")], [(1, "Issue 25")]), ([(1, "Issue 25")], [(3, "Issue 24")])):
        field = next(f for f in check_magazine(row, *sources) if f["field"] == "issue_number")
        assert (field["status"], field["page"], field["note"]) == ("uncertain", 3, "page 1 prints 25")
    assert statuses(check_magazine(row, [(1, "Issue 24")], [(3, "Issue 25")]))["issue_number"] == "book_text"
    same = next(f for f in check_magazine(row, [(1, "Issue 25\nIssue 24")], []) if f["field"] == "issue_number")
    assert same["note"] == "page 1 prints 25 first"
    weak = [(1, "No 10 Downing Street\nIssue 24"), (3, "Issue 24")]
    assert statuses(check_magazine(row, [(3, "Issue 24")], weak))["issue_number"] == "book_text"
    saga = {"src": "s.pdf", "title": "Saga - Issue 013", "dst": "Comics/Saga - Issue 013.pdf"}
    assert statuses(check_comic(saga, [(3, "Saga #13")], [(1, "SAGA #12")]))["number"] == "uncertain"


@pytest.mark.parametrize("page", ["1", None])
def test_a_reading_without_a_page_number_is_never_the_earlier_page(page):
    row = {"src": "m.pdf", "title": "RasPi - Issue 24", "dst": "Magazines/RasPi - Issue 24.pdf"}
    odd = [(page, "Issue 25"), (2, "RasPi")]
    assert statuses(check_magazine(row, [(3, "Issue 24")], odd))["issue_number"] == "book_text"
    odd = [(page, "Issue 24"), (2, "RasPi")]
    assert statuses(check_magazine(row, [(3, "Issue 23")], odd))["issue_number"] == "ai_reading"


def test_a_long_run_of_blank_lines_is_read_quickly():
    page = "RasPi issue" + "\n" * 100_000
    started = time.monotonic()
    assert magazine("RasPi - Issue 25", page)["issue_number"] == "not_found"
    assert comic("RasPi - Issue 025", page)["number"] == "not_found"
    assert time.monotonic() - started < 5            # under 1 s, or over a minute if each blank is tried twice


@pytest.mark.parametrize("check, folder, name", [
    (check_magazine, "Magazines", "T3 - October 2016"), (check_comic, "Comics", "Saga - Issue 012")])
def test_a_magazine_or_comic_file_name_may_hold_nothing_else(check, folder, name):
    row = {"src": "a.pdf", "title": name, "dst": f"{folder}/{name}.pdf"}
    assert check(row, [], [])[-1]["status"] == "matches"
    wrong = check(dict(row, dst=f"{folder}/{name} Wrong.pdf"), [], [])[-1]
    assert (wrong["status"], wrong["note"]) == ("differs", "the name is not the same as the title")


def test_check_row_picks_the_kind_and_skips_other_rows():
    base = {"src": "a.pdf", "dst": "Books/A.pdf", "title": "A", "author": ""}
    assert check_row(dict(base, action="review"), [], []) is None
    assert check_row(dict(base, action="clean", src="a.mobi"), [], []) is None
    assert check_row(dict(base, action="clean"), [], [])["kind"] == "book"            # no type
    assert check_row(dict(base, action="clean", type="unknown"), [], [])["kind"] == "book"
    assert check_row(dict(base, action="clean", type="comic"), [], [])["kind"] == "comic"


def test_unproven_names_each_failing_field():
    check = {"src": "a.pdf", "kind": "book", "fields": [
        {"field": "title", "value": "A", "status": "book_text", "page": 1},
        {"field": "author", "value": "Ann Lee", "status": "not_found", "page": None},
        {"field": "file_name", "value": "x", "status": "differs"}]}
    assert unproven(check) == ["author Ann Lee", "file_name"]


def numbered_pdf(path, count, password=None):
    with pymupdf.open() as doc:
        for n in range(1, count + 1):
            doc.new_page().insert_text((30, 40), f"page {n}")
        doc.save(path, **({"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password} if password else {}))
    return path


def epub_with_sections(tmp_path, bodies):
    """An EPUB with one XHTML spine member per body, each body written as given."""
    items = "".join(f'<item id="s{n}" href="s{n}.xhtml" media-type="application/xhtml+xml"/>'
                    for n in range(1, len(bodies) + 1))
    spine = "".join(f'<itemref idref="s{n}"/>' for n in range(1, len(bodies) + 1))
    opf = ('<?xml version="1.0" encoding="utf-8"?>'
           '<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uid" version="2.0">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title>'
           '<dc:identifier id="uid">abc</dc:identifier><dc:language>en</dc:language></metadata>'
           f'<manifest>{items}</manifest><spine>{spine}</spine></package>')
    path = tmp_path / "sections.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OPS/main.opf", opf)
        for n, body in enumerate(bodies, 1):
            if isinstance(body, bytes):                      # raw bytes: no declaration is added
                z.writestr(f"OPS/s{n}.xhtml", body)
                continue
            whole = body.lstrip().startswith("<html")        # a whole document is written as given
            z.writestr(f"OPS/s{n}.xhtml", '<?xml version="1.0" encoding="utf-8"?>' + (body if whole else
                       f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>'))
    return path


def test_pdf_reads_first_ten_and_last_three(tmp_path):
    pages = pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 20))
    assert [(n, text.strip()) for n, text in pages] == [(n, f"page {n}") for n in [*range(1, 11), 18, 19, 20]]


def test_short_pdf_reads_each_page_once(tmp_path):
    assert [n for n, _ in pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 1))] == [1]
    assert [n for n, _ in pdf_pages_text(numbered_pdf(tmp_path / "b.pdf", 12))] == list(range(1, 13))


def test_protected_pdf_is_refused(tmp_path):
    with pytest.raises(ValueError, match="password protected"):
        pdf_pages_text(numbered_pdf(tmp_path / "a.pdf", 2, password="x"))


def test_epub_reads_first_five_and_last_three_sections(tmp_path):
    book = epub_with_sections(tmp_path, [f"<p>section {n}</p>" for n in range(1, 10)])
    assert [(n, text.strip()) for n, text in epub_pages_text(book)] == [
        (n, f"section {n}") for n in [1, 2, 3, 4, 5, 7, 8, 9]]


def test_broken_or_picture_only_section_is_empty_text(tmp_path):
    book = epub_with_sections(tmp_path, ["<p>Dune", '<img src="cover.jpg"/><script>x</script>', "<p>Frank Herbert</p>"])
    assert [text.strip() for _, text in epub_pages_text(book)] == ["Dune", "", "Frank Herbert"]


def test_readings_come_from_cited_pages():
    row = {"src": "a.pdf", "evidence": [{"source": "filename", "value": "a"},
           {"source": "rendered_page", "page": 2, "text": "SAGA\n12"}, {"source": "rendered_page", "page": 3},
           {"source": "rendered_page", "page": 4, "text": "  "}]}
    assert readings(row) == [(2, "SAGA\n12")]
    row["evidence"].append({"source": "rendered_page", "page": 5, "text": 7})
    with pytest.raises(ValueError, match="page reading must be text: a.pdf page 5"):
        readings(row)


def test_readings_ignore_evidence_that_is_not_a_citation():
    assert readings({"src": "a.pdf", "evidence": None}) == []
    assert readings({"src": "a.pdf", "evidence": ["note", 3, {"source": "rendered_page", "page": 1, "text": "DUNE"}]}) == [(1, "DUNE")]


def previewed(run, expect=0):
    code, text = call(preview, "--run-dir", run.run, expect=expect)
    return read(run.run / "preview.json"), text


def edit(run, **changes):
    row = read(run.man)[0]; row.update(changes)
    run.man.write_text(json.dumps([row]), encoding="utf-8")


def test_unproven_title_blocks_the_preview_until_a_reason_is_recorded(tmp_path):
    run = Run(tmp_path, "r", title="Wrong Title", body="A Real Book by Some Author")
    record, _ = previewed(run, expect=1)
    assert any(c.startswith(f"Title not proven: {run.row['src']}: title") for c in record["conflicts"])
    edit(run, title_reason="Title page is artwork; confirmed from the cover picture")
    record, _ = previewed(run)
    assert record["payload"]["title_checks"][0]["fields"][0]["status"] == "not_found"
    assert record["rows"][0]["proposed"]["title_reason"].startswith("Title page is artwork")


def test_title_printed_in_the_book_passes(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    record, _ = previewed(run)
    assert unproven(record["payload"]["title_checks"][0]) == []


def test_a_page_reading_proves_a_scanned_title(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="x")
    call(render_pages, run.src, "--source-path", run.row["src"], "--pages", "1", "-o", run.run / "pages")
    edit(run, evidence=[{"source": "rendered_page", "page": 1, "text": "DUNE\nSome Author"}])
    fields = previewed(run)[0]["payload"]["title_checks"][0]["fields"]
    assert {f["status"] for f in fields if f["field"] != "file_name"} == {"ai_reading"}


def test_title_reason_must_be_text(tmp_path):
    run = Run(tmp_path, "r"); edit(run, title_reason=5)
    assert "title_reason must be text" in call(preview, "--run-dir", run.run, expect=2)[1]


def test_unreadable_source_is_one_conflict_not_a_crash(tmp_path, monkeypatch):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    monkeypatch.setattr(preview, "pdf_pages_text", lambda path: (_ for _ in ()).throw(ValueError("PDF is password protected")))
    record, text = previewed(run, expect=1)
    assert f"Cannot read {run.row['src']} for the title check: PDF is password protected" in record["conflicts"]
    assert "Traceback" not in text and len(record["rows"]) == 1


def test_a_reading_that_is_not_text_is_a_conflict(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    call(render_pages, run.src, "--source-path", run.row["src"], "--pages", "1", "-o", run.run / "pages")
    edit(run, evidence=[{"source": "rendered_page", "page": 1, "text": 7}])
    assert any("page reading must be text" in c for c in previewed(run, expect=1)[0]["conflicts"])


@pytest.mark.parametrize("reading", ["DUNE\r\nSome Author", "DUNE\rSome Author", "DUNE\nSome Author"])
def test_line_ends_in_a_reading_do_not_block_approval(tmp_path, reading):
    run = Run(tmp_path, "r", title="Dune", body="x")
    edit(run, evidence=[{"source": "rendered_page", "page": 1, "text": reading}], title_reason="a\r\nb")
    run.approve()
    assert (run.run / "approved.json").is_file()


def test_an_approval_made_before_this_change_still_applies(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author"); run.approve()
    approval = read(run.run / "approved.json")
    del approval["payload"]["title_checks"]                     # what an older version recorded
    approval["digest"] = plan_digest(approval["payload"])
    (run.run / "approved.json").write_text(json.dumps(approval), encoding="utf-8")
    call(apply, run.man)
    assert run.dst.is_file()


def test_an_approval_without_the_lines_beside_a_title_renders_and_applies(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune\n<i>Messiah</i>\nSome Author"); run.approve()
    record, approval = read(run.run / "preview.json"), read(run.run / "approved.json")
    assert (": found in book text, page 1: &quot;Dune&quot;, line below &quot;&lt;i&gt;Messiah&lt;/i&gt;&quot;</li>"
            in html_preview(record))
    for check in (record["rows"][0]["title_check"], approval["payload"]["title_checks"][0]):
        del check["fields"][0]["below"]                         # what an older version recorded
    assert ": found in book text, page 1: &quot;Dune&quot;</li>" in html_preview(record)
    approval["digest"] = plan_digest(approval["payload"])
    (run.run / "approved.json").write_text(json.dumps(approval), encoding="utf-8")
    call(apply, run.man)
    assert run.dst.is_file()


def test_a_changed_title_check_invalidates_the_approval(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author"); run.approve()
    approval = read(run.run / "approved.json")
    approval["payload"]["title_checks"][0]["fields"][0]["status"] = "ai_reading"
    (run.run / "approved.json").write_text(json.dumps(approval), encoding="utf-8")
    assert "plan changed" in call(apply, run.man, expect=None)[1]


def test_a_cleaned_pdf_without_a_picture_blocks_the_preview(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author", render=False)
    record, _ = previewed(run, expect=1)
    assert f"No page picture: {run.row['src']}. Render a page before approval." in record["conflicts"]
    call(render_pages, "--inventory", run.inv, "--source", run.src.parent, "-o", run.run / "pages")
    assert not previewed(run)[0]["conflicts"]


def test_preview_page_shows_pictures_results_and_readings(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune")
    edit(run, type="book", title_reason="Author is on the spine only",
         evidence=[{"source": "rendered_page", "page": 1, "text": "<b>DUNE</b>"}])
    previewed(run)
    page = (run.run / "reports" / "preview.html").read_text(encoding="utf-8")
    assert 'alt="Page 1" loading="lazy"' in page and "page%20001.png" in page     # the address is URL-quoted
    assert 'title &quot;Dune&quot;: found in book text, page 1' in page
    assert 'author &quot;Some Author&quot;: not found' in page
    assert "AI page reading, page 1" in page and "&lt;b&gt;DUNE&lt;/b&gt;" in page and "<b>DUNE" not in page
    assert "Type: book" in page and "Author is on the spine only" in page


def test_preview_page_shows_the_printed_line_escaped_and_an_uncertain_result(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="x")
    call(render_pages, run.src, "--source-path", run.row["src"], "--pages", "1", "-o", run.run / "pages")
    edit(run, evidence=[{"source": "rendered_page", "page": 1, "text": "Dune <i>Messiah</i>\nSome Author"}])
    record, _ = previewed(run, expect=1)
    assert any(f"title ({LONGER})" in conflict for conflict in record["conflicts"])
    edit(run, title_reason="Seen on the cover")                  # a reason settles it, as for not_found
    record, _ = previewed(run)
    page = (run.run / "reports" / "preview.html").read_text(encoding="utf-8")
    assert (f"title &quot;Dune&quot;: uncertain, page 1 ({LONGER}): "
            "&quot;Dune &lt;i&gt;Messiah&lt;/i&gt;&quot;") in page
    assert "author &quot;Some Author&quot;: found in AI page reading, page 1: &quot;Some Author&quot;" in page
    assert "<i>" not in page
    record["rows"][0]["title_check"]["fields"][0]["note"] = "<u>note</u>"
    assert "(&lt;u&gt;note&lt;/u&gt;)" in html_preview(record) and "<u>" not in html_preview(record)


def test_preview_page_renders_a_record_from_before_this_change():
    old = {"digest": "d", "counts": {}, "conflicts": [], "space": [],
           "payload": {"config": {"source": "s", "output": "o", "archive_mode": "retain", "done": None}},
           "rows": [{"src": "a.pdf", "dst": "Books/A.pdf", "action": "clean", "reason": "", "keeper_src": None,
                     "before": {}, "proposed": {}, "isbn_candidates": [], "accepted_isbn": "", "evidence": [],
                     "original": "s/a.pdf", "source_sha256": "0" * 64}]}
    assert "Books/A.pdf" in html_preview(old)


# Found by the review of the whole branch.

def test_magazine_name_without_a_separator_is_still_checked():
    row = {"src": "m.pdf", "dst": "Magazines/Totally Wrong.pdf", "title": "Totally Wrong", "type": "magazine"}
    assert statuses(check_magazine(row, [(1, "Cooking weekly")], []))["masthead"] == "not_found"
    wired = dict(row, title="Wired UK", dst="Magazines/Wired UK.pdf")
    assert statuses(check_magazine(wired, [(1, "WIRED UK edition")], []))["masthead"] == "book_text"


def test_magazine_and_comic_authors_are_checked():
    comic = {"src": "c.pdf", "dst": "Comics/Saga (2016).pdf", "title": "Saga (2016)", "type": "comic",
             "author": "Wrong Person", "action": "clean"}
    assert unproven(check_row(comic, [(1, "SAGA 2016 Real Person")], [])) == ["author Wrong Person"]
    magazine = {"src": "m.pdf", "dst": "Magazines/T3 - October 2016.pdf", "title": "T3 - October 2016",
                "type": "magazine", "authors": ["Wrong Person"], "action": "clean"}
    assert unproven(check_row(magazine, [(1, "T3 October 2016")], [])) == ["author Wrong Person"]


def test_epub_head_title_is_not_book_text(tmp_path):
    book = epub_with_sections(tmp_path, [
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Some Wrong Title</title>'
        '<style>p{color:red}</style></head><body><p>Chapter One</p></body></html>'])
    assert [text.strip() for _, text in epub_pages_text(book)] == ["Chapter One"]


def test_epub_blocks_do_not_run_together(tmp_path):
    book = epub_with_sections(tmp_path, ["<h1>The Hobbit</h1><p>J. R. R. <b>Tol</b>kien</p><p>one<br/>two</p>"])
    pages = epub_pages_text(book)
    assert find_run("The Hobbit", pages) == 1 and find_words("J. R. R. Tolkien", pages) == 1
    assert find_run("one two", pages) == 1 and find_run("Hobbit J", pages) == 1


def test_author_in_a_script_without_spaces():
    assert find_words("村上春樹", [(1, "ノルウェイの森　村上春樹著　講談社")]) == 1
    assert find_words("村上春樹", [(1, "ノルウェイの森")]) is None


def test_comic_issue_is_not_proven_by_a_volume_number():
    issue = {"src": "s.pdf", "dst": "Comics/Saga - Issue 003.pdf", "title": "Saga - Issue 003", "type": "comic"}
    volume = dict(issue, title="Saga - Volume 03", dst="Comics/Saga - Volume 03.pdf")
    assert statuses(check_comic(issue, [(1, "SAGA Vol. 3")], []))["number"] == "not_found"
    assert statuses(check_comic(issue, [(1, "SAGA"), (2, "Issue #3")], []))["number"] == "book_text"
    assert statuses(check_comic(issue, [(1, "SAGA\n3")], []))["number"] == "book_text"
    assert statuses(check_comic(volume, [(1, "SAGA"), (2, "Vol. 3")], []))["number"] == "book_text"
    assert statuses(check_comic(volume, [(1, "SAGA Issue 3")], []))["number"] == "not_found"


def test_odd_digits_and_types_do_not_raise():
    row = {"src": "m.pdf", "dst": "Magazines/T3 - 1 October 2016.pdf", "title": "T3 - 1 October 2016",
           "type": "magazine"}
    assert statuses(check_magazine(row, [(1, "T3 \u1369 October 2016")], []))["date"] == "not_found"
    comic = {"src": "s.pdf", "dst": "Comics/Saga - Issue 001.pdf", "title": "Saga - Issue 001", "type": "comic"}
    assert statuses(check_comic(comic, [(1, "SAGA \u1369")], []))["number"] == "not_found"
    listed = {"src": "a.pdf", "dst": "Books/A.pdf", "title": "A", "action": "clean", "type": ["comic"]}
    assert check_row(listed, [], [])["kind"] == "book"


def test_a_copy_only_pdf_or_epub_is_checked_like_a_clean_one():
    row = {"src": "a.pdf", "dst": "Books/Wrong Author - Wrong Title.pdf", "title": "Wrong Title",
           "author": "Wrong Author", "action": "copy_only"}
    assert unproven(check_row(row, [(1, "Dune by Frank Herbert")], [])) == ["title", "author Wrong Author"]
    assert check_row(dict(row, src="a.epub"), [], []) is not None
    assert check_row(dict(row, src="a.mobi"), [], []) is None


def test_a_copy_only_pdf_needs_a_reason_and_a_picture(tmp_path):
    run = Run(tmp_path, "r", title="Wrong Title", body="Dune by Frank Herbert", render=False)
    edit(run, action="copy_only")
    conflicts = previewed(run, expect=1)[0]["conflicts"]
    assert any(c.startswith(f"Title not proven: {run.row['src']}: title") for c in conflicts)
    assert f"No page picture: {run.row['src']}. Render a page before approval." in conflicts


def test_epub_title_must_be_in_the_visible_text(tmp_path):
    book = epub_with_sections(tmp_path, [
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Dune</title></head>'
        '<body><h1>Emma</h1><p>Jane Austen</p></body></html>'])
    row = {"src": book.name, "dst": "Books/Jane Austen - Dune.epub", "title": "Dune", "authors": ["Jane Austen"],
           "action": "clean"}
    check, problems = preview.title_check(book.parent, row)
    assert problems == [f"Title not proven: {book.name}: title. Correct the row or record title_reason."]
    check, problems = preview.title_check(book.parent, dict(row, title="Emma", dst="Books/Jane Austen - Emma.epub"))
    assert problems == [] and unproven(check) == []


# Found by the review of the fixes above.

def test_epub_title_listed_only_under_other_books_blocks_the_preview(tmp_path):
    source, run = tmp_path / "src", tmp_path / "run"
    source.mkdir()
    book = epub_with_sections(source, ["<h1>DUNE</h1><p>Frank Herbert</p>",
                                       "<p>Also by Frank Herbert</p><p>Dune Messiah</p>"])
    call(inventory, source, "--run-dir", run, "--output-root", tmp_path / "out", "--archive-mode", "retain")
    row = {"src": book.name, "dst": "Books/Frank Herbert - Dune Messiah.epub", "title": "Dune Messiah",
           "authors": ["Frank Herbert"], "author": "Frank Herbert", "action": "clean", "reason": "x",
           "source_sha256": read(run / "inventory.json")[0]["sha256"]}
    (run / "manifest.json").write_text(json.dumps([row]), encoding="utf-8")
    call(preview, "--run-dir", run, expect=1)
    assert any(f"title ({OTHERS})" in conflict for conflict in read(run / "preview.json")["conflicts"])


def test_magazine_words_beyond_masthead_date_and_issue_are_checked():
    name = "T3 - Totally Made Up Special - October 2016 (UK)"
    row = {"src": "t3.pdf", "dst": f"Magazines/{name}.pdf", "title": name, "type": "magazine"}
    fields = statuses(check_magazine(row, [(1, "T3 October 2016")], []))
    assert (fields["masthead"], fields["date"], fields["other_words"]) == ("book_text", "book_text", "not_found")
    printed = [(1, "T3 October 2016"), (2, "A totally made-up special")]
    assert statuses(check_magazine(row, printed, []))["other_words"] == "book_text"
    guide = "PC - How-To Guide - October 2016"                      # many fonts give a visible hyphen as U+00AD
    row = dict(row, title=guide, dst=f"Magazines/{guide}.pdf")
    words = next(f for f in check_magazine(row, [(1, "PC How\u00adTo Guide")], []) if f["field"] == "other_words")
    assert (words["status"], words.get("note")) == ("book_text", LOOSE)
    plain = "RasPi - Issue 25 (2016, UK)"
    row = {"src": "r.pdf", "dst": f"Magazines/{plain}.pdf", "title": plain, "type": "magazine"}
    assert "other_words" not in statuses(check_magazine(row, [], []))


def test_magazine_name_without_a_separator_keeps_date_and_country_out_of_the_masthead():
    name = "Wired (October 2016, UK)"
    row = {"src": "w.pdf", "dst": f"Magazines/{name}.pdf", "title": name, "type": "magazine"}
    fields = check_magazine(row, [(1, "WIRED"), (3, "October 2016")], [])
    assert [(f["field"], f["value"], f["status"]) for f in fields] == [
        ("masthead", "wired", "book_text"), ("date", "October 2016", "book_text"), ("file_name", name, "matches")]


def test_a_picture_of_a_pdf_with_no_page_count_is_ignored_not_fatal(tmp_path):
    source, run = tmp_path / "src", tmp_path / "run"
    source.mkdir()
    for name in ("good.pdf", "bad.pdf"):
        pdf(source / name, "Dune")
    call(inventory, source, "--run-dir", run, "--output-root", tmp_path / "out", "--archive-mode", "retain")
    call(render_pages, "--inventory", run / "inventory.json", "--source", source, "-o", run / "pages")
    items = read(run / "inventory.json")
    for item in items:                                       # as if inventory could not read bad.pdf
        if item["path"] == "bad.pdf":
            item.update(pages=None, metadata_error="damaged")
    (run / "inventory.json").write_text(json.dumps(items), encoding="utf-8")
    entries = [{"src": item["path"], "source_sha256": item["sha256"]} for item in items]
    assert [record["src"] for record in preview.visual_evidence(run, entries)] == ["good.pdf"]


def test_epub_section_without_a_declared_encoding_is_read_as_utf8(tmp_path):
    book = epub_with_sections(tmp_path, [
        "<html><body><p>Les Mis\u00e9rables</p><p>\u6751\u4e0a\u6625\u6a39</p></body></html>".encode("utf-8"),
        "<html><body><p>Caf\u00e9 Society</p></body></html>".encode("utf-16")])
    pages = epub_pages_text(book)
    assert find_run("Les Mis\u00e9rables", pages) == 1 and find_words("\u6751\u4e0a\u6625\u6a39", pages) == 1
    assert find_run("Caf\u00e9 Society", pages) == 2


def test_epub_hidden_text_and_ruby_readings_are_not_book_text(tmp_path):
    book = epub_with_sections(tmp_path, [
        '<p hidden="hidden">Dune</p><p style="display: none">Frank Herbert</p><p>Emma</p>',
        "<p><ruby>\u6751\u4e0a<rt>\u3080\u3089\u304b\u307f</rt></ruby>"
        "<ruby>\u6625\u6a39<rp>(</rp><rt>\u306f\u308b\u304d</rt><rp>)</rp></ruby></p>"])
    pages = epub_pages_text(book)
    assert find_run("Dune", pages) is None and find_words("Frank Herbert", pages) is None
    assert find_run("Emma", pages) == 1 and find_words("\u6751\u4e0a\u6625\u6a39", pages) == 2


def test_a_one_character_name_proves_nothing():
    assert find_words("\u738b", [(1, "\u738b\u56fd\u306e\u7269\u8a9e")]) is None


def test_comic_bare_number_must_stand_on_its_own_line():
    issue = {"src": "s.pdf", "dst": "Comics/Saga - Issue 003.pdf", "title": "Saga - Issue 003", "type": "comic"}
    for text in ("SAGA $3.99", "SAGA Book 3", "SAGA Chapter 3", "SAGA 3 of 6"):
        assert statuses(check_comic(issue, [(1, text)], []))["number"] == "not_found", text
    assert statuses(check_comic(issue, [(1, "SAGA\n 03 \nImage Comics")], []))["number"] == "book_text"


def test_a_comic_archive_is_checked_from_its_readings_without_opening_it(tmp_path):
    row = {"src": "Saga.cbz", "dst": "Comics/Saga (2016).cbz", "title": "Saga (2016)", "type": "comic",
           "action": "clean", "evidence": [{"source": "rendered_page", "page": 1, "text": "SAGA\n2016"}]}
    assert is_checked(row) and is_checked(dict(row, src="Saga.CBR", action="copy_only"))
    assert not is_checked(dict(row, action="review"))
    check, problems = preview.title_check(tmp_path, row)          # Saga.cbz does not exist: it is not opened
    assert problems == [] and statuses(check["fields"]) == {"series": "ai_reading", "year": "ai_reading",
                                                           "file_name": "matches"}


# A write that cannot work is found before approval.

def test_a_control_character_is_one_conflict_that_names_the_field(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    edit(run, publisher="Pub\x0bX")
    assert previewed(run, expect=1)[0]["conflicts"] == ["a.pdf: publisher holds a control character"]
    edit(run, action="copy_only")                             # nothing is written to a copy
    assert previewed(run)[0]["conflicts"] == []


def test_a_name_the_system_cannot_store_is_one_conflict(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    edit(run, dst="Books/" + "x" * 252 + ".pdf", title_reason="fixture")
    assert previewed(run, expect=1)[0]["conflicts"] == ["a.pdf: output name is longer than this system allows"]


def test_a_metadata_write_that_fails_is_one_conflict_and_a_copy_is_not_tried(tmp_path, monkeypatch):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    tried = []

    def refuse(path, entry):
        tried.append(path.name)
        raise ValueError("ambiguous EPUB creator remapping")

    monkeypatch.setattr(preview, "trial_write", refuse)
    assert previewed(run, expect=1)[0]["conflicts"] == [
        "Cannot write metadata: a.pdf: ambiguous EPUB creator remapping. "
        "Correct the row, or use review or copy_only."]
    edit(run, action="copy_only")
    assert previewed(run)[0]["conflicts"] == [] and tried == ["a.pdf"]


def test_a_plan_approved_with_a_value_that_preview_now_refuses_still_applies_and_resumes(tmp_path, monkeypatch):
    run = Run(tmp_path, "r", "retain", title="Dune", body="Dune by Some Author")
    edit(run, publisher="Pub\x85X")
    with monkeypatch.context() as older:
        older.setattr(preview, "control_field", lambda row: None)
        run.approve()
    assert previewed(run, expect=1)[0]["conflicts"] == ["a.pdf: publisher holds a control character"]
    call(apply, run.man)
    assert run.recover("resume")[0] == 0 and run.dst.is_file()


@pytest.mark.skipif(not preflight.long_paths_allowed(), reason="Windows long paths are off")
def test_a_name_as_long_as_the_system_allows_is_cleaned(tmp_path):
    run = Run(tmp_path, "r", "retain", title="Dune", body="Dune by Some Author")
    name = "Some Author - Dune " + "x" * 232 + ".pdf"
    assert len(name) == 255
    edit(run, dst=f"Books/{name}", title_reason="fixture")
    run.dst = run.base / "Output" / "Books" / name
    run.publish()
    assert run.dst.is_file() and read(run.rep)[0]["ok"]


def test_a_damaged_epub_member_is_one_conflict(tmp_path):
    source, run = tmp_path / "src", tmp_path / "run"
    source.mkdir()
    book = make_epub(source)
    book.write_bytes(book.read_bytes().replace(b"image data", b"other data"))
    call(inventory, source, "--run-dir", run, "--output-root", tmp_path / "out", "--archive-mode", "retain")
    call(build_manifest, run / "inventory.json", "-o", run / "manifest.json")
    rows = read(run / "manifest.json")
    rows[0]["title_reason"] = "fixture"
    (run / "manifest.json").write_text(json.dumps(rows), encoding="utf-8")
    call(preview, "--run-dir", run, expect=1)
    conflict, = read(run / "preview.json")["conflicts"]
    assert conflict.startswith("Cannot write metadata: in.epub: Bad CRC-32")


def test_a_value_xml_cannot_hold_is_one_conflict(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    edit(run, publisher="Pub\uffffX")
    assert previewed(run, expect=1)[0]["conflicts"] == ["a.pdf: publisher holds a control character"]


PATH_CONFLICT = "a.pdf: output path is longer than this system allows. Use a shorter name or output folder."


@pytest.mark.parametrize("action, folder", [("clean", "Books"), ("copy_only", "Books"), ("review", "_REVIEW")])
def test_whole_path(tmp_path, monkeypatch, action, folder):
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    # Apply copies to <folder>/.pdf-cleanup-xxxxxxxx/<name>, which may hold 259 characters.
    room = 259 - len(str(run.base / "Output" / folder / ".pdf-cleanup-xxxxxxxx")) - 1
    inside, over = ("x" * (size - 4) + ".pdf" for size in (room, room + 1))
    for allowed, name, expected in ((False, inside, []), (False, over, [PATH_CONFLICT]), (True, over, [])):
        monkeypatch.setattr(preflight, "long_paths_allowed", lambda: allowed)
        edit(run, action=action, dst=f"{folder}/{name}", title_reason="fixture")
        assert previewed(run, expect=int(bool(expected)))[0]["conflicts"] == expected


def test_stage_paths_are_the_ones_apply_creates(tmp_path):
    source = tmp_path / "a.pdf"
    source.write_bytes(b"x")
    for name in ("b.pdf", "a much longer name than the marker.pdf"):
        target = tmp_path / "out" / name
        with publish.staged_copy(source, target) as stage:
            temp = _sibling_temp(stage.path)
            made = [*stage.path.parent.iterdir()]
            temp.unlink()
        assert max(len(str(path)) for path in made) == max(len(str(path)) for path in publish.stage_paths(target))


def test_an_approved_plan_is_not_held_to_the_path_limit(tmp_path, monkeypatch):
    run = Run(tmp_path, "r", "retain", title="Dune", body="Dune by Some Author")
    run.approve()
    monkeypatch.setattr(preflight, "long_paths_allowed", lambda: False)
    monkeypatch.setattr(preflight, "MAX_PATH_LENGTH", 10)
    assert previewed(run, expect=1)[0]["conflicts"] == [PATH_CONFLICT]
    call(apply, run.man)
    assert run.recover("resume")[0] == 0 and run.dst.is_file()


def held(before, **changes):
    """What trial_write returns for a file that holds before and gets changes."""
    return {"before": before, "after": {**before, **changes}}


def test_effects_say_what_happens_to_each_value():
    row = {"src": "a.pdf", "action": "clean", "title": "T", "author": "", "date": "2016-03"}
    old = {"title": ["Old"], "author": ["designer7"], "publisher": [], "date": ["2001"]}
    assert effects(row, held(old, title=["T"])) == {
        "written": {"title": "T"}, "kept": {"author": "designer7", "date": "2001"},
        "not_written": {"date": "2016-03"}}
    assert effects(dict(row, action="review"), None) == {
        "written": {}, "kept": {}, "not_written": {"title": "T", "date": "2016-03"}}
    assert effects(dict(row, remove=["author"]), held(old, title=["T"], author=[]))["written"] == {
        "title": "T", "author": "(removed)"}
    assert effects(dict(row, publisher=" "), held({"publisher": ["P"]}, publisher=[]))["written"] == {
        "title": "T", "publisher": "(removed)"}               # whatever emptied it


@pytest.mark.parametrize("src, not_written", [
    ("a.pdf", {"date"}), ("a.epub", {"keywords", "issn"}), ("a.mobi", {"issn"}), ("a.azw3", {"issn"})])
def test_effects_know_the_fields_of_each_format(src, not_written):
    values = {"title": "T", "author": "A; B", "publisher": "P", "date": "2016", "subject": "S", "keywords": "k",
              "isbn": "0-486-24898-4", "issn": ["0317-8471", "0737-8939"]}
    shown = dict(values, isbn="9780486248981", issn="0317-8471; 0737-8939")
    result = effects({"src": src, "action": "clean", **values}, None)
    assert result == {"written": {key: value for key, value in shown.items() if key not in not_written},
                      "kept": {}, "not_written": {key: shown[key] for key in not_written}}


def test_effects_show_each_tag_once():
    row = {"src": "a.pdf", "action": "clean", "keywords": "New; OLD", "keyword_mode": "merge", "issn": ["0317-8471"]}
    after = held({"keywords": ["old", "x"]}, keywords=["old", "x", "New", "ISSN 0317-8471"])
    assert effects(row, after) == {"written": {"keywords": "old; New", "issn": "0317-8471"},
                                   "kept": {"keywords": "x"}, "not_written": {}}
    erased = held({"keywords": ["old", "x"]}, keywords=["ISSN 0317-8471"])
    assert effects(dict(row, keywords="", keyword_mode="replace"), erased)["written"] == {
        "issn": "0317-8471", "keywords": "(removed)"}


def test_effects_read_the_epub_title_from_its_parts():
    row = {"src": "a.epub", "action": "clean", "main_title": "Dune", "subtitle": "Part One"}
    assert effects(row, None)["written"] == {"title": "Dune: Part One"}
    file = held({"title": ["Old"], "subtitle": ["Sub"]}, title=["Dune"], subtitle=["Part One"])
    assert effects(row, file) == {"written": {"title": "Dune", "subtitle": "Part One"}, "kept": {},
                                  "not_written": {}}


def page_values(run_dir):
    """The effects of the one row, as sets of single values. The page shows each value, escaped."""
    row, = read(run_dir / "preview.json")["rows"]
    page = (run_dir / "reports" / "preview.html").read_text(encoding="utf-8")
    groups = {}
    for group in ("written", "kept"):
        for field, value in row["effects"][group].items():
            assert f"<br>{field}: {html.escape(value)}" in page
            groups[group, field] = set(value.split("; "))
    return groups


def shown_and_stored(groups, stored):
    """Every value of the output is shown, and every shown value is in the output."""
    shown = {}
    for (_, field), values in groups.items():
        shown.setdefault(field, set()).update(values)
    assert shown == {field: set(values) for field, values in stored.items() if values}


def approve_apply(run_dir):
    call(preview, "--run-dir", run_dir)
    call(preview, "--run-dir", run_dir, "--approve", read(run_dir / "preview.json")["digest"])
    call(apply, run_dir / "manifest.json")


def test_every_value_of_a_written_pdf_is_on_the_page(tmp_path, monkeypatch):
    import pikepdf
    import test_review_regressions as regressions

    def two_stores(path, *_):
        pdf(path, "Dune", "Dune\nInfo Person\nX One\nX Two", "a; b")
        with pikepdf.open(path, allow_overwriting_input=True) as doc:
            doc.docinfo["/Author"], doc.docinfo["/Subject"] = "Info Person", "Info subject"
            with doc.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as xmp:
                xmp.update({"dc:title": "Old <XMP>", "dc:creator": ["X One", "X Two"], "dc:description": "XMP subject",
                            "pdf:Keywords": "c; b", "dc:publisher": ["P1", "P2"], "dc:date": ["2001"],
                            "dc:identifier": "urn:isbn:9783945749401"})
            doc.save(path)

    monkeypatch.setattr(regressions, "pdf", two_stores)
    for name, title, extra in (("blank", "", {}), ("filled", "Dune", {"publisher": "New House", "keywords": "k; B"})):
        run = Run(tmp_path, name, "retain")
        edit(run, author="", authors=[], title=title, isbn="", dst="Books/Dune.pdf", title_reason="fixture",
             action="clean", **extra)
        approve_apply(run.run)
        groups = page_values(run.run)
        info, xmp, _ = read_pdf_stores(run.base / "Output" / "Books" / "Dune.pdf")
        tags = [tag for store in (info, xmp) for tag in store["keywords"].split("; ")]
        shown_and_stored(groups, {
            "title": [info["title"], xmp["title"]], "author": [info["author"], *xmp["author"]],
            "subject": [info["subject"], xmp["subject"]], "keywords": tags, "publisher": xmp["publisher"],
            "date": xmp["date"], "isbn": [value.removeprefix("urn:isbn:") for value in xmp["dc:identifier"]]})
        assert not groups.get(("written", "keywords"), set()) & groups["kept", "keywords"]
        assert groups["kept", "subject"] == {"Info subject", "XMP subject"}


FULL_OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="u" version="3.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="u">x-1</dc:identifier>
<dc:title id="t">Reading</dc:title><meta refines="#t" property="title-type">main</meta>
<dc:title id="s">Wrong Subtitle</dc:title><meta refines="#s" property="title-type">subtitle</meta>
<dc:title>Another Title</dc:title><dc:language>en</dc:language>
<dc:creator>Ann Lee</dc:creator><dc:creator>Bob Ray</dc:creator>
<dc:publisher>P1</dc:publisher><dc:publisher>P2</dc:publisher><dc:date>2001</dc:date><dc:date>2002</dc:date>
<dc:subject>S1</dc:subject><dc:subject>S2</dc:subject><dc:identifier>urn:isbn:9780486248981</dc:identifier>
</metadata><manifest><item id="chapter" href="chapter.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="chapter"/></spine></package>"""


@pytest.mark.parametrize("changes, kept", [
    ({"title": "Reading", "publisher": "New House", "subject": "New Subject", "date": "2020",
      "isbn": "9783945749401", "isbn_reason": "fixture"},
     {"title": {"Another Title"}, "subtitle": {"Wrong Subtitle"}, "author": {"Ann Lee", "Bob Ray"},
      "publisher": {"P2"}, "subject": {"S2"}, "date": {"2002"}, "isbn": {"9780486248981"}}),
    ({"title": "Reading: Content", "main_title": "Reading", "subtitle": "Content", "author": "Cy Coe"},
     {"title": {"Another Title"}, "publisher": {"P1", "P2"}, "subject": {"S1", "S2"}, "date": {"2001", "2002"},
      "isbn": {"9780486248981"}})])
def test_every_value_of_a_written_epub_is_on_the_page(tmp_path, changes, kept):
    source, run = tmp_path / "src", tmp_path / "run"
    source.mkdir()
    make_epub(source, FULL_OPF)
    call(inventory, source, "--run-dir", run, "--output-root", tmp_path / "out", "--archive-mode", "retain")
    call(build_manifest, run / "inventory.json", "-o", run / "manifest.json")
    row = read(run / "manifest.json")[0]
    for key in ("authors", "main_title", "subtitle"):
        row.pop(key, None)
    row.update(action="clean", author="", isbn="", dst="Books/Reading.epub", title_reason="fixture")
    row.update(changes)
    (run / "manifest.json").write_text(json.dumps([row]), encoding="utf-8")
    approve_apply(run)
    groups = page_values(run)
    assert {field: values for (group, field), values in groups.items() if group == "kept"} == kept
    with zipfile.ZipFile(tmp_path / "out" / "Books" / "Reading.epub") as archive:
        root = etree.fromstring(archive.read("OPS/main.opf"))
    stored = {}
    for element in root.iter("{http://purl.org/dc/elements/1.1/}*"):
        field = etree.QName(element).localname
        field = {"creator": "author", "identifier": "isbn"}.get(field, field)
        if element.get("id") == "s":
            field = "subtitle"
        if field != "language" and element.get("id") != "u":
            stored.setdefault(field, []).append(element.text.removeprefix("urn:isbn:"))
    shown_and_stored(groups, stored)


def test_every_tag_of_a_written_comic_is_on_the_page(tmp_path):
    from comic_info import read_tag
    from test_comic_run import PAGES, ComicRun      # test_comic_run imports this file

    tag = (b"<ComicInfo><Title>Old</Title><Series>X</Series><Volume>9</Volume><Year>1999</Year><Count></Count>"
           b"<Writer>W1, W2</Writer><Publisher>P</Publisher></ComicInfo>")
    run = ComicRun(tmp_path, "r", "retain", entries=[*PAGES, ("ComicInfo.xml", tag)])
    run.propose(title="Saga - Issue 012", author="", authors=[], publisher="Image Comics",
                dst="Comics/Saga - Issue 012.cbz")
    approve_apply(run.run)
    groups = page_values(run.run)
    assert {field for group, field in groups if group == "kept"} == {"Title", "Volume", "Year", "Writer"}
    with zipfile.ZipFile(run.dst) as archive:
        fields, _ = read_tag(archive.read("ComicInfo.xml"))
    shown_and_stored(groups, {name: [value] for name, value in fields.items() if value})


@pytest.mark.parametrize("author", [" ", ";", " & "])
def test_an_author_that_holds_no_name_is_a_conflict(tmp_path, author):
    run = Run(tmp_path, "r", title="Dune", body="Dune\nSome Author")
    row = read(run.man)[0]
    row.pop("authors", None)
    row.update(author=author, dst="Books/Dune.pdf")
    run.man.write_text(json.dumps([row]), encoding="utf-8")
    wanted = 'author holds no name. Leave it empty, or use "remove": ["author"] for a PDF.'
    assert f"a.pdf: {wanted}" in previewed(run, expect=1)[0]["conflicts"]
    edit(run, action="copy_only", title_reason="fixture")         # nothing is written to a copy
    assert previewed(run)[0]["conflicts"] == []
    source, epub = tmp_path / "src", tmp_path / "epub"
    source.mkdir()
    make_epub(source)
    call(inventory, source, "--run-dir", epub, "--output-root", tmp_path / "out", "--archive-mode", "retain")
    call(build_manifest, epub / "inventory.json", "-o", epub / "manifest.json")
    row = read(epub / "manifest.json")[0]
    row.pop("authors", None)
    row.update(author=author, title_reason="fixture")
    (epub / "manifest.json").write_text(json.dumps([row]), encoding="utf-8")
    call(preview, "--run-dir", epub, expect=1)
    assert f"in.epub: {wanted}" in read(epub / "preview.json")["conflicts"]


def test_a_plan_approved_with_an_author_that_holds_no_name_still_applies(tmp_path, monkeypatch):
    run = Run(tmp_path, "r", "retain", title="Dune", body="Dune")
    row = read(run.man)[0]
    row.pop("authors", None)
    row.update(author=" ", dst="Books/Dune.pdf", title_reason="fixture")
    run.man.write_text(json.dumps([row]), encoding="utf-8")
    with monkeypatch.context() as older:
        older.setattr(preview, "nameless", lambda *_: False)
        run.approve()
    call(apply, run.man)
    assert run.recover("resume")[0] == 0


def test_a_kept_author_is_shown_as_stored_and_checked_by_name(tmp_path, monkeypatch):
    current = held({"author": ["Research & Development Council"]})
    monkeypatch.setattr(preview, "trial_write", lambda *_: current)
    run = Run(tmp_path, "r", title="Dune", body="Dune")
    edit(run, author="", authors=[], dst="Books/Dune.pdf")
    record, _ = previewed(run, expect=1)
    assert record["rows"][0]["effects"]["kept"] == {"author": "Research & Development Council"}
    assert [f["value"] for f in record["payload"]["title_checks"][0]["fields"] if f["field"] == "kept_author"] == [
        "Research", "Development Council"]


def removing(run):
    """Clear the author of the row and take it out of the file."""
    row = read(run.man)[0]
    row.pop("authors", None)
    row.update(author="", dst="Books/Dune.pdf", remove=["author"])
    run.man.write_text(json.dumps([row]), encoding="utf-8")
    run.dst = run.base / "Output" / "Books" / "Dune.pdf"


def test_a_cleared_author_that_stays_in_the_file_is_checked(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune")           # embedded author: Some Author
    edit(run, author="", authors=[], dst="Books/Dune.pdf")
    record, _ = previewed(run, expect=1)
    assert any("author Some Author kept from the file" in c for c in record["conflicts"])
    removing(run)
    run.publish()
    info, xmp, _ = read_pdf_stores(run.dst)
    assert info["author"] == "" and xmp["author"] == []
    assert read(run.rep)[0]["field_status"]["author"] == "confirmed"


@pytest.mark.parametrize("kind", ["book", "magazine", "comic"])
def test_a_kept_author_is_a_field_of_every_kind(kind):
    row = {"src": "a.pdf", "dst": "Books/Dune.pdf", "action": "clean", "title": "Dune", "author": "", "type": kind}
    quoted = [(1, "Dune\n\u201cA triumph\u201d \u2014 Ann Lee")]
    fields = [f for f in check_row(row, quoted, [], ["Ann Lee", "designer7"])["fields"]
              if f["field"] == "kept_author"]
    assert [(f["value"], f["status"]) for f in fields] == [("Ann Lee", "uncertain"), ("designer7", "not_found")]
    assert unproven({"fields": fields}) == [
        "author Ann Lee kept from the file (printed only as the source of a quotation)",
        "author designer7 kept from the file"]
    assert not any(f["field"] == "kept_author" for f in check_row(row, quoted, [])["fields"])


def test_a_printed_kept_author_or_no_author_anywhere_is_no_conflict(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune\nSome Author")
    edit(run, author="", authors=[], dst="Books/Dune.pdf")
    record, _ = previewed(run)
    assert record["rows"][0]["effects"]["kept"] == {"author": "Some Author"}
    bare = Run(tmp_path, "bare", title="Dune", body="Dune", render=False)
    with pymupdf.open(bare.src) as doc:
        doc.set_metadata({"title": "Dune", "author": ""})
        data = doc.tobytes()
    bare.src.write_bytes(data)
    for folder in (bare.run, bare.base / "Output", bare.base / "Done"):
        shutil.rmtree(folder, ignore_errors=True)
    call(inventory, bare.src.parent, "--run-dir", bare.run, "--output-root", bare.base / "Output",
         "--archive-mode", "retain")
    call(render_pages, "--inventory", bare.inv, "--source", bare.src.parent, "-o", bare.run / "pages")
    call(build_manifest, bare.inv, "-o", bare.man)
    edit(bare, action="clean", dst="Books/Dune.pdf")          # the draft sends it to review
    record, _ = previewed(bare)
    assert record["rows"][0]["effects"]["kept"] == {}
    assert not any(f["field"] == "kept_author" for f in record["payload"]["title_checks"][0]["fields"])


def test_a_kept_epub_author_is_checked(tmp_path):
    source, run = tmp_path / "src", tmp_path / "run"
    source.mkdir()
    make_epub(source)
    call(inventory, source, "--run-dir", run, "--output-root", tmp_path / "out", "--archive-mode", "retain")
    call(build_manifest, run / "inventory.json", "-o", run / "manifest.json")
    row = read(run / "manifest.json")[0]
    row.update(author="", authors=[])
    (run / "manifest.json").write_text(json.dumps([row]), encoding="utf-8")
    call(preview, "--run-dir", run, expect=1)
    record = read(run / "preview.json")
    assert any("author Old Author kept from the file" in conflict for conflict in record["conflicts"])
    assert record["rows"][0]["effects"]["kept"]["author"] == "Old Author"


def test_a_plan_that_removes_the_author_applies_resumes_and_binds_the_removal(tmp_path):
    run = Run(tmp_path, "r", "retain", title="Dune", body="Dune")
    removing(run)
    run.approve()
    approved = run.man.read_bytes()
    row = json.loads(approved)[0]
    del row["remove"]
    run.man.write_text(json.dumps([row]), encoding="utf-8")       # dropped after approval
    assert "plan changed" in call(apply, run.man, expect=None)[1]
    run.man.write_bytes(approved)
    call(apply, run.man)
    call(verify, run.man)
    assert run.recover("resume")[0] == 0 and read_pdf_stores(run.dst)[0]["author"] == ""


def test_a_removal_added_after_approval_is_refused(tmp_path):
    run = Run(tmp_path, "r", "retain", title="Dune", body="Dune")
    edit(run, author="", authors=[], dst="Books/Dune.pdf", title_reason="fixture")
    run.approve()
    edit(run, remove=["author"])
    assert "plan changed" in call(apply, run.man, expect=None)[1]


@pytest.mark.parametrize("changes", [
    {"src": "a.epub"}, {"action": "copy_only"}, {"action": "review"}, {"author": "Ann Lee"},
    {"authors": ["Ann Lee"], "author": "Ann Lee"}, {"remove": []}, {"remove": "author"}, {"remove": None},
    {"remove": ["title"]}, {"remove": ["author", "title"]}])
def test_remove_is_refused_with_the_file_name(tmp_path, changes):
    row = {"src": "a.pdf", "dst": "Books/A.pdf", "action": "clean", "title": "T", "author": "",
           "remove": ["author"], **changes}
    row["dst"] = ("_REVIEW/A" if row["action"] == "review" else "Books/A") + row["src"][1:]
    source = tmp_path / "in"
    source.mkdir()
    (source / row["src"]).write_bytes(b"x")
    run = tmp_path / "run"
    run.mkdir()
    (run / "inventory.json").write_text(json.dumps([{"path": row["src"], "sha256": "0" * 64}]), encoding="utf-8")
    config = {"schema_version": 2, "source": str(source), "output": str(tmp_path / "out"), "done": None}
    with pytest.raises(ValueError, match=rf"^{row['src']}: remove "):
        prepare(run, config, [row])


def test_the_preview_page_shows_what_is_kept_and_not_written_escaped(tmp_path):
    run = Run(tmp_path, "r", title="Dune", body="Dune", render=False)
    with pymupdf.open(run.src) as doc:
        doc.set_metadata({"title": "Dune", "author": "<b>Ann</b>"})
        data = doc.tobytes()
    run.src.write_bytes(data)
    shutil.rmtree(run.run)
    call(inventory, run.src.parent, "--run-dir", run.run, "--output-root", run.base / "Output",
         "--archive-mode", "retain")
    call(render_pages, "--inventory", run.inv, "--source", run.src.parent, "-o", run.run / "pages")
    call(build_manifest, run.inv, "-o", run.man)
    edit(run, author="", authors=[], date="2016-03", dst="Books/Dune.pdf", title_reason="fixture")
    previewed(run)
    page = (run.run / "reports" / "preview.html").read_text(encoding="utf-8")
    assert "<p>Written:<br>title: Dune</p>" in page
    assert "<p>Kept from the file:<br>author: &lt;b&gt;Ann&lt;/b&gt;</p>" in page and "<b>Ann" not in page
    assert "<p>Not written:<br>date: 2016-03</p>" in page
    edit(run, action="copy_only")
    previewed(run)
    page = (run.run / "reports" / "preview.html").read_text(encoding="utf-8")
    assert "<p>Not written, the file is copied unchanged:<br>title: Dune<br>date: 2016-03</p>" in page


def page_of(src, action):
    row = {"src": src, "dst": "", "action": action, "title": "T"}
    return html_preview({
        "digest": "d", "counts": {}, "conflicts": [], "space": [],
        "payload": {"config": {"source": "s", "output": "o", "archive_mode": "retain", "done": None}},
        "rows": [{**row, "reason": "", "keeper_src": None, "before": {}, "proposed": {}, "isbn_candidates": [],
                  "accepted_isbn": "", "evidence": [], "original": "s", "effects": effects(row, None)}]})


def test_the_preview_page_says_kindle_tags_are_not_read_and_a_held_file_is_not_copied():
    unread = "Kindle tags are not read before approval"
    assert unread in page_of("a.azw3", "clean") and unread in page_of("a.MOBI", "clean")
    assert unread not in page_of("a.azw3", "copy_only") and unread not in page_of("a.pdf", "clean")
    held = page_of("a.pdf", "hold")
    assert "<p>Not written:<br>title: T</p>" in held and "copied unchanged" not in held


@pytest.mark.parametrize("name", ["Research & Development Council", "Smith & Sons", "Ann Lee; Bob Ray"])
def test_a_kept_author_is_checked_whole_before_its_parts(name):
    row = {"src": "a.pdf", "dst": "Books/Dune.pdf", "action": "clean", "title": "Dune", "author": ""}

    def missing(*lines):
        return unproven(check_row(row, [(1, "\n".join(("Dune", *lines)))], [], [name]))

    parts = [part.strip() for part in name.replace("&", ";").split(";")]
    assert missing(name) == [] and missing(*parts) == []
    assert missing() == [f"author {part} kept from the file" for part in parts]
    if name.startswith("Ann"):
        assert missing("Ann Lee") == ["author Bob Ray kept from the file"]


def test_an_old_issn_marker_that_the_row_states_is_not_a_removed_tag():
    row = {"src": "a.pdf", "action": "clean", "issn": ["0317-8471"], "keyword_mode": "merge"}
    for old in ("ISSN: 0317-8471", "issn 0317-8471", "ISSN: 0317-8471, ISSN 0317-8471"):
        assert effects(row, held({"keywords": [old]}, keywords=["ISSN 0317-8471"])) == {
            "written": {"issn": "0317-8471"}, "kept": {}, "not_written": {}}
    other = held({"keywords": ["ISSN: 0737-8939"]}, keywords=["ISSN: 0737-8939", "ISSN 0317-8471"])
    assert effects(row, other)["kept"] == {"keywords": "ISSN: 0737-8939"}


def epub_preview(tmp_path, opf, expect=0, **changes):
    source, run = tmp_path / "src", tmp_path / "run"
    source.mkdir()
    make_epub(source, opf)
    call(inventory, source, "--run-dir", run, "--output-root", tmp_path / "out", "--archive-mode", "retain")
    call(build_manifest, run / "inventory.json", "-o", run / "manifest.json")
    row = read(run / "manifest.json")[0]
    for key in ("authors", "main_title", "subtitle"):
        row.pop(key, None)
    row.update(action="clean", author="", dst="Books/Reading.epub", title_reason="fixture", **changes)
    (run / "manifest.json").write_text(json.dumps([row]), encoding="utf-8")
    call(preview, "--run-dir", run, expect=expect)
    return read(run / "preview.json")


MAIN = '<dc:title id="t">Reading</dc:title><meta refines="#t" property="title-type">main</meta>'


@pytest.mark.parametrize("main, another", [
    ("", False), (MAIN.replace("Reading", ""), False), (MAIN.replace("Reading", ""), True)])
@pytest.mark.parametrize("title, written", [
    ("", {}), (": Wrong Subtitle", {"subtitle": "Wrong Subtitle"}), ("Reading", {"title": "Reading"}),
    ("Reading: Content", {"title": "Reading", "subtitle": "Content"})])
def test_an_epub_without_a_main_title_is_previewed(tmp_path, main, title, written, another):
    opf = FULL_OPF.replace(MAIN, main)
    if not another:
        opf = opf.replace("<dc:title>Another Title</dc:title>", "")
    shown = epub_preview(tmp_path, opf, title=title)["rows"][0]["effects"]
    assert shown["written"] == written
    assert shown["kept"].get("subtitle") == (None if "subtitle" in written else "Wrong Subtitle")
    assert shown["kept"].get("title") == ("Another Title" if another else None)


def test_an_error_in_the_effects_of_one_row_is_a_conflict_that_names_the_file(tmp_path, monkeypatch):
    def broken(row, current):
        raise IndexError("list index out of range")

    monkeypatch.setattr(preview, "effects", broken)
    run = Run(tmp_path, "r", title="Dune", body="Dune by Some Author")
    record, _ = previewed(run, expect=1)
    assert record["conflicts"] == ["Cannot show what is written: a.pdf: list index out of range"]


@pytest.mark.parametrize("name", ["Jane Doe", "Smith & Sons", "Jane Doe; Bob Ray"])
def test_a_kept_author_is_checked_beside_the_title_of_the_row(name):
    row = {"src": "a.pdf", "dst": "Books/A.pdf", "action": "clean", "title": "Notes from Underground", "author": ""}
    # The title page names the authors apart, so a value with two names is proven only by its parts.
    pages = [(number, f"NOTES FROM\nUNDERGROUND\nby {part}") for number, part in enumerate(name.split("; "), 1)]

    def missing(title):
        fields = check_row(dict(row, title=title), pages, [], [name])["fields"]
        return unproven({"fields": [field for field in fields if field["field"] == "kept_author"]})

    assert missing(row["title"]) == []
    # The role word is explained only by the title that holds it.
    assert missing("Sorting") == [
        f"author {part} kept from the file ({HELPER})" for part in name.replace(" & ", "; ").split("; ")]
