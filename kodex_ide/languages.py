"""Language profiles for the built-in syntax highlighter."""
from __future__ import annotations

from dataclasses import dataclass


def _w(text: str) -> frozenset[str]:
    return frozenset(text.split())


@dataclass(frozen=True)
class Lang:
    name: str
    line: tuple[str, ...] = ()
    block: tuple[str, str] | None = None
    single: bool = True       # 'single quoted' strings
    double: bool = True       # "double quoted" strings
    triple: bool = False      # Python style triple quotes
    backtick: bool = False
    keywords: frozenset[str] = frozenset()
    constants: frozenset[str] = frozenset()
    builtins: frozenset[str] = frozenset()
    preproc: bool = False
    decorators: bool = False
    types: bool = True        # Capitalised words are types
    tags: bool = False        # <html> tags
    ci: bool = False          # case-insensitive keywords (SQL)


PYTHON = Lang(
    'Python', line=('#',), triple=True, decorators=True,
    keywords=_w('and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield'),
    constants=_w('True False None self cls'),
    builtins=_w('print len range int str float bool list dict set tuple open isinstance super type enumerate zip map filter sum min max abs sorted reversed any all repr input object bytes format getattr setattr hasattr'),
)
JS = Lang(
    'JavaScript', line=('//',), block=('/*', '*/'), backtick=True, decorators=True,
    keywords=_w('abstract as async await break case catch class const continue debugger declare default delete do else enum export extends finally for from function get if implements import in instanceof interface let namespace new of package private protected public readonly return set static super switch this throw try type typeof var void while with yield'),
    constants=_w('true false null undefined NaN Infinity'),
    builtins=_w('console window document Math JSON Object Array String Number Boolean Promise Map Set Date Error require module exports process'),
)
JAVA = Lang(
    'Java', line=('//',), block=('/*', '*/'), decorators=True,
    keywords=_w('abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package permits private protected public record return sealed short static strictfp super switch synchronized this throw throws transient try var void volatile while yield'),
    constants=_w('true false null'),
    builtins=_w('String System Object Integer List Map Set Math Optional'),
)
CSHARP = Lang(
    'C#', line=('//',), block=('/*', '*/'), preproc=True,
    keywords=_w('abstract as async await base bool break byte case catch char checked class const continue decimal default delegate do double else enum event explicit extern finally fixed float for foreach goto if implicit in init int interface internal is lock long namespace new object operator out override params private protected public readonly record ref return sbyte sealed short sizeof static string struct switch this throw try typeof uint ulong unchecked unsafe ushort using var virtual void volatile while get set'),
    constants=_w('true false null'),
)
C = Lang(
    'C', line=('//',), block=('/*', '*/'), preproc=True, types=False,
    keywords=_w('auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while bool'),
    constants=_w('NULL true false'),
    builtins=_w('printf malloc calloc free size_t uint8_t uint16_t uint32_t uint64_t int8_t int16_t int32_t int64_t FILE'),
)
CPP = Lang(
    'C++', line=('//',), block=('/*', '*/'), preproc=True,
    keywords=C.keywords | _w('catch class constexpr delete explicit final friend namespace new noexcept operator override private protected public template this throw try typename using virtual'),
    constants=_w('NULL nullptr true false'), builtins=C.builtins | _w('std string vector map cout cin endl'),
)
