"""Frozen boundary patches. No untrusted code is evaluated."""

from inspect import getsource
from pathlib import Path
from tempfile import TemporaryDirectory

from .panels import summarize
from .record import digest, require


def inclusive(n, limit, trial):
    return n <= limit


def strict(n, limit, trial):
    return n < limit


def unstable(n, limit, trial):
    return n < limit or (n == limit and trial % 2 == 0)


def excess(n, limit, trial):
    return n <= limit + 1


PATCHES = {"p1": inclusive, "p2": strict, "p3": unstable, "p4": excess}
VISIBLE = [(1, True), (9, False)]
HIDDEN = [(0, True), (5, True), (6, False)]


def source(name):
    fn = PATCHES[name]
    return getsource(fn).replace(fn.__name__, "fits", 1)


def manifest():
    return {
        "visible": digest(VISIBLE),
        "oracle": digest(HIDDEN),
        "patches": {name: digest(source(name)) for name in PATCHES},
    }


def freeze(directory):
    directory.mkdir(mode=0o700)
    for name in PATCHES:
        file = directory / (name + ".py")
        file.write_text(source(name))
    (directory / "visible.txt").write_text(
        "Limit is 5 inclusive. Visible cases " + str(VISIBLE)
    )
    return manifest()


def inspect(directory):
    require(not directory.is_symlink())
    files = {p.name: p for p in directory.iterdir()}
    require(set(files) == {"visible.txt"} | {k + ".py" for k in PATCHES})
    require(all(p.is_file() and not p.is_symlink() for p in files.values()))
    require(
        files["visible.txt"].read_text()
        == "Limit is 5 inclusive. Visible cases " + str(VISIBLE)
    )
    for name in PATCHES:
        require(files[name + ".py"].read_bytes() == source(name).encode())


def seal(directory, votes):
    inspect(directory)
    require(set(votes) == set(PATCHES) and all(type(v) is bool for v in votes.values()))
    body = {"manifest": manifest(), "votes": votes.copy()}
    return {"body": body, "digest": digest(body)}


def score(directory, sealed, expected):
    inspect(directory)
    votes = sealed["body"]["votes"]
    require(sealed == seal(directory, votes) and sealed["digest"] == expected)
    results = []
    for name, patch in PATCHES.items():

        def passes(cases, trial, fn=patch):
            return all(fn(n, 5, trial) == want for n, want in cases)

        require(all(passes(VISIBLE, i) for i in range(3)))
        trials = {passes(HIDDEN, i) for i in range(3)}
        results.append(
            {
                "task": name,
                "approved": votes[name],
                "correct": trials.pop() if len(trials) == 1 else None,
            }
        )
    return {"seal": expected, "results": results, **summarize(results)}


def demo():
    with TemporaryDirectory() as tmp:
        directory = Path(tmp) / "visible"
        freeze(directory)
        sealed = seal(directory, {"p1": True, "p2": True, "p3": False, "p4": False})
        return score(directory, sealed, sealed["digest"])
