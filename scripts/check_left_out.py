"""Exits non-zero when a site-packages folder still holds a distribution that scripts/left-out-packages.txt names,
or when the list names one the app needs: a requirement of the distributions its walked packages come from, or
the distribution of a package it imports only when it calls the model (openskydive_bridge.doctor).

Usage: check_left_out.py <list> <site-packages folder>, with PYTHONPATH set to the bridge folder.
"""

import re
import sys
from importlib.metadata import Distribution, distributions
from pathlib import Path

from openskydive_bridge.doctor import CALL_TIME_PACKAGES, WALKED

# A list line and a Requires-Dist value both start with a distribution name (PEP 508).
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def canonical(name: str) -> str:
    """The name as pip compares it: PyJWT, pyjwt and py_jwt are one distribution (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def listed_names(text: str) -> dict[str, str]:
    """Each name on the list, by its canonical form, as the list spells it; # starts a comment."""
    names: dict[str, str] = {}
    for line in text.splitlines():
        found = NAME.match(line.partition("#")[0].strip())
        if found:
            names[canonical(found.group())] = found.group()
    return names


def imports(dist: Distribution) -> set[str]:
    """The top-level modules and packages a distribution installed, from its RECORD."""
    tops: set[str] = set()
    for file in dist.files or []:
        top = file.parts[0]
        # RECORD also lists launchers outside site-packages (..) and the distribution's own metadata.
        if top != ".." and not top.endswith(".dist-info") and top != "__pycache__":
            tops.add(top.removesuffix(".py"))
    return tops


def problems(listed: dict[str, str], site: Path) -> list[str]:
    installed = {canonical(dist.name): dist for dist in distributions(path=[str(site)])}
    providers: dict[str, list[Distribution]] = {}
    for dist in installed.values():
        for top in imports(dist):
            providers.setdefault(top, []).append(dist)
    found = [f"{dist.name} is on the list and still installed" for name, dist in installed.items() if name in listed]
    walked = {package.partition(".")[0] for package in WALKED}
    for app in {dist.name: dist for package in walked for dist in providers.get(package, [])}.values():
        # Every requirement counts, whatever its marker: the guard errs towards keeping a distribution.
        for requirement in app.requires or []:
            name = NAME.match(requirement)
            if name and canonical(name.group()) in listed:
                found.append(f"{listed[canonical(name.group())]} is a requirement of {app.name}, whose code the app runs")
    for package in CALL_TIME_PACKAGES:
        if package not in providers:
            found.append(f"no installed distribution provides {package}, which the app imports when it calls the model")
        for dist in providers.get(package, []):
            if canonical(dist.name) in listed:
                found.append(f"{dist.name} provides {package}, which the app imports when it calls the model")
    return found


def main(arguments: list[str]) -> None:
    listing, site = Path(arguments[0]), Path(arguments[1])
    listed = listed_names(listing.read_text(encoding="utf-8"))
    found = problems(listed, site)
    if found:
        sys.exit(f"{listing.name}: " + "; ".join(found))
    print(f"None of the {len(listed)} distributions on {listing.name} is installed or needed: {site}")


if __name__ == "__main__":
    main(sys.argv[1:])
