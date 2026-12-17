"""Deterministic parser for standard phrasings (no model involved).

This is the cheap first line of C0 handling: if a task matches a known
template, the call is produced without any probabilistic component. Texts that
do not match here are candidates for the generator translation path, which is
checked by pom.registry keyword/number checks before execution.
"""
from __future__ import annotations

import re

from .registry import Call

# Normalisation keeps the matching simple: lower-case, trimmed, collapsed spaces.
_PATTERNS: list[tuple[str, re.Pattern[str], tuple[str, ...]]] = [
    ("is_prime", re.compile(r"^is (\d+) a prime number\?$"), ("n",)),
    ("is_prime", re.compile(r"^determine whether (\d+) is prime\.$"), ("n",)),
    ("factor", re.compile(r"^find the prime factorization of (\d+)\.$"), ("n",)),
    ("factor", re.compile(r"^write (\d+) as a product of primes\.$"), ("n",)),
    ("modexp", re.compile(r"^compute (\d+)\^(\d+) mod (\d+)\.$"), ("a", "b", "m")),
    ("modexp", re.compile(r"^calculate (\d+)\^(\d+) mod (\d+)\.$"), ("a", "b", "m")),
    ("gcd", re.compile(r"^compute gcd\((\d+), (\d+)\)\.$"), ("a", "b")),
    ("gcd", re.compile(r"^what is the greatest common divisor of (\d+) and (\d+)\?$"), ("a", "b")),
    ("smallest_prime_factor", re.compile(r"^find the smallest prime factor of (\d+)\.$"), ("n",)),
    ("smallest_prime_factor", re.compile(r"^what is the least prime divisor of (\d+)\?$"), ("n",)),
    ("tau", re.compile(r"^how many positive divisors does (\d+) have\?$"), ("n",)),
    ("tau", re.compile(r"^compute the number of divisors of (\d+)\.$"), ("n",)),
    ("sigma", re.compile(r"^compute the sum of divisors of (\d+)\.$"), ("n",)),
    ("sigma", re.compile(r"^what is the sum of all positive divisors of (\d+)\?$"), ("n",)),
    (
        "crt",
        re.compile(r"^solve x ≡ (\d+) \(mod (\d+)\), x ≡ (\d+) \(mod (\d+)\) for the smallest nonnegative x\.$"),
        ("a", "m", "b", "n"),
    ),
    (
        "crt",
        re.compile(r"^find the smallest nonnegative x with x = (\d+) mod (\d+) and x = (\d+) mod (\d+)\.$"),
        ("a", "m", "b", "n"),
    ),
]


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).lower()


def parse(text: str) -> Call | None:
    """Return a Call if the text matches a standard template, else None."""
    norm = normalize(text)
    for op, rx, names in _PATTERNS:
        m = rx.match(norm)
        if m:
            return Call(op=op, args={name: int(g) for name, g in zip(names, m.groups())})
    return None
