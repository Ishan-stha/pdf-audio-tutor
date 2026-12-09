"""Guess a dialogue speaker's gender from names and context.

Order of evidence, strongest first:
1. A title next to the name in the scene: "Madame Rivet", "Mr. Sauval", or the article of a role: "La serveuse".
2. A relationship noun pointing at the name: "his wife, Christine".
3. Common first-name lists (French and English).
4. Grammatical agreement in what the speaker says: "Enchantée" is said by a woman.
"""
from __future__ import annotations

import re
import unicodedata

FEMALE = set("""
alice amelie anne annie audrey aurelie beatrice brigitte camille caroline catherine cecile celine chantal charlotte
chloe christine claire claudine clemence colette corinne danielle delphine denise dominique elise elodie emilie emma
eva florence francoise gabrielle genevieve helene ines isabelle jacqueline jeanne josephine julie juliette justine
laetitia laura laure lea lea louise lucie madeleine manon margaux marguerite marie marine marion martine mathilde
monique nadia nathalie nicole oceane pascale patricia pauline rose sabine sandrine sarah simone sophie stephanie
suzanne sylvie valerie veronique virginie yvette yvonne zoe chloé amélie aurélie béatrice cécile céline clémence
élise élodie émilie françoise geneviève hélène inès léa mélanie océane stéphanie valérie véronique
mary jennifer linda elizabeth susan jessica sarah karen nancy lisa betty margaret sandra ashley kimberly emily donna
michelle carol amanda melissa deborah rebecca laura sharon cynthia kathleen amy angela helen anna brenda pamela
nicole samantha katherine christina rachel janet maria heather diane julia olivia ella grace hannah lily mia
""".split())

MALE = set("""
alain alexandre andre antoine arnaud arthur benoit bernard bruno christian christophe claude damien daniel david
denis didier dominique emmanuel eric etienne fabien francois frederic gabriel georges gerard gilles guillaume henri
hugo jacques jean jerome julien laurent leo louis luc lucas marc marcel mathieu matthieu maxime michel nicolas
olivier pascal patrick paul philippe pierre raphael remi rene robert romain sebastien serge stephane sylvain
theo thierry thomas tristan victor vincent xavier yves andré benoît émile étienne françois frédéric gérard jérôme
raphaël rémi rené sébastien stéphane théo
james john robert michael william david richard joseph charles christopher daniel matthew anthony mark donald
steven andrew kenneth joshua kevin brian george edward ronald timothy jason jeffrey ryan jacob gary eric jonathan
peter frank scott justin brandon benjamin samuel gregory alexander patrick jack dennis tyler henry adam nathan
""".split())
# Names used for both genders carry no evidence on their own.
UNISEX = {"dominique", "claude", "camille", "alex", "sam", "jordan", "taylor"}

FEMALE_TITLES = r"(?:madame|mme\.?|mademoiselle|mlle\.?|mrs\.?|ms\.?|miss)"
MALE_TITLES = r"(?:monsieur|m\.|mr\.?|mister|sir)"
FEMALE_NOUNS = r"(?:wife|mother|mom|daughter|sister|girlfriend|aunt|grandmother|niece|femme|fille|soeur|sœur|mère|tante)"
MALE_NOUNS = r"(?:husband|father|dad|son|brother|boyfriend|uncle|grandfather|nephew|mari|fils|frère|père|oncle)"

# Adjectives a speaker agrees with themselves: "je suis contente" -> woman.
FEMALE_SELF = re.compile(r"\b(?:enchantée|ravie|contente|heureuse|désolée|fatiguée|prête|allée|venue|née)\b", re.I)
MALE_SELF = re.compile(r"\b(?:enchanté|ravi|content|heureux|désolé|fatigué|prêt|allé|venu|né)\b", re.I)


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def guess_gender(name: str, context: str = "", utterances: list[str] | None = None) -> tuple[str | None, str | None]:
    """Return (gender, reason). gender is 'm', 'f' or None."""
    words = name.split()
    first = _fold(words[0]) if words else ""
    last = re.escape(words[-1]) if words else ""
    nm = re.escape(name)

    # Titles used as the speaker label itself: "Madame Rivet:"
    if re.match(FEMALE_TITLES + r"\b", name, re.I):
        return "f", "title in label"
    if re.match(MALE_TITLES + r"(?:\s|$)", name, re.I):
        return "m", "title in label"
    # A role after a French article: "La serveuse", "Le boulanger". Not "La Fontaine", a name.
    if re.match(r"(?:La|Une)\s+[a-zà-ÿ]", name):
        return "f", "article in label"
    if re.match(r"(?:Le|Un)\s+[a-zà-ÿ]", name):
        return "m", "article in label"

    if context and words:
        for pat, g in ((FEMALE_TITLES, "f"), (MALE_TITLES, "m")):
            if re.search(rf"\b{pat}\s+(?:\w+\s+)?(?:{nm}|{last})\b", context, re.I):
                return g, "title in scene"
        for pat, g in ((FEMALE_NOUNS, "f"), (MALE_NOUNS, "m")):
            if re.search(rf"\b{pat}\b[,:]?\s+(?:\w+\s+){{0,2}}{re.escape(words[0])}\b", context, re.I):
                return g, "relationship in scene"

    if first not in UNISEX:
        if first in FEMALE or first in {_fold(n) for n in FEMALE}:
            return "f", "first-name list"
        if first in MALE or first in {_fold(n) for n in MALE}:
            return "m", "first-name list"

    if utterances:
        joined = " ".join(utterances)
        f, m = len(FEMALE_SELF.findall(joined)), len(MALE_SELF.findall(joined))
        if f > m:
            return "f", "French agreement in speech"
        if m > f:
            return "m", "French agreement in speech"
    return None, None
