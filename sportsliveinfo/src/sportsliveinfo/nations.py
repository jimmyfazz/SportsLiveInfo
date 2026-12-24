"""Which country a national side plays for (contract 4.3, capability ``participant_countries``).

A code is given only when the match is one between national sides. The name alone is never enough: Georgia is also a US
college, Monaco a club and El Salvador a Spanish rugby team. ISO 3166-1 alpha-2 in lower case, or gb-eng, gb-sct, gb-wls
and gb-nir. A side that is not one ISO country (West Indies, Kosovo, an all-Ireland team) stays None.
"""

import re

from . import taxonomy

# code: names after ``taxonomy.norm`` (lower case, no accents or punctuation), as the enabled sources write them.
_NAMES = {
    "gb-eng": "england", "gb-sct": "scotland", "gb-wls": "wales", "gb-nir": "northern ireland", "gb": "great britain|united kingdom",
    "ie": "ireland|republic of ireland|rep of ireland", "fr": "france", "de": "germany|deutschland", "es": "spain", "it": "italy",
    "pt": "portugal", "nl": "netherlands|holland", "be": "belgium", "lu": "luxembourg", "ch": "switzerland", "at": "austria",
    "dk": "denmark", "se": "sweden", "no": "norway", "fi": "finland", "is": "iceland", "fo": "faroe islands", "gl": "greenland",
    "pl": "poland", "cz": "czech republic|czechia", "sk": "slovakia", "hu": "hungary", "ro": "romania", "bg": "bulgaria",
    "gr": "greece", "cy": "cyprus", "mt": "malta", "hr": "croatia", "si": "slovenia", "rs": "serbia", "me": "montenegro",
    "ba": "bosnia and herzegovina|bosnia herzegovina|bosnia", "mk": "north macedonia|fyr macedonia|macedonia", "al": "albania",
    "ua": "ukraine", "by": "belarus", "ru": "russia", "md": "moldova", "ee": "estonia", "lv": "latvia", "lt": "lithuania",
    "tr": "turkey|turkiye", "ge": "georgia", "am": "armenia", "az": "azerbaijan", "il": "israel", "ad": "andorra",
    "sm": "san marino", "li": "liechtenstein", "gi": "gibraltar", "mc": "monaco", "je": "jersey", "gg": "guernsey", "im": "isle of man",
    "us": "usa|united states|united states of america", "ca": "canada", "mx": "mexico", "gt": "guatemala", "bz": "belize",
    "hn": "honduras", "sv": "el salvador", "ni": "nicaragua", "cr": "costa rica", "pa": "panama", "cu": "cuba", "jm": "jamaica",
    "ht": "haiti", "do": "dominican republic", "pr": "puerto rico", "tt": "trinidad and tobago|trinidad tobago", "bb": "barbados",
    "bs": "bahamas", "ag": "antigua and barbuda|antigua barbuda", "dm": "dominica", "gd": "grenada",
    "kn": "st kitts and nevis|saint kitts and nevis|st kitts nevis", "lc": "st lucia|saint lucia",
    "vc": "st vincent and the grenadines|saint vincent and the grenadines|st vincent grenadines|st vincent the grenadines",
    "bm": "bermuda", "ky": "cayman islands", "vg": "british virgin islands", "vi": "us virgin islands", "tc": "turks and caicos islands|turks and caicos",
    "aw": "aruba", "cw": "curacao", "sx": "sint maarten", "mf": "saint martin", "bq": "bonaire", "ms": "montserrat", "ai": "anguilla",
    "gp": "guadeloupe", "mq": "martinique", "gf": "french guiana|french guyana", "gy": "guyana", "sr": "suriname",
    "br": "brazil", "ar": "argentina", "uy": "uruguay", "py": "paraguay", "cl": "chile", "pe": "peru", "bo": "bolivia",
    "ec": "ecuador", "co": "colombia", "ve": "venezuela",
    "ma": "morocco", "dz": "algeria", "tn": "tunisia", "ly": "libya", "eg": "egypt", "sd": "sudan", "ss": "south sudan",
    "mr": "mauritania", "ml": "mali", "ne": "niger", "td": "chad", "sn": "senegal", "gm": "gambia|the gambia", "gw": "guinea bissau",
    "gn": "guinea", "sl": "sierra leone", "lr": "liberia", "ci": "ivory coast|cote divoire|cote d ivoire", "bf": "burkina faso", "gh": "ghana",
    "tg": "togo", "bj": "benin", "ng": "nigeria", "cm": "cameroon", "cf": "central african republic", "gq": "equatorial guinea",
    "ga": "gabon", "cg": "congo", "cd": "congo dr|dr congo|d r congo|democratic republic of the congo", "ao": "angola",
    "na": "namibia", "bw": "botswana", "za": "south africa", "ls": "lesotho", "sz": "eswatini|swaziland", "zw": "zimbabwe",
    "zm": "zambia", "mw": "malawi", "mz": "mozambique", "tz": "tanzania", "ke": "kenya", "ug": "uganda", "rw": "rwanda",
    "bi": "burundi", "et": "ethiopia", "er": "eritrea", "dj": "djibouti", "so": "somalia", "mg": "madagascar", "mu": "mauritius",
    "sc": "seychelles", "km": "comoros", "cv": "cape verde|cape verde islands|cabo verde", "st": "sao tome and principe", "re": "reunion",
    "sa": "saudi arabia", "ae": "united arab emirates|uae", "qa": "qatar", "bh": "bahrain", "kw": "kuwait", "om": "oman",
    "ye": "yemen", "iq": "iraq", "ir": "iran|ir iran", "jo": "jordan", "lb": "lebanon", "sy": "syria", "ps": "palestine",
    "kz": "kazakhstan", "uz": "uzbekistan", "tm": "turkmenistan", "kg": "kyrgyzstan|kyrgyz republic", "tj": "tajikistan",
    "af": "afghanistan", "pk": "pakistan", "in": "india", "bd": "bangladesh", "lk": "sri lanka", "np": "nepal", "bt": "bhutan",
    "mv": "maldives", "cn": "china|china pr", "hk": "hong kong|hong kong china", "mo": "macau|macao", "tw": "chinese taipei|taiwan",
    "mn": "mongolia", "jp": "japan", "kr": "south korea|korea republic|korea", "kp": "north korea|korea dpr|dpr korea",
    "th": "thailand", "vn": "vietnam", "la": "laos", "kh": "cambodia", "mm": "myanmar", "my": "malaysia", "sg": "singapore",
    "id": "indonesia", "ph": "philippines", "bn": "brunei|brunei darussalam", "tl": "timor leste|east timor",
    "au": "australia", "nz": "new zealand", "fj": "fiji", "ws": "samoa", "to": "tonga", "pg": "papua new guinea",
    "sb": "solomon islands", "vu": "vanuatu", "nc": "new caledonia", "pf": "tahiti|french polynesia", "ck": "cook islands",
    "as": "american samoa", "gu": "guam", "ki": "kiribati", "tv": "tuvalu", "mp": "northern mariana islands|n mariana islands",
}
CODES = {name: code for code, names in _NAMES.items() for name in names.split("|")}
# National sides that are not one ISO country: they prove the match is international and keep None themselves.
NO_CODE = frozenset({"west indies", "windward islands", "kosovo", "zanzibar", "british and irish lions", "british irish lions"})
# "England Lions" is England's A side. The words after a country name that keep it the same country's team.
_SIDE = re.compile(r"(?: (?:women|womens|ladies|men|mens|w|a|b|xi|7s|sevens|rugby|olympic|national team|u ?\d\d|under ?\d\d))+$")
_ALIAS = {"england lions": "england"}

# Named competitions only national sides enter.
COMPETITIONS = frozenset({
    "football.world_cup", "football.womens_world_cup", "football.euro", "football.womens_euro", "football.nations_league",
    "football.wc_qualifying", "football.euro_qualifying", "football.international_friendly",
    "rugby_union.six_nations", "rugby_union.womens_six_nations", "rugby_union.six_nations_u20", "rugby_union.autumn_nations",
    "rugby_union.world_cup", "rugby_union.rugby_championship", "rugby_union.test_matches", "rugby_league.internationals",
    "cricket.ashes", "cricket.world_cup", "cricket.t20_world_cup", "cricket.champions_trophy", "cricket.test_championship",
    "tennis.davis_cup", "tennis.bjk_cup", "tennis.united_cup",
})
# Elsewhere both sides must be national sides, and either the source files the competition under no single country ...
_WORLD = frozenset({"", "world", "europe", "asia", "africa", "international", "south america", "north america",
                    "north central america", "central america", "oceania"})
# ... or its name says so ("Nations Championship", filed by one source under the host's country).
_NAMED = re.compile(r"\b(?:nations|world cup|international|internationals|friendlies|test match|tour of|t20i?|odi)\b")


def _side(name):
    """(is a national side's name, code or None)."""
    text = _SIDE.sub("", taxonomy.norm(name))
    text = _ALIAS.get(text, text)
    return text in CODES or text in NO_CODE, CODES.get(text)


def countries(event):
    """Codes aligned with ``participants`` for a two-sided match between national sides, or None when there is none to give."""
    names = event.get("participants") or []
    if len(names) != 2:
        return None
    sides = [_side(name) for name in names]
    if event.get("competition_id") not in COMPETITIONS:
        country, name = taxonomy.norm(event.get("competition_country")), taxonomy.norm(event.get("competition"))
        # An esports entry may carry a country's name without being its national team.
        if (not all(known for known, _ in sides) or event.get("sport") == "esports"
                or not (country in _WORLD or _NAMED.search(name))):
            return None
    # One Ireland plays rugby, cricket and most other sports; only football has separate sides.
    codes = [None if code == "ie" and event.get("sport") != "football" else code for _, code in sides]
    return codes if any(codes) else None
