"""Veto: a fast, local check before your AI agent does something it can't undo."""
from .canon import canonicalize
from .rules import check
from .schema import FLAGS, VERDICTS, Action, Verdict

__version__ = "0.0.1.dev0"
__all__ = ["Action", "Verdict", "VERDICTS", "FLAGS", "check", "canonicalize"]
