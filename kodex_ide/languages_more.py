"""More language profiles and the file-name / fence-label lookup."""
from __future__ import annotations

from .languages import C, CPP, CSHARP, JAVA, JS, PYTHON, Lang, _w

GO = Lang(
    'Go', line=('//',), block=('/*', '*/'), backtick=True,
    keywords=_w('break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var'),
    constants=_w('true false nil iota'),
    builtins=_w('fmt len cap make new append panic recover print println string int int64 error byte rune bool'),
)
TYPESCRIPT = Lang(
    'TypeScript', line=JS.line, block=JS.block, backtick=True, decorators=True,
    keywords=JS.keywords | _w('abstract any asserts bigint constructor declare infer is keyof module never object override satisfies symbol type unknown'),
    constants=JS.constants, builtins=JS.builtins | _w('unknown any never keyof'),
)
RUST = Lang(
    'Rust', line=('//',), block=('/*', '*/'), single=False,
    keywords=_w('as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move mut pub ref return self static struct super trait type unsafe use where while'),
    constants=_w('true false None Some Ok Err Self'),
    builtins=_w('println vec String Vec Option Result Box'),
)
SHELL = Lang(
    'Shell', line=('#',), types=False,
    keywords=_w('if then else elif fi for while do done case esac function in return exit local export source'),
    builtins=_w('echo cd ls cat grep sed awk mkdir rm cp mv sudo apt npm git python3 pip'),
)
JSON = Lang('JSON', single=False, types=False, constants=_w('true false null'))
YAML = Lang('YAML', line=('#',), types=False, constants=_w('true false null yes no'))
SQL = Lang(
    'SQL', line=('--',), block=('/*', '*/'), ci=True, types=False,
    keywords=_w('select from where insert into values update set delete create table drop alter add index join left right inner outer on group by order having limit offset and or not null as distinct union primary key foreign references default unique'),
)
HTML = Lang('HTML', block=('<!--', '-->'), tags=True, types=False)
CSS = Lang('CSS', block=('/*', '*/'), types=False)
XML = Lang('XML', block=('<!--', '-->'), tags=True, types=False)
TOML = Lang('TOML', line=('#',), types=False,
            keywords=_w('true false'))
ENVIRONMENT = Lang('Environment', line=('#',), types=False)
DOCKER = Lang('Dockerfile', line=('#',), types=False,
              keywords=_w('ADD ARG CMD COPY ENTRYPOINT ENV EXPOSE FROM HEALTHCHECK LABEL MAINTAINER ONBUILD RUN SHELL STOPSIGNAL USER VOLUME WORKDIR'))

BY_EXTENSION = {
    '.py': PYTHON, '.pyw': PYTHON, '.js': JS, '.mjs': JS, '.cjs': JS, '.jsx': JS, '.ts': TYPESCRIPT, '.tsx': TYPESCRIPT,
    '.java': JAVA, '.kt': JAVA, '.cs': CSHARP, '.c': C, '.h': C, '.cpp': CPP, '.cc': CPP, '.hpp': CPP, '.hh': CPP,
    '.go': GO, '.rs': RUST, '.sh': SHELL, '.bash': SHELL, '.zsh': SHELL, '.json': JSON, '.yml': YAML, '.yaml': YAML,
    '.toml': TOML, '.sql': SQL, '.html': HTML, '.htm': HTML, '.xml': XML, '.css': CSS,
}
BY_NAME = {'makefile': SHELL, 'justfile': SHELL}
BY_HINT = {
    'python': PYTHON, 'py': PYTHON, 'javascript': JS, 'js': JS, 'typescript': TYPESCRIPT, 'ts': TYPESCRIPT, 'tsx': TYPESCRIPT, 'jsx': JS,
    'java': JAVA, 'csharp': CSHARP, 'cs': CSHARP, 'c#': CSHARP, 'c': C, 'cpp': CPP, 'c++': CPP, 'go': GO,
    'rust': RUST, 'rs': RUST, 'bash': SHELL, 'sh': SHELL, 'shell': SHELL, 'zsh': SHELL, 'json': JSON,
    'yaml': YAML, 'yml': YAML, 'toml': TOML, 'sql': SQL, 'html': HTML, 'xml': XML, 'css': CSS,
}


def language_for(name: str) -> Lang | None:
    """A language from a file name or a markdown fence label. None means plain text."""
    key = name.strip().lower()
    if key in BY_HINT:
        return BY_HINT[key]
    base = key.rsplit('/', 1)[-1]
    if base.startswith('dockerfile'):
        return DOCKER
    if base.startswith('.env'):
        return ENVIRONMENT
    if base in BY_NAME:
        return BY_NAME[base]
    dot = base.rfind('.')
    return BY_EXTENSION.get(base[dot:]) if dot != -1 else None
