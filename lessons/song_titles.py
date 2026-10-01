"""Song names as people write them. A song's file name is lowercase with underscores (fur_elise.mid); every screen
used to show it with its own rule ("Fur elise", "Fur Elise", "fur elise"). The songs the project ships have their
real titles here; any other name gets title case, with the small words kept small. One table for the lesson screen,
the status screen, the Armonico Pi and the Android app."""
import json
import re

TITLES = {
    "au_clair_de_la_lune": "Au clair de la lune",
    "bella_ciao": "Bella Ciao",
    "eine_kleine_nachtmusik": "Eine kleine Nachtmusik",
    "frere_jacques": "Frère Jacques",
    "fur_elise": "Für Elise",
    "go_tell_aunt_rhody": "Go Tell Aunt Rhody",
    "hatikva": "Hatikvah",
    "hot_cross_buns": "Hot Cross Buns",
    "jingle_bells": "Jingle Bells",
    "london_bridge": "London Bridge",
    "mary_had_a_little_lamb": "Mary Had a Little Lamb",
    "minuet_in_g": "Minuet in G",
    "ode_to_joy": "Ode to Joy",
    "old_macdonald": "Old MacDonald",
    "rondo_alla_turca": "Rondo alla Turca",
    "this_old_man": "This Old Man",
    "twinkle_twinkle": "Twinkle, Twinkle, Little Star",
    "yonatan_hakatan": "Yonatan HaKatan",
}
SMALL = {"a", "an", "and", "the", "of", "in", "to", "on", "at", "for", "by", "or"}


def known(name):
    """The real title of a song the project ships, or "" for any other name (a shortcut keeps its own spelling)."""
    return TITLES.get(re.sub(r"[\s-]+", "_", str(name or "").strip()).lower(), "")


def title(name):
    """The title of a song from its name: the real one for a shipped song, else title case."""
    s = str(name or "").strip()
    if not s:
        return ""
    key = re.sub(r"[\s-]+", "_", s).lower()
    if key in TITLES:
        return TITLES[key]
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s).replace("_", " ")
    words = s.split()
    return " ".join(w if (w[:1].isupper() or not w.isascii()) else (w if i and w.lower() in SMALL else w[:1].upper() + w[1:])
                    for i, w in enumerate(words))


def js():
    """The same rule for a page's script: const songTitle = s => ..."""
    return ("const SONG_TITLES = " + json.dumps(TITLES, ensure_ascii=False) + ", SONG_SMALL = " + json.dumps(sorted(SMALL)) + ";\n"
            "const songTitle = s => { s = String(s || '').trim(); if (!s) return ''; const k = s.replace(/[\\s-]+/g, '_').toLowerCase();"
            " if (SONG_TITLES[k]) return SONG_TITLES[k];"
            " return s.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/_/g, ' ').split(/\\s+/).map((w, i) =>"
            " /^[A-Z]/.test(w) || /[^\\x00-\\x7f]/.test(w) || (i && SONG_SMALL.includes(w.toLowerCase())) ? w : w[0].toUpperCase() + w.slice(1)).join(' '); };")
