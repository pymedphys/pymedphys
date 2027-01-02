# Copyright (C) 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Check and prepare the identifying text of the MetersetMap report."""

import contextlib
import itertools
import re
import unicodedata

from pymedphys._imports import font_manager, matplotlib

# Unicode's Default_Ignorable_Code_Point marks, such as variation selectors, and
# Hangul fillers. Its format characters have a category of their own.
_SHOWN_AS_NOTHING = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u3164"
    "\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]"
)
# Points, for measuring the glyphs. The report can use a smaller size.
_SIZE = 21


def _letters(text: str) -> list[str]:
    """Split text into letters, each with its accents, which are drawn together."""
    letters: list[str] = []
    for character in text:
        if letters and letters[-1] != "\n" and _is_mark(character):
            letters[-1] += character
        else:
            letters.append(character)
    return letters


def _is_mark(character: str) -> bool:
    return unicodedata.category(character).startswith("M")


def _is_hidden(character: str) -> bool:
    """Whether Matplotlib can hide a character without a warning.

    These are control, format, and separator characters, some of which reorder
    the others, and the other characters that Unicode says to show as nothing.
    """
    return (
        unicodedata.category(character) in ("Cc", "Cf", "Zl", "Zp")
        or _SHOWN_AS_NOTHING.match(character) is not None
    )


def places_accents() -> bool:
    """Whether Matplotlib places accents by the font's own rules, as from 3.11.

    The method that reports its glyphs is private. Without it, treat Matplotlib
    as an older version.
    """
    # pylint: disable-next=c-extension-no-member
    return hasattr(matplotlib.ft2font.FT2Font, "_layout")


def drawn_text(text: str, *, fallback: bool) -> str | None:
    """Return the text as the report's fonts can draw it, or None if they can't.

    Unicode can spell a letter with accents in several equal ways, and the fonts
    might draw only some of them. The stored label and name don't change.

    This checks the fonts directly. Matplotlib only warns of a missing character,
    and another session can switch that warning off while a report is rendered.
    It doesn't warn of accents that are drawn over each other or their letter.
    """
    if any(_is_hidden(character) for character in text if character != "\n"):
        return None
    paths = _font_paths(fallback)
    drawn = [
        letter
        if letter == "\n"
        else next(
            (each for each in _spellings(letter) if fonts_draw(paths, each)), None
        )
        for letter in _letters(text)
    ]
    return None if None in drawn else "".join(filter(None, drawn))


def _spellings(letter: str) -> list[str]:
    """Return the spellings of a letter that Unicode defines as equal, best first.

    The list is the same for each of them, so equal labels are drawn alike. A
    font might have only "Â" and a dot below for "Ậ", so try each accent that
    has a single character with the letter.
    """
    separate = unicodedata.normalize("NFD", letter)
    composed = unicodedata.normalize("NFC", letter)
    if len(separate) == 1:
        return [letter]
    base, *accents = separate
    if not all(map(unicodedata.combining, accents)):
        return [letter, composed]
    spellings = [composed]
    for index, accent in enumerate(accents):
        with_accent = unicodedata.normalize("NFC", base + accent)
        others = accents[:index] + accents[index + 1 :]
        spelling = "".join([with_accent, *others])
        if len(with_accent) == 1 and unicodedata.normalize("NFD", spelling) == separate:
            spellings.append(spelling)
    return [*spellings, separate]


def _font_paths(fallback: bool) -> list[str]:
    """Return the report's fonts, in the order in which Matplotlib looks in them."""
    properties = font_manager.FontProperties(size=_SIZE)
    paths = []
    if fallback:
        # Matplotlib looks for each character in every family that it finds.
        for family in properties.get_family():
            with contextlib.suppress(ValueError):
                paths.append(
                    font_manager.findfont(
                        font_manager.FontProperties(family=[family]),
                        fallback_to_default=False,
                    )
                )
    return paths or [font_manager.findfont(properties)]


def fonts_draw(paths: list[str], letter: str) -> bool:
    """Whether Matplotlib draws a letter, with each accent where it belongs.

    ``paths`` are the fonts in the order in which Matplotlib looks in them.
    """
    separate = unicodedata.normalize("NFD", letter)
    if len(separate) == 1:
        return any(
            font_manager.get_font(path).get_char_index(ord(letter)) for path in paths
        )
    glyphs = _placed_glyphs(paths, letter)
    # Draw a letter and its accents from one font, which is made for it.
    if not glyphs or len({font for font, *_ in glyphs}) != 1:
        return False
    # A font that has the whole letter has a place for its accents. Marks of
    # other kinds, such as vowel signs, can touch their letter or lie beside it.
    has_letter = len(letter) == 1 and any(
        font.fname == glyphs[0][0] and font.get_char_index(ord(letter))
        for font in map(font_manager.get_font, paths)
    )
    if has_letter or unicodedata.bidirectional(separate[0]) != "L":
        return True
    # A horn, an ogonek, or a cedilla is part of the letter's shape. Drawn on its
    # own it can touch the next letter instead, so it needs to come with its letter.
    # Matplotlib can take a letter apart in its own way, so look at the glyphs.
    attached = [mark for mark in separate if 200 <= unicodedata.combining(mark) <= 218]
    own_glyphs = {
        (font.fname, font.get_char_index(ord(mark)))
        for font in map(font_manager.get_font, paths)
        for mark in attached
    }
    if attached and (
        len(glyphs) > len(separate) - len(attached)
        or any((font, index) in own_glyphs for font, index, _ in glyphs)
    ):
        return False
    if not any(unicodedata.combining(mark) in (220, 230) for mark in separate[1:]):
        return True
    boxes = [box for *_, box in glyphs]
    (left, _, right, _), *accents = boxes
    return (
        # An accent takes no space, or the next letter would move.
        abs(_width(paths, letter) - _width(paths, separate[0])) <= _SIZE / 10
        # It is above or below its own letter, which can be narrow.
        and all(
            left - _SIZE / 10 <= (box[0] + box[2]) / 2 <= right + _SIZE / 10
            for box in accents
        )
        and not any(_cover(*pair) for pair in itertools.combinations(boxes, 2))
    )


def _width(paths, letter):
    """Return how far the letter that follows moves."""
    if places_accents():
        layout = _layout(paths, letter + "n")
        return layout[-1].x if layout else 0.0
    fonts = [font_manager.get_font(path) for path in paths]
    width = 0.0
    for character in letter:
        font = next((f for f in fonts if f.get_char_index(ord(character))), fonts[0])
        font.set_size(_SIZE, 72)
        width += font.load_char(ord(character)).linearHoriAdvance / 65536
    return width


def _layout(paths, text):
    """Return the glyphs that Matplotlib 3.11 would draw, or nothing if it can't."""
    font = font_manager.get_font(paths)
    font.set_size(_SIZE, 72)
    try:
        return font._layout(text, _flags())  # pylint: disable=protected-access
    except (AttributeError, TypeError, ValueError):
        # Another version can change this private method. Refuse the text then.
        return []


def _flags():
    return matplotlib.ft2font.LoadFlags.NO_HINTING  # pylint: disable=c-extension-no-member


def _placed_glyphs(paths, letter):
    """Return the font, index, and box of each glyph, or nothing if one is missing."""
    if not places_accents():
        # An older Matplotlib draws one glyph for each character, side by side.
        # An accent often has no width, and lies left of its starting point.
        glyphs, start = [], 0.0
        for character in letter:
            fonts = map(font_manager.get_font, paths)
            font = next((f for f in fonts if f.get_char_index(ord(character))), None)
            if font is None:
                return []
            index = font.get_char_index(ord(character))
            font.set_size(_SIZE, 72)
            glyph = font.load_char(ord(character))
            glyphs.append((font.fname, index, _box(glyph, start, 0)))
            start += glyph.linearHoriAdvance / 65536
        return glyphs

    # From version 3.11, Matplotlib can draw "o" and a separate acute accent
    # with a font's "ó" where the font lacks the accent, and the other way
    # round. Whether it does depends on the font and on the order of the
    # accents, so ask for the glyphs that it would use. A glyph of 0 is missing,
    # and one from a font that isn't ours is the box that stands for one.
    # A font can have another path here, for example if it is a link.
    names = {font_manager.get_font(path).fname for path in paths}
    as_written = all(
        any(
            font_manager.get_font(path).get_char_index(ord(character)) for path in paths
        )
        for character in letter
    )
    if not as_written and not _has_ordinary_accents(letter):
        return []
    try:
        layout = _layout(paths, letter)
        if not all(
            item.glyph_index and item.ft_object.fname in names for item in layout
        ):
            return []
        return [
            (
                item.ft_object.fname,
                item.glyph_index,
                _box(
                    item.ft_object.load_glyph(item.glyph_index, flags=_flags()),
                    item.x,
                    item.y,
                ),
            )
            for item in layout
        ]
    except (AttributeError, TypeError):
        # As in _layout.
        return []


def _box(glyph, x, y):
    left, bottom, right, top = (edge / 64 for edge in glyph.bbox)
    return left + x, bottom + y, right + x, top + y


def _cover(first, second) -> bool:
    """Whether one box covers over half of the other's width and height.

    An accent that a font places lies above or below its letter, or beside
    another accent. The boxes can still share a corner, as in "Ở".
    """
    return all(
        min(first[high], second[high]) - max(first[low], second[low])
        > min(first[high] - first[low], second[high] - second[low]) / 2
        for low, high in ((0, 2), (1, 3))
    )


def _has_ordinary_accents(group: str) -> bool:
    """Whether this is a letter and accents that have another equal spelling.

    Matplotlib can leave out other characters, or draw one that looks different.
    """
    letter, *accents = unicodedata.normalize("NFD", group)
    return (
        unicodedata.category(letter).startswith("L")
        and all(unicodedata.combining(accent) for accent in accents)
        # A character that stands for a single other one can look different.
        and not any(
            character != parts and len(parts) == 1
            for character in group
            for parts in [unicodedata.normalize("NFKD", character)]
        )
    )
