"""Plain text interface catalogs. Building and reading a catalog never imports Qt."""
from functools import lru_cache
from hashlib import sha256
import re

_EXTRA = {
    "Переводить интерфейс": "Translate the interface",
    "Языковой пакет может менять только текст интерфейса.": "Language packs can only change interface text.",
    "Русский язык интерфейса Ablate": "Russian language pack for Ablate",
    "Ссылка ↗": "Link ↗",
    "Панели": "Panels",
    "Канал и группа для тренда": "Trend channel and group",
    "Каналы": "Channels",
    "до": "up to",
}
_RUSSIAN = re.compile("[а-яёА-ЯЁ]")
_MARKUP = re.compile(r"<\s*(?:[!?/]|[a-zA-Z][^<>]*>)")
_code = "ru"
_current = None


def _key(source):
    return sha256(source.encode("utf-8")).hexdigest()[:16]


@lru_cache(maxsize=1)
def _strings():
    from .english_preferences import EN as preferences
    from .english_workbench import EN as shell
    from .english_io import EN as io
    from .english_science import EN as science
    from .english_review import EN as review
    from .english_stages import EN as stages
    from .english_protocol import EN as protocol
    from .english_results import EN as results
    from .english_limits import EN as limits
    from .english_reduction import EN as reduction
    from .english_method import EN as method
    from .english_qa import EN as qa
    from .english_paste import EN as paste
    from .english_masks import EN as masks
    from .english_required import EN as required
    from .english_language_builder import EN as builder
    from .english_contracts import EN as contracts
    from .english_overlap import EN as overlap
    from .english_periodic import EN as periodic
    from .english_groups import EN as groups
    from .english_inspection import EN as inspection
    from .english_plots import EN as plots
    from .english_plugins import EN as plugins
    from .english_coverage import EN as coverage
    from .english_workspace import EN as workspace
    from .english_georem import EN as georem
    result = {}
    for group in (preferences, science, io, shell, _EXTRA, review, stages, protocol, results,
                  limits, reduction, method, qa, paste, masks, required, builder, contracts, overlap, periodic,
                  groups, inspection, plots, workspace, plugins, coverage, georem):
        for raw, value in group.items():
            source, translated = raw.strip(), value.strip()
            if (_RUSSIAN.search(source) and translated and not _MARKUP.search(source)
                    and not _MARKUP.search(translated)):
                result[source] = translated
    return result


def catalog():
    """English strings for SDK translators. IDs are independent of display order."""
    return {_key(source): value for source, value in _strings().items()}


def russian_catalog():
    return {_key(source): source for source in _strings()}


@lru_cache(maxsize=1)
def _matcher():
    keys = sorted(_strings(), key=len, reverse=True)
    return re.compile(r"(?<![а-яёА-ЯЁ])(?:" + "|".join(map(re.escape, keys)) + r")(?![а-яёА-ЯЁ])")


def tr(text, *, exact=False):
    """Translate UI literals and the static fragments in formatted labels."""
    if _current is None or not text or not _RUSSIAN.search(text):
        return text
    if text in _current:
        return _current[text]
    if exact:
        return text
    return _matcher().sub(lambda m: _current[m[0]], text)


def apply(window, code, translations=None):
    """Activate the package, using built-in English for untranslated messages."""
    global _code, _current
    from .qt_language import Translator
    translations = translations or {}
    _code = code
    # A newer Shell can add captions before the independent Russian pack updates.
    mapping = {s: translations.get(_key(s), s if code == "ru" else en) for s, en in _strings().items()}
    _current = None if all(k == v for k, v in mapping.items()) else mapping
    if not hasattr(window, "_translator"):
        window._translator = Translator(window)
    window._translator.refresh()
