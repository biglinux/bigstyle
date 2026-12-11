import pytest
from bigstyle.firefox import with_pref, without_pref
from bigstyle.gtk import ensure_import, legacy_theme, remove_import
from bigstyle.keyfile import edit, read_groups, read_value, text_lines

KDEGLOBALS = """\
[$Version]
update_info=fonts_global.upd:Fonts_Global

# a comment somebody wrote
[Colors:Header][Inactive]
BackgroundNormal=1,2,3

[General]
ColorScheme=Breeze
font=Noto Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1
Name[de]=Breeze Deutsch
XftHintStyle[$e]=hintslight

[KFileDialog Settings]
Show hidden files=true
"""


def test_no_changes_keeps_every_byte() -> None:
    assert edit(KDEGLOBALS, {}) == KDEGLOBALS


def test_set_replaces_only_that_key() -> None:
    edited = edit(KDEGLOBALS, {"General": {"ColorScheme": "BigStyle"}})
    assert edited == KDEGLOBALS.replace("ColorScheme=Breeze", "ColorScheme=BigStyle")


def test_flagged_key_is_the_same_key() -> None:
    edited = edit(KDEGLOBALS, {"General": {"XftHintStyle": "hintfull"}})
    assert "XftHintStyle=hintfull" in edited
    assert "[$e]" not in edited


def test_translations_are_left_alone() -> None:
    edited = edit(KDEGLOBALS, {"General": {"Name": "BigStyle"}})
    assert "Name[de]=Breeze Deutsch" in edited
    assert read_value(edited, "General", "Name") == "BigStyle"


def test_new_key_joins_its_group() -> None:
    edited = edit(KDEGLOBALS, {"Colors:Header][Inactive": {"ForegroundNormal": "4,5,6"}})
    groups = read_groups(edited)
    assert groups["Colors:Header][Inactive"] == {
        "BackgroundNormal": "1,2,3",
        "ForegroundNormal": "4,5,6",
    }
    assert "ForegroundNormal=4,5,6\n\n[General]" in edited


def test_new_group_is_appended() -> None:
    edited = edit(KDEGLOBALS, {"Icons": {"Theme": "breeze"}})
    assert edited.endswith("Show hidden files=true\n\n[Icons]\nTheme=breeze\n")


def test_deleting_last_key_drops_group() -> None:
    edited = edit(KDEGLOBALS, {"KFileDialog Settings": {"Show hidden files": None}})
    assert "KFileDialog Settings" not in edited
    assert read_groups(edited)["General"]["ColorScheme"] == "Breeze"


def test_duplicates_collapse_to_one() -> None:
    edited = edit("[A]\nk=1\nk=2\n", {"A": {"k": "3"}})
    assert edited == "[A]\nk=3\n"


def test_key_written_in_last_repeated_group() -> None:
    text = "[General]\nColorScheme=Old\n\n[KDE]\nx=1\n\n[General]\nColorScheme=Older\n"

    edited = edit(text, {"General": {"ColorScheme": "New"}})
    deleted = edit(text, {"General": {"ColorScheme": None}})

    assert edited == "[KDE]\nx=1\n\n[General]\nColorScheme=New\n"
    assert deleted == "[KDE]\nx=1\n"


@pytest.mark.parametrize(
    "text",
    [
        "[General][$i]\nColorScheme=Breeze\n",
        "[$i]\n[General]\nColorScheme=Breeze\n",
        "[General]\nColorScheme[$i]=Breeze\nColorScheme=Other\n",
    ],
)
def test_locked_group_or_file_refused(text: str) -> None:
    assert read_value(text, "General", "ColorScheme") == "Breeze"
    with pytest.raises(ValueError, match="is locked"):
        edit(text, {"General": {"ColorScheme": "Big"}})
    with pytest.raises(ValueError, match="is locked"):
        edit(text, {"General": {"ColorScheme": None}})
    assert read_value(
        edit(text, {"General": {"ColorScheme": "Breeze"}}), "General", "ColorScheme"
    ) == ("Breeze")


def test_unlocked_group_beside_locked_edited() -> None:
    text = "[General][$i]\nColorScheme=Breeze\n\n[KDE]\nx=1\n"

    assert edit(text, {"KDE": {"x": "2"}}) == "[General][$i]\nColorScheme=Breeze\n\n[KDE]\nx=2\n"


def test_empty_file_gains_the_group() -> None:
    assert edit("", {"Settings": {"gtk-theme-name": "adw-gtk3"}}) == (
        "[Settings]\ngtk-theme-name=adw-gtk3\n"
    )


def test_values_round_trip_as_written() -> None:
    text = "[A]\nk=\\sa\\\\b\n"
    assert edit("[A]\nk=x\n", {"A": {"k": read_value(text, "A", "k")}}) == text


@pytest.mark.parametrize(
    "unrelated",
    ["Comment=page\x0cbreak", "Comment=line\u2028separator", "Comment=crlf\r", "Note=a\x1c\x1db"],
)
def test_odd_line_breaks_stay_in_line(unrelated: str) -> None:
    text = f"[A]\n{unrelated}\nk=1\n[B]\n{unrelated}\n"

    edited = edit(text, {"A": {"k": "2"}})

    assert edited == text.replace("k=1", "k=2")
    assert read_value(text, "A", "k") == "1"


@pytest.mark.parametrize(
    ("text", "group", "key"),
    [
        ("", "Settings", "gtk-theme-name"),
        (KDEGLOBALS, "General", "ColorScheme"),
        (KDEGLOBALS, "General", "widgetStyle"),
        (KDEGLOBALS, "Icons", "Theme"),
        (KDEGLOBALS, "General", "XftHintStyle"),
        ("# only a comment\n", "A", "k"),
        ("[A]\nk=1\n\n[B]\nk=2\n", "B", "k"),
    ],
)
def test_set_then_put_back(text: str, group: str, key: str) -> None:
    original = read_value(text, group, key)

    edited = edit(text, {group: {key: "BigStyle"}})
    restored = edit(edited, {group: {key: original}})

    assert read_value(edited, group, key) == "BigStyle"
    assert read_groups(restored) == read_groups(text)


@pytest.mark.parametrize("value", ["two\nlines", " padded", "tab\there"])
def test_unsafe_values_are_refused(value: str) -> None:
    with pytest.raises(ValueError):
        edit("", {"A": {"k": value}})


@pytest.mark.parametrize("odd", ["page\x0cbreak", "line\u2028separator", "carriage\r"])
def test_a_line_ends_at_newline_alone(odd: str) -> None:
    """GTK's `gtk.css` and Firefox's `user.js` keep a person's line whole."""
    css = f"/* {odd} */\nwindow {{ color: red; }}\n"
    script = f'// {odd}\nuser_pref("a", 1);\n'
    legacy = f"/* Current mode fallback */\n/* {odd}@import */\n"

    assert remove_import(ensure_import(css)) == css
    assert without_pref(with_pref(script, True)) == script
    assert legacy_theme(f"{legacy}{ensure_import('')}") == legacy
    assert "".join(text_lines(css)) == css
