from typing import TextIO

from .bibdatabase import BibDatabase
from .bparser import BibTexParser

def load(bibtex_file: TextIO, parser: BibTexParser | None = ...) -> BibDatabase: ...
