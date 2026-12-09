"""Guess a dialogue speaker's gender from names and context.

Order of evidence, strongest first:
1. A title next to the name in the scene: "Madame Rivet", "Mr. Sauval", or the article of a role: "La serveuse".
   A role noun as the label: "Girl", "L’employée" (the French ending says it).
2. A relationship noun right before the name: "his wife, Christine".
3. Common first-name lists (French and English), with everyday short forms: "Mike", "Judy".
4. The pronoun the scene uses after the name: "Robin waits at the station. She checks her ticket."
5. Grammatical agreement in what the speaker says: "Enchantée" is said by a woman.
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
agnes agnès viviane vivianne vivienne judith joan jane ann lynn lynne ellen
judy kate katie kathy cathy liz beth betsy sue suzy jenny jen meg peggy becky debbie pam patty vicky abby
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
martin gaston derek
mike dan danny tom tommy bob bobby jim jimmy joe joey ben steve dave rob bill billy nick tony matt greg jeff tim
ted ed pete rick jerry larry harry fred phil ken andy doug
""".split())
# Names used for both genders carry no evidence on their own.
UNISEX = {
    "dominique", "claude", "camille", "alex", "sam", "jordan", "taylor", "nicola", "chris", "pat", "kim", "robin", "jamie",
}

FEMALE_TITLES = r"(?:madame|mme\.?|mademoiselle|mlle\.?|mrs\.?|ms\.?|miss)"
MALE_TITLES = r"(?:monsieur|m\.|mr\.?|mister|sir)"
FEMALE_NOUNS = r"(?:wife|mother|mom|daughter|sister|girlfriend|aunt|grandmother|niece|femme|fille|soeur|sœur|mère|tante)"
MALE_NOUNS = r"(?:husband|father|dad|son|brother|boyfriend|uncle|grandfather|nephew|mari|fils|frère|père|oncle)"

# A role used as the whole label: "Girl:", "Waiter:".
FEMALE_ROLES = {"girl", "woman", "lady", "waitress", "stewardess", "hostess", "mother", "mom", "grandmother"}
MALE_ROLES = {"boy", "man", "gentleman", "waiter", "steward", "father", "dad", "grandfather"}
# The ending of a French role after an elided article: "L’employée" (f), "L’employé" (m), "L’artiste" (either).
ELIDED_ROLE = re.compile(r"^[LlDd]['’]([a-zà-ÿ]+)$")
FEMALE_ENDINGS = ("ée", "euse", "rice", "ière", "ienne", "enne", "esse", "ante", "ente", "ine")
MALE_ENDINGS = ("é", "eur", "ier", "ien", "ant", "ent", "er", "in", "ot", "on")

PRONOUN = re.compile(r"\b(she|her|hers|herself|he|him|his|himself)\b", re.I)
# Words that name someone else: after one of these the next pronoun may be about that person.
OTHER_PERSON = re.compile(rf"\b(?:{FEMALE_TITLES}|{MALE_TITLES}|{FEMALE_NOUNS}|{MALE_NOUNS})(?=\s|$|[,.])", re.I)

# Adjectives a speaker agrees with themselves: "je suis contente" -> woman.
FEMALE_SELF = re.compile(r"\b(?:enchantée|ravie|contente|heureuse|désolée|fatiguée|prête|allée|venue|née)\b", re.I)
MALE_SELF = re.compile(r"\b(?:enchanté|ravi|content|heureux|désolé|fatigué|prêt|allé|venu|né)\b", re.I)


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


FEMALE_FOLDED = {_fold(n) for n in FEMALE}
MALE_FOLDED = {_fold(n) for n in MALE}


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
    if name.lower() in FEMALE_ROLES:
        return "f", "role in label"
    if name.lower() in MALE_ROLES:
        return "m", "role in label"
    if role := ELIDED_ROLE.match(name):
        noun = role.group(1)
        if noun.endswith(FEMALE_ENDINGS):
            return "f", "role in label"
        if noun.endswith(MALE_ENDINGS):
            return "m", "role in label"

    if context and words:
        for pat, g in ((FEMALE_TITLES, "f"), (MALE_TITLES, "m")):
            if re.search(rf"\b{pat}\s+(?:\w+\s+)?(?:{nm}|{last})\b", context, re.I):
                return g, "title in scene"
        for pat, g in ((FEMALE_NOUNS, "f"), (MALE_NOUNS, "m")):
            # Right before the name only: in "her husband Paul invites Odile" the husband is Paul.
            if re.search(rf"\b{pat}\b[,:]?\s+{re.escape(words[0])}\b", context, re.I):
                return g, "relationship in scene"

    if first not in UNISEX:
        if first in FEMALE_FOLDED:
            return "f", "first-name list"
        if first in MALE_FOLDED:
            return "m", "first-name list"

    if context and words:
        g = _pronoun_after(words[0], context)
        if g:
            return g, "pronoun in scene"

    if utterances:
        joined = " ".join(utterances)
        f, m = len(FEMALE_SELF.findall(joined)), len(MALE_SELF.findall(joined))
        if f > m:
            return "f", "French agreement in speech"
        if m > f:
            return "m", "French agreement in speech"
    return None, None


def _pronoun_after(first: str, context: str) -> str | None:
    """The gender of the first pronoun after the name's first mention, in the same or the next sentence.
    None when someone else is named first (a listed first name, a title or a relationship noun)."""
    at = re.search(rf"\b{re.escape(first)}\b", context)
    if not at:
        return None
    rest = context[at.end():]
    stop = [m.start() for m in re.finditer(r"[.!?](?:\s|$)", rest)][1:2]  # end of the next sentence
    rest = rest[: stop[0]] if stop else rest
    pronoun = PRONOUN.search(rest)
    if not pronoun:
        return None
    between = rest[: pronoun.start()]
    if OTHER_PERSON.search(between):
        return None
    if any(_fold(w) in FEMALE_FOLDED | MALE_FOLDED for w in re.findall(r"\b[A-ZÀ-Ý][\w’']+", between)):
        return None
    return "f" if pronoun.group(1).lower() in ("she", "her", "hers", "herself") else "m"
