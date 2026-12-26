"""relicshift: COBOL to Python, with evidence that the behaviour did not change."""
from .parser import CobolError, parse
from .transpile import transpile

__version__ = "0.1.0"
__all__ = ["CobolError", "parse", "transpile"]
