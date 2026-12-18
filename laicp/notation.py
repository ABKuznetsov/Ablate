"""Scientific labels for known fields. Storage keys and editable ASCII remain stable."""
import re

_ELEMENTS = """H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn
Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu
Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm
Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og""".split()
_ATOMIC_NUMBER = {symbol: z for z, symbol in enumerate(_ELEMENTS, 1)}
_SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_SUB = "₀₁₂₃₄₅₆₇₈₉"
_UP = str.maketrans("0123456789+-", _SUP + "⁺⁻")
_DOWN = str.maketrans("0123456789", _SUB)
_BASE = str.maketrans(_SUP + _SUB + "⁺⁻", "0123456789"*2 + "+-")
_KEY = re.compile(r"(?:([A-Z][a-z]?)-?([1-9][0-9]{0,2})|\^?([1-9][0-9]{0,2})-?([A-Z][a-z]?))")
_TOKEN = re.compile(r"(?<![\w.])(?:[A-Z][a-z]?-?[1-9][0-9]{0,2}|\^?[1-9][0-9]{0,2}-?[A-Z][a-z]?)(?!\w)")
_MASS = re.compile(r"([⁰¹²³⁴⁵⁶⁷⁸⁹]+)([A-Z][a-z]?)")


def shown(v, digits=6):
    if v is None:
        return "—"
    if v == 0:
        return "0"
    if abs(v) >= 1e7 or abs(v) < 0.001:
        return f"{v:.{digits-1}g}"
    return f"{float(f'{v:.{digits}g}'):,f}".rstrip("0").rstrip(".").replace(",", "\u2009").replace(".", ",")


def plain(text):
    """Convert a typeset isotope to the channel key, and a typeset formula to ASCII."""
    if not isinstance(text, str):
        return text
    match = _MASS.fullmatch(text)
    if match:
        return match[2] + match[1].translate(_BASE)
    return text.translate(_BASE)


def isotope(key):
    """Typeset a single isotope. Do not infer the meaning of arbitrary sample IDs."""
    if not key:
        return key
    m = _KEY.fullmatch(key)
    if not m:
        return key
    sym, n = m[1] or m[4], m[2] or m[3]
    if _ATOMIC_NUMBER.get(sym, 1000) > int(n):
        return key
    return n.translate(_UP) + sym


def channels(text):
    """Format complete channel tokens in known analytical labels."""
    return _TOKEN.sub(lambda m: isotope(m[0]), text)


def formula(text):
    """Stoichiometric numbers follow atoms or a bracket in chemical formulas."""
    return re.sub(r"(?<=[A-Za-z)\]])[0-9]+", lambda m: m[0].translate(_DOWN), text)


def species(text):
    """Ion notation used by the interference catalog, e.g. 40Ar35Cl+, 150Nd++."""
    match = re.fullmatch(r"(.+?)(?:\^([1-9][0-9]?)([+-])|([+]+|[-]+))?", text)
    if not match:
        return text
    body, amount, sign, repeated = match.groups()
    if repeated:
        amount, sign = str(len(repeated)), repeated[0]
        if len(repeated) == 1:
            ion = re.fullmatch(r"([0-9]*[A-Z][a-z]?|\[.+\])([2-9])", body)
            if ion:
                body, amount = ion.groups()
    if not re.fullmatch(r"(?:[A-Z][a-z]?|[0-9]|[()\[\]])+", body):
        return text
    if _KEY.fullmatch(body) and isotope(body) != body:
        body = isotope(body)
    else:
        body = re.sub(r"[0-9]+(?=[A-Z])", lambda m: m[0].translate(_UP), body)
        body = formula(body)
    return body + (("" if amount == "1" else amount) + sign).translate(_UP) if sign else body
