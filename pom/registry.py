"""Bounded deterministic oracle D.

Every operation states its argument names, a domain predicate, and a decision
procedure. A class C0 claim is valid only when a call validates and executes
inside these declared bounds; otherwise the machine abstains.

The keyword/forbid patterns are used to check a generator's translation of a
natural-language task into a call: they catch swapped operations (e.g. reading
"least prime dividing n" as a primality test) before the call is executed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from .classes import ReasonCode


@dataclass(frozen=True)
class Call:
    op: str
    args: dict[str, int]


@dataclass
class Outcome:
    ok: bool
    value: str | None = None
    reason: ReasonCode | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_prime_proc(n: int) -> bool:
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    # Deterministic for all n < 2**64.
    for a in (2, 325, 9375, 28178, 450775, 9780504, 1795265022):
        a %= n
        if a == 0:
            continue
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def _factor_proc(n: int) -> list[tuple[int, int]]:
    facts: list[tuple[int, int]] = []
    e = 0
    while n % 2 == 0:
        n //= 2
        e += 1
    if e:
        facts.append((2, e))
    d = 3
    while d * d <= n:
        e = 0
        while n % d == 0:
            n //= d
            e += 1
        if e:
            facts.append((d, e))
        d += 2
    if n > 1:
        facts.append((n, 1))
    return facts


def _fmt_factors(facts: list[tuple[int, int]]) -> str:
    parts = []
    for p, e in facts:
        parts.append(f"{p}^{e}" if e > 1 else f"{p}")
    return " * ".join(parts)


def _op_is_prime(a: dict[str, int]) -> str:
    return "yes" if _is_prime_proc(a["n"]) else "no"


def _op_factor(a: dict[str, int]) -> str:
    return _fmt_factors(_factor_proc(a["n"]))


def _op_modexp(a: dict[str, int]) -> str:
    return str(pow(a["a"] % a["m"], a["b"], a["m"]))


def _op_gcd(a: dict[str, int]) -> str:
    import math

    return str(math.gcd(a["a"], a["b"]))


def _op_spf(a: dict[str, int]) -> str:
    facts = _factor_proc(a["n"])
    return str(facts[0][0])


def _op_tau(a: dict[str, int]) -> str:
    n = a["n"]
    total = 1
    for _, e in _factor_proc(n):
        total *= e + 1
    return str(total)


def _op_sigma(a: dict[str, int]) -> str:
    n = a["n"]
    total = 1
    for p, e in _factor_proc(n):
        total *= (p ** (e + 1) - 1) // (p - 1)
    return str(total)


def _op_crt(a: dict[str, int]) -> str:
    import math

    a1, m, b1, n = a["a"], a["m"], a["b"], a["n"]
    if math.gcd(m, n) != 1:
        raise ValueError("moduli are not coprime")
    inv = pow(m, -1, n)
    x = (a1 + m * (((b1 - a1) * inv) % n)) % (m * n)
    return str(x)


# ---------------------------------------------------------------------------
# Validation (deterministic checks applied to a parsed or translated call)
# ---------------------------------------------------------------------------

def _domain_all(args: dict[str, int], lo: int, hi: int, names: tuple[str, ...] | None = None) -> bool:
    for k, v in args.items():
        if names is not None and k not in names:
            continue
        if not (_is_int(v) and lo <= v <= hi):
            return False
    return True


def _dom_is_prime(a: dict[str, int]) -> bool:
    return _domain_all(a, 2, 10 ** 15)


def _dom_factor(a: dict[str, int]) -> bool:
    return _domain_all(a, 2, 10 ** 12)


def _dom_modexp(a: dict[str, int]) -> bool:
    return _domain_all(a, 0, 10 ** 15, names=("a", "b", "m")) and _domain_all(a, 1, 10 ** 15, names=("m",)) and a["b"] <= 10 ** 9


def _dom_gcd(a: dict[str, int]) -> bool:
    return _domain_all(a, 0, 10 ** 18) and not (a["a"] == 0 and a["b"] == 0)


def _dom_spf(a: dict[str, int]) -> bool:
    return _domain_all(a, 2, 10 ** 12)


def _dom_tau(a: dict[str, int]) -> bool:
    return _domain_all(a, 1, 10 ** 12)


def _dom_sigma(a: dict[str, int]) -> bool:
    return _domain_all(a, 1, 10 ** 9)


def _dom_crt(a: dict[str, int]) -> bool:
    import math

    if not _domain_all(a, 0, 10 ** 12):
        return False
    m, n = a["m"], a["n"]
    if m < 1 or n < 1:
        return False
    if a["a"] >= m or a["b"] >= n:
        return False
    if m * n > 10 ** 15:
        return False
    return math.gcd(m, n) == 1


OPS: dict[str, dict[str, Any]] = {
    "is_prime": {
        "args": ("n",),
        "fn": _op_is_prime,
        "domain": _dom_is_prime,
        "keywords": r"\bprime\b|\bprimality\b|素数",
        "forbids": r"\bfactor(?:s|ization|isation)?\b|\bdivisor(?:s)?\b|\bdivid(?:e|es|ing)\b|\bsmallest\b|\bleast\b|\bhow many\b|\bsum\b|\bnumber of\b",
        "desc": "Primality test: n -> yes/no (deterministic Miller-Rabin, n <= 1e15).",
    },
    "factor": {
        "args": ("n",),
        "fn": _op_factor,
        "domain": _dom_factor,
        "keywords": r"prime factor(?:ization|isation)?|prime decomposition|prime factor|product of primes|素因数",
        "forbids": r"\bsmallest\b|\bleast\b|\bhow many\b|\bsum\b|\bnumber of\b",
        "desc": "Prime factorization: n -> p^e * q^f ... (n <= 1e12).",
    },
    "modexp": {
        "args": ("a", "b", "m"),
        "fn": _op_modexp,
        "domain": _dom_modexp,
        "keywords": r"\bmod\b|\bmodulo\b|\bremainder\b|raised to|to the power|\^",
        "forbids": r"\bdivisors?\b|\bsum of\b|\bgcd\b|\bgreatest common\b",
        "desc": "Modular exponentiation: a^b mod m (m <= 1e15, b <= 1e9).",
    },
    "gcd": {
        "args": ("a", "b"),
        "fn": _op_gcd,
        "domain": _dom_gcd,
        "keywords": r"\bgcd\b|greatest common divisor|highest common factor|divides both|common divisor",
        "forbids": r"\bmod\b|\bmodulo\b|\bprime\b|\bhow many\b|\bsum\b",
        "desc": "Greatest common divisor: gcd(a, b) (a, b <= 1e18).",
    },
    "smallest_prime_factor": {
        "args": ("n",),
        "fn": _op_spf,
        "domain": _dom_spf,
        "keywords": r"smallest prime|least prime",
        "forbids": r"\bhow many\b|\bsum\b",
        "desc": "Smallest prime factor: n -> p (n <= 1e12).",
    },
    "tau": {
        "args": ("n",),
        "fn": _op_tau,
        "domain": _dom_tau,
        "keywords": r"number of (?:positive )?divisors|how many (?:positive )?divisors|divisors does .* have|integers? dividing|count of (?:positive )?divisors",
        "forbids": r"\bsum\b|\badd up\b|\bprime factor",
        "desc": "Divisor count tau(n) (n <= 1e12).",
    },
    "sigma": {
        "args": ("n",),
        "fn": _op_sigma,
        "domain": _dom_sigma,
        "keywords": r"sum of (?:all )?(?:positive )?divisors|divisors .* add up|divisors add up",
        "forbids": r"\bhow many\b|\bnumber of divisors\b",
        "desc": "Sum of divisors sigma(n) (n <= 1e9).",
    },
    "crt": {
        "args": ("a", "m", "b", "n"),
        "fn": _op_crt,
        "domain": _dom_crt,
        "keywords": r"≡|\bcongruen|\(mod\b|mod \d+ and",
        "forbids": r"\bprime\b|\bsum\b|\bdivisor\b",
        "desc": "CRT: smallest x >= 0 with x = a (mod m), x = b (mod n), gcd(m,n)=1 (m*n <= 1e15).",
    },
}


def validate_shape(op: str, args: Any) -> tuple[bool, str]:
    """Check op exists and args have exactly the declared integer keys."""
    if op not in OPS:
        return False, f"unsupported op: {op!r}"
    if not isinstance(args, dict):
        return False, "args is not an object"
    want = set(OPS[op]["args"])
    got = set(args.keys())
    if got != want:
        return False, f"args keys {sorted(got)} != expected {sorted(want)}"
    for k in want:
        if not _is_int(args[k]):
            return False, f"arg {k} is not an integer"
    return True, "ok"


def numbers_in_text(args: dict[str, int], text: str) -> tuple[bool, list[str]]:
    """Every integer argument must occur as a standalone token in the task text."""
    missing = []
    for k, v in args.items():
        if not re.search(rf"(?<!\d){re.escape(str(v))}(?!\d)", text):
            missing.append(f"{k}={v}")
    return (not missing), missing


def keyword_match(op: str, text: str) -> tuple[bool, str]:
    """The task text must contain the op's keyword family and none of its forbids."""
    meta = OPS[op]
    kw = meta["keywords"]
    fb = meta["forbids"]
    if not re.search(kw, text, re.IGNORECASE):
        return False, "keyword family absent"
    if fb and re.search(fb, text, re.IGNORECASE):
        return False, "forbidden keyword present"
    return True, "ok"


def execute(call: Call) -> Outcome:
    """Validate and run one bounded call. Never raises for bad input."""
    ok, detail = validate_shape(call.op, call.args)
    if not ok:
        return Outcome(False, reason=ReasonCode.ABSTAIN_UNSUPPORTED_OP, detail={"error": detail})
    meta = OPS[call.op]
    if not meta["domain"](call.args):
        return Outcome(False, reason=ReasonCode.ABSTAIN_OUT_OF_DOMAIN,
                       detail={"op": call.op, "args": call.args})
    try:
        value = meta["fn"](call.args)
    except Exception as exc:  # domain functions should prevent this; never deliver on error
        return Outcome(False, reason=ReasonCode.ABSTAIN_OUT_OF_DOMAIN,
                       detail={"op": call.op, "args": call.args, "error": str(exc)})
    return Outcome(True, value=value, detail={"op": call.op, "args": call.args})
