#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Build a JSON library from the packages one or more submission files list.

Pulls the packages of each ``submissions/<namespace>/<dataset>`` file into an
empty output folder, as ``simready-manage pull --no-convert`` does, and writes
``library.json`` there: one record per asset, holding what the package says
about itself, and for each namespace the name it is displayed under. Of an
asset a file lists more than once, the last line is pulled: its newest version.
Each function below takes one source, and is named for it:

    pull_packages          the packages the file lists         <output>/<namespace>/<dataset>/<asset>/
    read_submission_urls   the submission file                 source URL, owner, commit
    read_namespace_cards   namespaces/<namespace>.json         display name and URL of a namespace
    read_namespace_logos   namespaces/<namespace>.logo.png     the logo of a namespace
    read_category_trees    namespaces/<namespace>.categories.json  the categories a namespace arranges
                                                                   its assets in; asset_places gives
                                                                   the places of each asset
    read_sidecars          manifest.csv and .metadata/         validation and benchmark results
    read_sidecar_header    .metadata/<asset>_validation.json   profile and tool versions
    read_packaging         com.nvidia.simready.packaging.json  package id and license
    read_usd_metadata      the root USD's SimReady_Metadata    category, mass, extents, variants
    find_thumbnail         .thumbs/256x256/<root usd>.png
    load_feature_names     the installed tiers' features/      display names for feature ids
                           and capabilities/

Nothing here runs a validator or edits a package. A source an asset does not
carry is listed under ``missing`` in its record, and the record is written
anyway: that is a finding about the asset, and the page shows it as one.

Usage:
    python index_to_library.py <submission file> [<submission file> ...] --output-dir <dir>
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import dataclasses
import json
import logging
import os
import shutil
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("index_to_library")

PACKAGING_FILE = "com.nvidia.simready.packaging.json"
METADATA_DIR = ".metadata"
USD_SUFFIXES = (".usd", ".usda", ".usdc")
# What the validation sidecar records besides the per-feature results.
SIDECAR_HEADER_KEYS = ("profile_id", "profile_version", "simready_validate_version", "tier_versions")
# The distributions whose versions the library records.
TOOL_DISTRIBUTIONS = ("simready-manage", "simready-validate", "usd-core")
# The entry-point group every installed SimReady Foundation tier registers under.
TIER_ENTRY_POINT_GROUP = "simready.tier"
# The limits a namespace card keeps, as the acceptance criteria state them.
MAX_DISPLAY_NAME = 64
MAX_URL = 200


# ---------------------------------------------------------------------------
# One reader per source
# ---------------------------------------------------------------------------


def submission_lines(text: str) -> list[str]:
    """The URLs in a submission file: blank lines and ``#`` comments dropped, as ``pull`` reads it."""
    lines = (line.strip() for line in text.splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def read_submission_urls(path: Path) -> dict[str, dict]:
    """``{asset name: {source_url, repo_id, commit, owner}}`` from a submission file.

    ``parse_fixed_url`` is the parser ``simready-manage pull`` applies to the same
    lines. The owner is the Hugging Face namespace the dataset lives in. A file
    keeps every accepted version of an asset, oldest first: of an asset listed
    more than once this is the last line, its newest version.
    """
    from simready.manage.backends.hf_backend import parse_fixed_url

    urls: dict[str, dict] = {}
    for url in submission_lines(path.read_text(encoding="utf-8")):
        repo_id, commit, asset = parse_fixed_url(url)
        urls[asset] = {
            "source_url": url,
            "repo_id": repo_id,
            "commit": commit,
            "owner": repo_id.split("/", 1)[0],
        }
    return urls


def pull_packages(workspace: Path, submission_file: Path) -> int:
    """Fill a workspace with the packages a submission file lists; the number that did not arrive.

    ``WorkspaceManager.pull`` is what ``simready-manage pull --from-file <file>
    --workspace <workspace> --no-convert`` runs. For each URL it downloads the
    asset folder at the commit the URL pins, moves it to ``<workspace>/<asset>/``
    exactly as it was published, and adds a row for it to ``manifest.csv``. A
    URL that fails is logged and skipped. ``validate_fixed_url`` is the check
    ``pull`` makes of every line before it downloads anything. A workspace
    holds one folder per asset, so of an asset the file lists more than once
    only the last line is pulled.
    """
    from simready.manage import WorkspaceConfig, WorkspaceManager
    from simready.manage.backends.hf_backend import validate_fixed_url

    for url in submission_lines(submission_file.read_text(encoding="utf-8")):
        validate_fixed_url(url)
    workspace.mkdir(parents=True, exist_ok=True)
    urls = [url["source_url"] for url in read_submission_urls(submission_file).values()]
    if not urls:
        return 0
    root = str(workspace)
    manager = WorkspaceManager(WorkspaceConfig(root=root, content_root=root))
    # The library needs only the metadata of a package, not the full asset: its
    # definition, the sidecars under .metadata/, the root USD layer and the
    # thumbnail. pull has no smaller download, so the whole asset folder comes.
    pulled = asyncio.run(manager.pull(fixed_urls=urls, workspace_root=root, convert_to_wrapp=False))
    print(f"Pulled {len(pulled)} / {len(urls)} package(s) into {workspace}", flush=True)
    return len(urls) - len(pulled)


def list_dataset(path: Path, urls: dict[str, dict]) -> str:
    """The dataset a submission file lists, ``<namespace>/<dataset>``.

    Every URL of a file names the same one. A file without a URL is named
    after its dataset, ``submissions/<namespace>/<dataset>``.
    """
    datasets = sorted({url["repo_id"] for url in urls.values()})
    return datasets[0] if datasets else "/".join(path.parts[-2:])


def one_line(text) -> bool:
    """Whether a value is text without a line break or another control character."""
    return isinstance(text, str) and not any(unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in text)


def card_fault(card) -> str | None:
    """What keeps a namespace card from being used; None for a card that can be."""
    if not isinstance(card, dict):
        return "is not a JSON object"
    if ("display_name" in card) == ("alias_of" in card):
        return "needs a display_name or an alias_of, and not both"
    name = card.get("display_name", card.get("alias_of"))
    if not one_line(name) or not name or name != name.strip():
        return "has a name that is not one line of text"
    if "display_name" in card and len(name) > MAX_DISPLAY_NAME:
        return f"has a display_name of more than {MAX_DISPLAY_NAME} characters"
    url = card.get("url")
    if url is not None and not (
        one_line(url) and url.startswith("https://") and len(url) <= MAX_URL
        and not any(char.isspace() for char in url)
    ):
        return "has a url that is not an https address"
    return None


def read_namespace_cards(directory: Path | None) -> dict[str, dict]:
    """``{namespace: card}`` from the ``namespaces/`` folder beside ``submissions/``.

    A card is the file ``<namespace>.json`` there: a JSON object with a
    ``display_name`` and optionally a ``url``, or with ``alias_of`` naming the
    namespace this one is displayed as. A card that cannot be read, or that
    does not have that form, is left out with a warning, so its namespace is
    displayed as written. Keys other than these three are ignored, and so is
    every other file of the folder.
    """
    cards: dict[str, dict] = {}
    if directory is None or not directory.is_dir():
        return cards
    for path in sorted(directory.glob("*.json")):
        if "." in path.stem:
            continue  # <namespace>.<something>.json is another kind of file
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            log.warning("%s cannot be read (%s); %s is displayed as written", path, error, path.stem)
            continue
        fault = card_fault(card)
        if fault:
            log.warning("%s %s; %s is displayed as written", path, fault, path.stem)
            continue
        cards[path.stem] = {key: card[key] for key in ("display_name", "url", "alias_of") if key in card}
    return cards


def namespace_folders(submission_files: list[Path]) -> list[Path]:
    """The ``namespaces/`` folder beside the ``submissions/`` folder each file is in, each one once.

    A file that is not at ``submissions/<namespace>/<dataset>`` has none.
    """
    folders: list[Path] = []
    for path in submission_files:
        folder = path.parent.parent.parent / "namespaces"
        if path.parent.parent.name == "submissions" and folder not in folders:
            folders.append(folder)
    return folders


def read_namespace_logos(directory: Path | None) -> dict[str, Path]:
    """``{namespace: file}``: the logos in the ``namespaces/`` folder beside ``submissions/``.

    A logo is the file ``<namespace>.logo.png`` there, a PNG image. A file
    that is no PNG image, as the Git LFS pointer in a checkout made without
    git-lfs is, is left out with a warning, and its namespace is shown
    without a logo.
    """
    logos: dict[str, Path] = {}
    if directory is None or not directory.is_dir():
        return logos
    for path in sorted(directory.glob("*.logo.png")):
        namespace = path.name[: -len(".logo.png")]
        try:
            starts_as_png = path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        except OSError as error:
            log.warning("%s cannot be read (%s); %s is shown without a logo", path, error, namespace)
            continue
        if not starts_as_png:
            log.warning("%s is not a PNG image; %s is shown without a logo. A logo is kept in Git LFS: where the "
                        "checkout holds a pointer to it, fetch the image with git lfs pull", path, namespace)
            continue
        logos[namespace] = path
    return logos


def tree_fault(entries) -> str | None:
    """What keeps a category tree from being used; None for a tree that can be."""
    if not isinstance(entries, list):
        return "is not a JSON array"
    for entry in entries:
        if isinstance(entry, str):
            continue
        if not isinstance(entry, dict) or len(entry) != 1 or not one_line(next(iter(entry))):
            return "has an entry that is neither an asset nor a category"
        fault = tree_fault(next(iter(entry.values())))
        if fault:
            return fault if fault != "is not a JSON array" else "has a category that holds no array"
    return None


def read_category_trees(directory: Path | None) -> dict[str, list]:
    """``{namespace: tree}`` from the ``namespaces/`` folder beside ``submissions/``.

    A tree is the file ``<namespace>.categories.json`` there: a JSON array
    whose entries are assets, written ``<namespace>/<dataset>/<asset>``,
    categories, each an object with its name as the one key and an array of
    entries as the value, and ``"*"`` for every asset the tree does not name.
    A tree that cannot be read, or that does not have that form, is left out
    with a warning, so the assets of its namespace are arranged as without one.
    """
    trees: dict[str, list] = {}
    if directory is None or not directory.is_dir():
        return trees
    for path in sorted(directory.glob("*.categories.json")):
        namespace = path.name[: -len(".categories.json")]
        try:
            tree = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as error:
            log.warning("%s cannot be read (%s); the assets of %s are not arranged", path, error, namespace)
            continue
        fault = tree_fault(tree)
        if fault:
            log.warning("%s %s; the assets of %s are not arranged", path, fault, namespace)
            continue
        trees[namespace] = tree
    return trees


def read_sidecars(workspace: Path) -> dict[str, dict]:
    """``{asset name: VerifyResult as a dict}`` for every asset ``pull`` registered.

    ``WorkspaceManager.verify`` walks ``manifest.csv``, reads each package's
    ``.metadata/<asset>_validation.json`` and ``.metadata/<asset>_benchmark.json``,
    and returns the per-feature and per-test results. It runs no tool. It does
    write ``simready_review_report.html`` into the workspace, the same report
    ``simready-manage verify`` produces.
    """
    from simready.manage import WorkspaceConfig, WorkspaceManager

    root = str(workspace)
    manager = WorkspaceManager(WorkspaceConfig(root=root, content_root=root))
    return {result.asset_name: dataclasses.asdict(result) for result in manager.verify(root)}


def read_sidecar_header(asset_dir: Path, asset: str) -> dict:
    """Profile and tool versions from the validation sidecar.

    ``verify`` returns the feature results but not these, so they are read from
    the same file. The validator keys the record by the USD path it validated.
    """
    path = asset_dir / METADATA_DIR / f"{asset}_validation.json"
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    for entry in raw if isinstance(raw, list) else [raw]:
        records = [entry] if "features_summary" in entry else list(entry.values())
        for record in records:
            if isinstance(record, dict) and "features_summary" in record:
                return {key: record.get(key) for key in SIDECAR_HEADER_KEYS}
    return {}


def read_packaging(asset_dir: Path) -> dict:
    """Package id, license and format version from the package definition."""
    path = asset_dir / PACKAGING_FILE
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {key: data.get(key) for key in ("package_id", "license", "format_version")}


def find_root_usd(asset_dir: Path, asset: str) -> Path | None:
    """The package's root USD: the one named after the asset folder.

    The same convention ``simready-manage`` applies when it registers a pulled
    package. ``submit`` publishes the asset folder with its intermediate folder
    (``simready_usd/`` in SimReady Foundation content) below it, so the root USD
    is looked for at the top level of the package and then one folder down,
    skipping the ``.metadata`` and ``.thumbs`` folders. At either level a folder
    holding exactly one USD counts as well.
    """
    folders = [asset_dir] + sorted(
        path for path in asset_dir.iterdir() if path.is_dir() and not path.name.startswith(".")
    )
    for folder in folders:
        for suffix in USD_SUFFIXES:
            candidate = folder / f"{asset}{suffix}"
            if candidate.is_file():
                return candidate
    for folder in folders:
        candidates = [path for path in folder.iterdir() if path.is_file() and path.suffix in USD_SUFFIXES]
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            return None
    return None


def read_usd_metadata(root_usd: Path) -> dict:
    """``SimReady_Metadata`` from the root layer's ``customLayerData``.

    This is where SimReady Foundation places an asset's own description
    (category, type, mass, extents, license, physics variants), and the read
    ``simready-manage`` uses for its workspace cache. Only the root layer is
    opened; payloads stay closed.
    """
    from pxr import Sdf

    layer = Sdf.Layer.FindOrOpen(root_usd.as_posix())
    if layer is None:
        return {}
    return jsonable(layer.customLayerData.get("SimReady_Metadata", {}))


def find_thumbnail(root_usd: Path) -> Path | None:
    """The thumbnail SimReady Foundation places next to a root USD."""
    candidate = root_usd.parent / ".thumbs" / "256x256" / f"{root_usd.name}.png"
    return candidate if candidate.is_file() else None


def load_feature_names() -> dict[str, dict[str, dict]]:
    """``{feature id: {version: {display_name, runtime}}}`` from every installed tier.

    A tier registers itself under the ``simready.tier`` entry-point group and
    ships one JSON file per feature version in its ``features`` folder, and one
    per capability version in its ``capabilities`` folder where it has one. A
    file names its version in a ``version`` field or, without one, at the end
    of its id (``FET003_RigidBody.PhysX.0-4-0``), which is then the id a
    validation result lists the feature under. A package validated with older
    tools lists the feature under the id and version the file names in
    ``legacy_identity``, so the names are kept under those as well.
    """
    from importlib.metadata import entry_points

    names: dict[str, dict[str, dict]] = {}
    for entry_point in entry_points(group=TIER_ENTRY_POINT_GROUP):
        tier = entry_point.load()
        folders = (tier.features_path, getattr(tier, "capability_contracts_path", None))
        for path in sorted(path for folder in folders if folder for path in Path(folder).glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            if "id" not in data:
                continue
            version = data.get("version") or data["id"].rsplit(".", 1)[-1]
            name = {"display_name": data.get("display_name"), "runtime": data.get("runtime")}
            names.setdefault(data["id"], {})[version] = name
            older = data.get("legacy_identity") or {}
            if older.get("id"):
                names.setdefault(older["id"], {})[older.get("version") or version] = name
    return names


def tool_versions() -> dict[str, str]:
    """Versions of the tools whose output the library was built from."""
    from importlib.metadata import PackageNotFoundError, entry_points, version

    names = list(TOOL_DISTRIBUTIONS)
    names += [ep.dist.name for ep in entry_points(group=TIER_ENTRY_POINT_GROUP) if ep.dist]
    versions = {}
    for name in names:
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            pass
    return versions


# ---------------------------------------------------------------------------
# Shaping what was read
# ---------------------------------------------------------------------------


def jsonable(value):
    """USD values as plain JSON: vectors and arrays become lists, the rest text."""
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        return [jsonable(item) for item in value]
    except TypeError:
        return str(value)


def as_list(value) -> list[str]:
    """List-valued sidecar fields, which the validator writes as Python literals such as ``"['RV.001']"``."""
    if not value:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return [str(value)]
    return [str(item) for item in parsed] if isinstance(parsed, (list, tuple)) else [str(parsed)]


def _version_key(text: str) -> tuple:
    return tuple(int(part) if part.isdigit() else part for part in str(text).split("."))


def feature_view(feature_id: str, data: dict, names: dict) -> dict:
    """One feature's result with the tier's display name for it."""
    versions = names.get(feature_id, {})
    version = data.get("version")
    info = versions.get(version) or (versions[max(versions, key=_version_key)] if versions else {})
    return {
        "id": feature_id,
        "display_name": info.get("display_name") or feature_id,
        "runtime": info.get("runtime"),
        "version": version,
        "passed": data.get("passed"),
        "failing_requirements": as_list(data.get("failing requirements")),
        "optional_requirements": as_list(data.get("optional requirements")),
    }


def optional_only(f: dict) -> bool:
    """Whether a feature, as ``feature_view`` gives it, missed optional requirements only, which fails nothing.

    ``simready-validate`` records such a feature as not passed, with no failing
    requirement and with the optional ones it missed. One that did not pass
    and names neither kind counts as failed.
    """
    return f["passed"] is False and not f["failing_requirements"] and bool(f["optional_requirements"])


def benchmark_view(results: list) -> list[dict]:
    """The per-test benchmark results without their raw metrics."""
    keys = ("test_name", "engine", "engine_version", "status", "passed", "duration", "message")
    return [{key: result.get(key) for key in keys} for result in results]


def package_version(package_id: str | None, repo_id: str, asset: str, fallback: str | None) -> str | None:
    """The version in a package id, which is ``simready.hf.<namespace>.<dataset>.<asset>.<version>``."""
    prefix = f"simready.hf.{repo_id.replace('/', '.')}.{asset}."
    if package_id and package_id.startswith(prefix):
        return package_id[len(prefix):]
    return fallback


def displayed_namespaces(namespaces: set[str], cards: dict[str, dict]) -> dict[str, dict]:
    """``{namespace: {display_name, url, displayed_as}}``: what each namespace is shown as.

    A namespace without a card is displayed as written. One whose card has
    ``alias_of`` is displayed as the namespace it names, with that namespace's
    display name and URL; ``displayed_as`` is that namespace, and the
    namespace itself otherwise. An alias is followed one step: where the
    target's own card is an alias, the target is displayed as written.
    """
    shown: dict[str, dict] = {}
    for namespace in sorted(namespaces):
        target = cards.get(namespace, {}).get("alias_of") or namespace
        card = cards.get(target, {})
        if target != namespace and "alias_of" in card:
            log.warning("the card of %s names %s, whose own card is an alias; %s is displayed as %s",
                        namespace, target, namespace, target)
        shown[namespace] = {
            "display_name": card.get("display_name") or target,
            "url": card.get("url"),
            "displayed_as": target,
        }
    return shown


def displayed_tree(tree: list, assets: set[str]) -> list:
    """A category tree as it is displayed for a set of assets, in the order the OEM wrote it.

    The result has the tree's form without ``"*"``: that entry is replaced by
    the assets it stands for, those of ``assets`` the tree names nowhere,
    sorted by name. An entry that names no asset of ``assets`` is left out. An
    asset the tree leaves out, where it has no ``"*"``, is displayed directly
    under the namespace, after the tree's own entries, with a warning.
    """
    named: set[str] = set()

    def collect_named(entries: list) -> bool:
        """Whether the entries hold ``"*"``, noting every asset they name."""
        found = False
        for entry in entries:
            if isinstance(entry, dict):
                found = collect_named(next(iter(entry.values()))) or found
            elif entry == "*":
                found = True
            else:
                named.add(entry)
        return found

    takes_the_rest = collect_named(tree)
    rest = sorted(assets - named, key=lambda asset: (asset.rsplit("/", 1)[-1], asset))
    placed = False  # "*" counts where it is written first

    def displayed(entries: list) -> list:
        nonlocal placed
        shown: list = []
        for entry in entries:
            if isinstance(entry, dict):
                (name, inside), = entry.items()
                shown.append({name: displayed(inside)})
            elif entry == "*":
                shown += [] if placed else rest
                placed = True
            elif entry in assets:
                shown += [entry] if entry not in shown else []
            else:
                log.info("a category tree names %s, which is not among the assets read; left out", entry)
        return shown

    shown = displayed(tree)
    if rest and not takes_the_rest:
        log.warning("a category tree has no \"*\" and does not name %s; displayed directly under the namespace",
                    ", ".join(rest))
        shown += rest
    return shown


def asset_places(tree: list | None, display_name: str, assets: set[str]) -> dict[str, list[list[str]]]:
    """``{asset: [place, ...]}``: where each asset is displayed, most often in one place.

    A place is a path: the display name of the namespace, then the names of
    the categories down to the one that holds the asset. ``tree`` is the
    category tree that applies to the assets, the one of the namespace they
    are displayed as, or None where it has none: every asset is then directly
    under the display name. ``assets`` are written as a tree names them,
    ``<namespace>/<dataset>/<asset>``. This and ``displayed_tree`` need
    nothing else of this file.
    """
    return places_in(displayed_tree(tree, assets) if tree is not None else sorted(assets), display_name)


def places_in(displayed: list, display_name: str) -> dict[str, list[list[str]]]:
    """The places of every asset in a tree as ``displayed_tree`` gives it."""
    places: dict[str, list[list[str]]] = {}

    def walk(entries: list, path: list[str]) -> None:
        for entry in entries:
            if isinstance(entry, dict):
                (name, inside), = entry.items()
                walk(inside, [*path, name])
            else:
                places.setdefault(entry, []).append(path)

    walk(displayed, [display_name])
    return places


def physics_variants(usd_metadata: dict) -> list[str]:
    variants = usd_metadata.get("Variants", {})
    physics = variants.get("Physics", {}) if isinstance(variants, dict) else {}
    return sorted(physics) if isinstance(physics, dict) else []


def build_record(
    asset: str,
    *,
    url: dict,
    verify: dict,
    header: dict,
    packaging: dict,
    usd_metadata: dict,
    names: dict,
    asset_dir_rel: str | None,
    root_usd_rel: str | None,
    thumbnail_rel: str | None,
) -> dict:
    """One library record. What a package does not carry is named under ``missing``, never raised."""
    repo_id, commit = url["repo_id"], url["commit"]
    features = [
        feature_view(feature_id, data, names)
        for feature_id, data in sorted(verify.get("validation_summary", {}).items())
    ]
    present = {
        "packaging": bool(packaging),
        "validation_sidecar": verify.get("validation_ok") is not None,
        "benchmark_sidecar": verify.get("benchmark_ok") is not None,
        "root_usd": root_usd_rel is not None,
        "usd_metadata": bool(usd_metadata),
        "thumbnail": thumbnail_rel is not None,
    }
    return {
        "asset_name": asset,
        # What tells this asset from one of the same name in another dataset.
        "key": f"{repo_id}/{asset}",
        # The fields a consumer library must retain.
        "source_url": url["source_url"],
        "owner": url["owner"],
        "version": package_version(packaging.get("package_id"), repo_id, asset, f"{repo_id}@{commit[:8]}"),
        "license": packaging.get("license"),
        "validation": {
            "profile": header.get("profile_id"),
            "profile_version": header.get("profile_version"),
            "simready_validate_version": header.get("simready_validate_version"),
            "tier_versions": header.get("tier_versions"),
            "passed": verify.get("validation_ok"),
            "features": features,
            "failed_features": [f["id"] for f in features if f["passed"] is False and not optional_only(f)],
            "optional_features_not_met": [f["id"] for f in features if optional_only(f)],
        },
        # The rest of what the package carries.
        "usd_author": usd_metadata.get("author"),
        "usd_license": usd_metadata.get("asset_license"),
        "category": usd_metadata.get("category"),
        "asset_type": usd_metadata.get("asset_type"),
        "physics_variants": physics_variants(usd_metadata),
        "benchmark": {
            "passed": verify.get("benchmark_ok"),
            "results": benchmark_view(verify.get("benchmark_summary", [])),
        },
        "package": {
            "package_id": packaging.get("package_id"),
            "format_version": packaging.get("format_version"),
            "repo_id": repo_id,
            "commit": commit,
        },
        "usd_metadata": usd_metadata,
        "thumbnail": thumbnail_rel,
        "files": {
            "directory": asset_dir_rel,
            "root_usd": root_usd_rel,
            "packaging": f"{asset_dir_rel}/{PACKAGING_FILE}" if asset_dir_rel else None,
            "validation_sidecar": (
                f"{asset_dir_rel}/{METADATA_DIR}/{asset}_validation.json" if present["validation_sidecar"] else None
            ),
            "benchmark_sidecar": (
                f"{asset_dir_rel}/{METADATA_DIR}/{asset}_benchmark.json" if present["benchmark_sidecar"] else None
            ),
        },
        # Where the asset is displayed; collect fills it in, since a place takes
        # the namespace's card and category tree and every asset beside this one.
        "places": [],
        "missing": [name for name, found in present.items() if not found],
    }


# ---------------------------------------------------------------------------
# Putting the library together
# ---------------------------------------------------------------------------


def collect_list(workspace: Path, submission_file: Path, base: Path, names: dict) -> tuple[dict, list[dict]]:
    """One submission file and its workspace: what was read of them, and a record for every asset.

    Paths in the records are relative to ``base``, the folder the library is
    written to, so a page beside the library finds the files of every workspace.
    """
    urls = read_submission_urls(submission_file)
    newest = {url["source_url"] for url in urls.values()}
    sidecars = read_sidecars(workspace)
    dataset = list_dataset(submission_file, urls)

    def relative(path: Path | None) -> str | None:
        return Path(os.path.relpath(path, base)).as_posix() if path else None

    records = []
    for asset, verify in sorted(sidecars.items()):
        asset_dir = Path(verify["asset_path"])
        root_usd = find_root_usd(asset_dir, asset)
        records.append(
            build_record(
                asset,
                url=urls[asset],
                verify=verify,
                header=read_sidecar_header(asset_dir, asset),
                packaging=read_packaging(asset_dir),
                usd_metadata=read_usd_metadata(root_usd) if root_usd else {},
                names=names,
                asset_dir_rel=relative(asset_dir),
                root_usd_rel=relative(root_usd),
                thumbnail_rel=relative(find_thumbnail(root_usd)) if root_usd else None,
            )
        )
    # verify() wrote the workspace-wide review report while reading the sidecars.
    review_report = workspace / "simready_review_report.html"

    listed = {
        "dataset": dataset,
        "submission_file": str(submission_file),
        "workspace": str(workspace),
        "review_report": relative(review_report) if review_report.is_file() else None,
        # Listed but not in the workspace: pull reports a failed URL only in its
        # log, so the library says which ones it is missing.
        "not_pulled": sorted(set(urls) - set(sidecars)),
        # Listed and left out of the pull: the lines of an asset before its last one.
        "older_versions": [
            line for line in submission_lines(submission_file.read_text(encoding="utf-8")) if line not in newest
        ],
    }
    return listed, records


def collect(pairs: list[tuple[Path, Path]], base: Path, namespaces: list[Path] | None = None) -> dict:
    """The library: every record of every (workspace, submission file) pair, plus what was read to build them.

    Each submission file has a workspace of its own, since ``pull`` places a
    package at ``<workspace>/<asset>`` and two datasets may each hold an asset
    of one name. A record's ``key`` tells such assets apart. ``namespaces`` are
    the folders the namespace cards are read from; of two cards for one
    namespace the first folder's is taken.
    """
    names = load_feature_names()
    cards: dict[str, dict] = {}
    trees: dict[str, list] = {}
    logos: dict[str, Path] = {}
    for folder in namespaces or []:
        for namespace, card in read_namespace_cards(folder).items():
            cards.setdefault(namespace, card)
        for namespace, logo in read_namespace_logos(folder).items():
            logos.setdefault(namespace, logo)
        for namespace, tree in read_category_trees(folder).items():
            trees.setdefault(namespace, tree)
    lists, records = [], []
    for workspace, submission_file in pairs:
        listed, found = collect_list(workspace, submission_file, base, names)
        lists.append(listed)
        records += found
    keys = [record["key"] for record in records]
    twice = sorted({key for key in keys if keys.count(key) > 1})
    if twice:
        raise ValueError(f"{', '.join(twice)}: listed by more than one submission file; give each file once")

    # The tree of the namespace an owner is displayed as arranges its assets,
    # together with those of every other namespace displayed as that one.
    shown = displayed_namespaces({record["owner"] for record in records if record["owner"]}, cards)
    for target in sorted({entry["displayed_as"] for entry in shown.values()}):
        group = [record for record in records if shown[record["owner"]]["displayed_as"] == target]
        assets = {record["key"] for record in group}
        view = displayed_tree(trees[target], assets) if target in trees else None
        places = places_in(view if view is not None else sorted(assets), shown[group[0]["owner"]]["display_name"])
        for record in group:
            record["places"] = places[record["key"]]
            shown[record["owner"]]["categories"] = view
    # The logo of the namespace an owner is displayed as, copied beside the library
    # so that the page finds it. A namespace holds no dot, so the name is free.
    for entry in shown.values():
        logo = logos.get(entry["displayed_as"])
        entry["logo"] = f"{entry['displayed_as']}.logo.png" if logo else None
        if logo and not (base / entry["logo"]).exists():
            shutil.copyfile(logo, base / entry["logo"])
    for namespace in sorted(set(shown) & set(trees)):
        if shown[namespace]["displayed_as"] != namespace:
            log.warning("%s is displayed as %s, whose category tree applies; its own is not used",
                        namespace, shown[namespace]["displayed_as"])

    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "lists": lists,
        "datasets": sorted({listed["dataset"] for listed in lists}),
        "namespaces": shown,
        "tool_versions": tool_versions(),
        "assets": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "submission_file", type=Path, nargs="+", metavar="<submission file>",
        help="a submissions/<namespace>/<dataset> file; the cards in the namespaces/ folder beside submissions/ "
        "are read with it",
    )
    parser.add_argument(
        "--output-dir", required=True, type=Path, metavar="<dir>",
        help="an empty folder, or one to create: the packages of each file are pulled into "
        "<dir>/<namespace>/<dataset>, and the library is written to <dir>/library.json",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show what simready-manage logs while it works")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")

    output = args.output_dir.resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error(f"{output} is not an empty folder")
    files = [path.resolve() for path in args.submission_file]
    # One workspace per file, named like the file: <output>/<namespace>/<dataset>.
    pairs = [(output / path.parent.name / path.name, path) for path in files]

    try:
        failed = sum(pull_packages(workspace, path) for workspace, path in pairs)
        library = collect(pairs, output, namespace_folders(files))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    if not library["assets"]:
        print("No package was pulled, so there is no library to write.", file=sys.stderr)
        return 1

    (output / "library.json").write_text(json.dumps(library, indent=2) + "\n", encoding="utf-8")
    print(f"{len(library['assets'])} asset(s) written to {output / 'library.json'}")
    for record in library["assets"]:
        if record["missing"]:
            print(f"  {record['key']}: missing {', '.join(record['missing'])}")
    for listed in library["lists"]:
        if listed["older_versions"]:
            print(f"  {listed['dataset']}: {len(listed['older_versions'])} older version(s) listed, not pulled")
    for listed in library["lists"]:
        for asset in listed["not_pulled"]:
            print(f"  {listed['dataset']}/{asset}: listed in the submission file but not pulled", file=sys.stderr)
    if failed:
        print(f"{failed} package(s) could not be pulled; the reason for each is logged above.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
