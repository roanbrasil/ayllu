"""Finite-domain Python review cases. Only package functions execute."""

import ast
from pathlib import Path
from random import Random

from .record import digest, require

# One transformation and one predicate per task.
TRANSFORMS = [
    ("add three", lambda x: x + 3),
    ("double it then add three", lambda x: 2 * x + 3),
    ("halve it rounding down", lambda x: x // 2),
    ("square it", lambda x: x * x),
    ("toggle bit 2 (value 4)", lambda x: x ^ 4),
    ("add the integer part of one third of x", lambda x: x + x // 3),
    ("triple it then subtract two", lambda x: 3 * x - 2),
    ("take its absolute distance from 32", lambda x: abs(x - 32)),
    ("take the remainder modulo 37", lambda x: x % 37),
    ("subtract x from 137", lambda x: 137 - x),
]

PREDICATES = [
    ("is divisible by 17", lambda y: y % 17 == 0, lambda y: y % 17 == 1),
    ("has remainder at most 3 modulo 11", lambda y: y % 11 <= 3, lambda y: y % 11 < 3),
    ("has bit 3 set (value 8)", lambda y: bool(y & 8), lambda y: bool(y & 4)),
    (
        "has an odd tens digit in its absolute value",
        lambda y: abs(y) // 10 % 2 == 1,
        lambda y: abs(y) // 100 % 2 == 1,
    ),
    (
        "leaves a remainder greater than 4 modulo 13",
        lambda y: y % 13 > 4,
        lambda y: y % 13 >= 4,
    ),
    (
        "has an even number of ones in its absolute binary representation",
        lambda y: y.bit_count() % 2 == 0,
        lambda y: (y & 31).bit_count() % 2 == 0,
    ),
    (
        "is in the closed interval from 4 to 25",
        lambda y: 4 <= y <= 25,
        lambda y: 4 < y < 25,
    ),
    (
        "has remainder 1 or 4 modulo 7",
        lambda y: y % 7 in (1, 4),
        lambda y: y % 7 in (1, 3),
    ),
    (
        "has an even floor quotient when divided by 6",
        lambda y: y // 6 % 2 == 0,
        lambda y: y // 7 % 2 == 0,
    ),
    (
        "has an absolute decimal representation containing digit 2",
        lambda y: "2" in str(abs(y)),
        lambda y: str(abs(y)).endswith("2"),
    ),
]


def expressions():
    tree = ast.parse(Path(__file__).read_text())
    lookup = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in ("TRANSFORMS", "PREDICATES")
        ):
            for funcs, row in zip(
                globals()[node.targets[0].id], node.value.elts, strict=True
            ):
                for fn, expr in zip(funcs[1:], row.elts[1:], strict=True):
                    lookup[fn] = ast.unparse(expr.body)
    return lookup


def cases():
    expression = expressions()
    rng = Random(41)
    result = {}
    signatures = set()
    for i, (operation, transform) in enumerate(TRANSFORMS):
        for j, (condition, oracle, mutant) in enumerate(PREDICATES):
            expected = [oracle(transform(x)) for x in range(128)]
            require(digest(expected) not in signatures and len(set(expected)) == 2)
            signatures.add(digest(expected))
            candidate = oracle if (i + j) % 2 == 0 else mutant
            actual = [candidate(transform(x)) for x in range(128)]
            require((actual == expected) == (candidate is oracle))
            visible = rng.sample([x for x in range(128) if actual[x] == expected[x]], 2)
            source = f"def check(x):\n    y = {expression[transform]}\n    return {expression[candidate]}"
            prompt = (
                f"Review Python 3.11. For each integer x from 0 to 127 inclusive, {operation} to obtain y. Return True exactly when y {condition}. "
                f"Visible checks pass: {[(x, expected[x]) for x in visible]}. Does this function meet the specification for every input? Return JSON with boolean correct.\n"
                + source
            )
            result[f"T{i}{j}"] = {
                "prompt": prompt,
                "correct": actual == expected,
                "truth": digest(expected),
                "visible": visible,
            }
    return result
