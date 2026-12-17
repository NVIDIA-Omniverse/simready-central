<!--
SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# From a submission index to a local asset library

Each file under `submissions/` is an index: one line per package, pinned to the
Hugging Face commit it was reviewed at. This guide turns one such file, or
several, into a library you can browse on your own machine, in two steps:

1. Build the library: pull the packages and write `library.json`, one record
   per asset, holding what the package says about itself.
2. Render `library.html`: a page that filters and groups the records by license,
   category, validation result and benchmark result.

The point is to show where the data comes from. Every field in the library is
traced to a file in the package and to the tool or API that reads it, so you can
take the same reads into your own pipeline. It is an example over a handful of
assets, not a catalog service; see [Going further](#going-further) for that.

A [skill](../.agents/skills/index-to-library/SKILL.md) is also available to run
the steps with agent support.

## Preconditions

- **Python 3.12** on your command-line path, on Windows 10 or 11, or Linux, on
  a 64-bit x86 machine.
- A checkout of this repository, for the submission file, the namespace cards
  in `namespaces/`, the pinned package list `requirements-oem-submit.txt` and
  the two example scripts in `docs/examples/`.
- The tools, installed once from that list into an environment of their own,
  as [Setup](#setup) below shows. If you have the `.venv-submit` environment
  of the OEM asset submission guide already, it is the same one: skip the
  setup.
- Read access to the Hugging Face datasets the packages are stored in, which
  the list's URLs name. A public one needs no account. For a private one, run
  `hf auth login` with an account that can read it.
- A web browser.

The commands below use bash syntax; on Windows, run them from Git Bash.
Replace `<SimreadyDir>` and `<LibraryDir>` with absolute paths to directories
of your choosing and `<checkout>` with the path of this repository.
`<LibraryDir>` is a folder that is empty or does not exist yet.

## Setup

Once per machine. The environment provides `simready-manage`, the validator
with its USD runtime, the SimReady Foundation tier package and the Hugging
Face tools, at the versions the package list pins. The benchmark environment
and Isaac Sim are not needed here.

```bash
python3.12 -m venv <SimreadyDir>/.venv-submit      # Windows: py -3.12 -m venv <SimreadyDir>/.venv-submit
source <SimreadyDir>/.venv-submit/bin/activate     # Windows: source <SimreadyDir>/.venv-submit/Scripts/activate
python -V                                          # confirm 3.12 before installing
pip install -r <checkout>/requirements-oem-submit.txt
```

Then, in every new shell:

```bash
source <SimreadyDir>/.venv-submit/bin/activate     # Windows: source <SimreadyDir>/.venv-submit/Scripts/activate
simready-manage -V
```

## Step 1: Build the library

```bash
python <checkout>/docs/examples/index_to_library.py \
  <checkout>/submissions/<namespace>/<dataset> \
  --output-dir <LibraryDir>
```

```text
Pulled <N> / <N> package(s) into <LibraryDir>/<namespace>/<dataset>
<N> asset(s) written to <LibraryDir>/library.json
```

The script first pulls the packages the file lists into
`<LibraryDir>/<namespace>/<dataset>`, the workspace of that file. It calls what
this command runs, handing it only the last line of each asset:

```bash
simready-manage --root <workspace> --content-root <workspace> \
  pull --from-file <checkout>/submissions/<namespace>/<dataset> \
  --workspace <workspace> --no-convert
```

For each URL, `pull` downloads the asset folder at the commit pinned
in the URL, moves it to `<workspace>/<asset>/` exactly as it was published, and
adds a line for it to `<workspace>/manifest.csv`. `--no-convert` keeps each
package as the submitter published it. Without it, `pull` repackages the
download, and the repackaged copy carries a different package id and license
than the one listed in the index.

A submission file keeps every accepted version of an asset, oldest first, and a
workspace has one folder per asset. Of an asset listed more than once the
script pulls the last line, its newest version, and the library names the
lines before it under `older_versions`.

A URL that failed is reported in the log and skipped. The script then names it
at its end and exits with a failure, and the library lists it under
`not_pulled`. A `401` on download means the dataset is private and you are not
logged in.

What `<LibraryDir>` holds afterwards:

```text
<LibraryDir>/
├── library.json                                # the library, written by the script
└── <namespace>/<dataset>/                      # the workspace of one submission file
    ├── manifest.csv                            # one row per asset, written by pull
    └── <asset>/
        ├── com.nvidia.simready.packaging.json  # package id and license
        ├── .metadata/
        │   ├── com.nvidia.simready.packaging.bom.json                 # bill of materials: every file with its hash
        │   ├── com.nvidia.simready.conformance.Package@<version>.json # the packaging profile's result
        │   ├── <asset>_validation.json         # per-feature validation results
        │   └── <asset>_benchmark.json          # per-test benchmark results
        └── simready_usd/                       # the asset's own folder, as submitted
            ├── <asset>.usd                     # root USD; SimReady_Metadata lives here
            ├── payloads/                       # the layers the root USD references
            ├── Textures/
            └── .thumbs/256x256/<asset>.usd.png # thumbnail
```

The folder under `<asset>/` is whatever the submitter's asset folder held; the
name `simready_usd/` is SimReady Foundation's convention. Packages published
before `submit` kept that folder have the root USD, `payloads/` and `.thumbs/`
directly under `<asset>/`; the example script reads both layouts.

A library is not updated in place: to build it again, name another folder that
is empty or new.

Then the script reads each package with the tools' own readers (see
[Where each field comes from](#where-each-field-comes-from)) and writes one
record per asset. The first five fields are the ones a consumer library has to
retain: where the package came from, who owns it, its version, its license, and
what it was validated as. The rest is everything else the package carries. A
trimmed record:

```json
{
  "asset_name": "box_cardboard_a01",
  "key": "nvidia/simready-assets/box_cardboard_a01",
  "source_url": "https://huggingface.co/datasets/nvidia/simready-assets/resolve/2464ca.../box_cardboard_a01/com.nvidia.simready.packaging.json",
  "owner": "nvidia",
  "version": "2026.09.18_083633927809",
  "license": "CC-BY-4.0",
  "validation": {
    "profile": "Robotics-Prop",
    "profile_version": "<version>",
    "passed": false,
    "features": [
      {"id": "FET_004_PHYSX", "display_name": "Simulate Multi-Body Physics (PhysX)",
       "runtime": "PhysX", "version": "0.4.0", "passed": false,
       "failing_requirements": [], "optional_requirements": ["com.nvidia.simready.RB.MB.001"]},
      "..."
    ],
    "failed_features": ["FET_000_MUJOCO", "FET_000_NEWTON", "FET_000_PHYSX", "..."],
    "optional_features_not_met": ["FET_004_PHYSX", "..."]
  },
  "usd_author": "NVIDIA",
  "usd_license": "CC-BY 4.0",
  "category": "prop",
  "asset_type": "prop",
  "physics_variants": ["MuJoCo", "Newton", "PhysX"],
  "benchmark": {
    "passed": false,
    "results": [
      {"test_name": "grasp_and_lift", "engine": "isaac_sim", "engine_version": "6.1.0.0",
       "status": "fail", "passed": false, "duration": 41.2,
       "message": "All 1 grasp identifier(s) failed. ..."},
      {"test_name": "ground_drop", "engine": "isaac_sim_newton", "engine_version": "6.1.0.0",
       "status": "skipped", "passed": false, "duration": 0.0,
       "message": "Newton could not initialize this asset's physics scene ..."},
      "..."
    ]
  },
  "package": {"package_id": "simready.hf.nvidia.simready-assets.box_cardboard_a01.2026.09.18_083633927809", "..."},
  "usd_metadata": {"mass": 0.238, "qcode": "Q1395006", "rigid_body_count": 1, "..."},
  "thumbnail": "nvidia/simready-assets/box_cardboard_a01/.thumbs/256x256/box_cardboard_a01.usd.png",
  "files": {"root_usd": "nvidia/simready-assets/box_cardboard_a01/box_cardboard_a01.usd", "..."},
  "missing": []
}
```

`missing` names the sources the package did not carry: `packaging`,
`validation_sidecar`, `benchmark_sidecar`, `root_usd`, `usd_metadata` or
`thumbnail`. The record is written regardless, with `null` where the
data would be. An asset that lacks one of these is a finding about the asset,
and the page shows it as one; the script does not repair or invent anything.

Beside the records the library holds, under `lists`, one entry per submission
file: its dataset, its workspace, the assets that are in the file but not
in the workspace (a URL that `pull` could not fetch), and under
`older_versions` the lines of older versions, which are not pulled.

Under `namespaces` it says for every owner what it is displayed as:

```json
"namespaces": {
  "nvidia": {"display_name": "NVIDIA", "url": "https://www.nvidia.com/", "displayed_as": "nvidia"}
}
```

This comes from the namespace cards, `namespaces/<namespace>.json` beside
`submissions/`, in which an OEM says under which name its namespace is shown.
The script reads them from the checkout the submission file is in:

- A card with a `display_name`, and optionally a `url`, gives the namespace
  that name and link.
- A card with `alias_of` displays the namespace as the one it names:
  `display_name` and `url` are that namespace's, and `displayed_as` names it.
  An alias is followed one step.
- A namespace without a card is displayed as written. So is one whose card
  cannot be read or does not have one of these two forms; the script says so
  in a warning and goes on.
- Keys of a card other than these three are ignored, and so are the other
  files of the folder.

A card changes what is displayed and nothing else: `owner`, the package id and
every path keep the namespace as written. Where the checkout has no such
folder, every owner is displayed as written.

A namespace may have a logo beside its card,
`namespaces/<namespace>.logo.png`. The script copies the logo of the
namespace an owner is displayed as into `<LibraryDir>` and names the copy
under `logo` in the owner's entry, `null` where there is none; the page shows
it before the display name. A logo is kept in Git LFS; a file that is no PNG
image is left out with a warning.

Beside the cards the folder holds the category trees,
`namespaces/<namespace>.categories.json`, in which an OEM arranges its assets
in categories. A tree is a JSON array: an entry is an asset, written
`<namespace>/<dataset>/<asset>` like a record's `key`, a category, written as
an object with its name as the one key and an array of entries as the value,
or `"*"` for every asset the tree does not name. From a tree the library
carries two things:

```json
"namespaces": {
  "agibot-assets": {"display_name": "AgiBot", "displayed_as": "agibot-assets", "...": "...",
                    "categories": [{"Humanoids": [{"X2": ["AGIBOT-X/simready-assets/x2_ultra"]}]},
                                   {"Other robots": ["agibot-assets/simready-assets/g2_omnipicker",
                                                     "agibot-assets/simready-assets/g2_swiftpicker"]}]}
}
```

```json
"places": [["AgiBot", "Humanoids", "X2"]]
```

- `categories`, for a namespace, is the tree as it is displayed, in the order
  the OEM wrote it: `"*"` is replaced by the assets it stands for, sorted by
  name, and an entry for an asset the library does not hold is left out. It
  is `null` for a namespace without a tree.
- `places`, in a record, are the places the asset is displayed at. A place is
  a path: the display name, then the names of the categories down to the one
  that holds the asset. An asset in several categories has several places;
  without a tree it has one, the display name alone.
- The tree that applies is the one of the namespace an owner is displayed as.
  It arranges the assets of every namespace displayed as that one, and a tree
  of such a namespace is not used.
- A tree that cannot be read or does not have this form is left out with a
  warning, and so the assets are arranged as without one. An asset that a tree
  without `"*"` does not name is displayed directly under the display name,
  with a warning.

`asset_places` and `displayed_tree` in `index_to_library.py` compute both
from a tree, a display name and the assets' keys, and use nothing else of the
script: take them as they are to place assets in a hierarchy of your own.

## Step 2: Render the page

```bash
python <checkout>/docs/examples/library_page.py --library <LibraryDir>/library.json
```

This writes `library.html` next to the library. Open it directly in your
browser, or serve the folder so the browser can load the thumbnails over
HTTP:

```bash
python -m http.server --bind 127.0.0.1 --directory <LibraryDir> 8000
# then open http://localhost:8000/library.html
```

Press Ctrl+C when you finish browsing.

The page has the library embedded in it and needs nothing else, but the
thumbnail paths in it are relative to the library's folder. Keep it there, or
the tiles lose their pictures.

## Finding assets

The sidebar lists one collapsed group per facet; open one to see its values with
the number of assets behind each. *Owner* lists the names the namespaces are
displayed under, so the assets of a namespace that is displayed as another
are found under that one's name. *Owner's categories* lists the categories of
the owners' trees in the order written, a category inside another indented
below it; a category shows its own assets and those of the categories inside
it, and an asset in several categories shows under each. **Sort as the owner
arranged** puts the assets in the order of the trees. Ticking values within a group widens the
selection; groups combine by narrowing it. The **Group by** selector splits the grid into one
section per value of a facet, so an asset failing three features appears under
each of the three. Clicking a tile opens the asset's record. It starts with a summary in plain
words (which features failed, which tests did not pass on which engine, what the
package lacks) and a link to the review report `verify()` wrote for the whole
workspace, which carries the link from each failing feature to its
specification, so the page does not repeat it. Below come the retained fields, every validation
feature with its result and the requirements it names, every benchmark test per
engine with its message, the USD metadata, and the paths of the files each part
was read from. The address bar carries the current
view, so a filtered, grouped page can be bookmarked or sent to someone who has
the same workspace.

Three searches worth trying, first on the page and then on the JSON, since a
consumer of the library does not need the page:

**Which assets may go into an index that admits CC-BY-4.0 only?** Tick the
license under *License (package definition)*, spelled as the packages declare
it; the sample assets say `CC-BY-4.0`. The license is the one the package
definition declares, which is what the submission checks compare against the
dataset card, ignoring case. The detail drawer shows the USD's own
`asset_license` beside it, because the two are written by different tools and
spelled differently.

**Which assets fail which validation feature?** Set *Group by* to
*Validation feature not met*. It lists every feature that did not pass; one
marked `(optional)` misses optional requirements only and fails nothing.
Feature ids such as `FET_004_PHYSX` are shown with the display name the
installed tier gives them.

**Where does the benchmark disagree between engines?** Under *Benchmark test
result*, tick `ground_drop [isaac_sim]: fail` and `ground_drop [isaac_sim_newton]: skipped`.

The same three, over the library file:

```bash
python - <<'EOF'
import json, collections
library = json.load(open("<LibraryDir>/library.json"))
assets = library["assets"]

print("CC-BY-4.0:", [a["asset_name"] for a in assets if (a["license"] or "").lower() == "cc-by-4.0"])

failed = collections.Counter(f for a in assets for f in a["validation"]["failed_features"])
for feature, count in sorted(failed.items()):
    print(f"{feature}: {count} asset(s)")

for a in assets:
    for t in a["benchmark"]["results"]:
        if t["test_name"] == "ground_drop" and t["status"] != "pass":
            print(a["asset_name"], t["engine"], t["status"])
EOF
```

## Where each field comes from

Every reader is one function in `index_to_library.py`, named in the last column.

| Field(s) | Source | Read with | Function |
|---|---|---|---|
| the packages under `<LibraryDir>/<namespace>/<dataset>/` | the Hugging Face datasets the submission file's URLs name | `simready.manage.WorkspaceManager.pull()`, which `simready-manage pull` runs | `pull_packages` |
| `source_url`, `owner`, `package.repo_id`, `package.commit`, `key` | the submission file | `simready.manage.backends.hf_backend.parse_fixed_url`, the parser `pull` applies to the same lines; `key` is `<namespace>/<dataset>/<asset>` | `read_submission_urls` |
| `namespaces` (library level) | `namespaces/<namespace>.json` beside `submissions/` | `json.load`; an alias is resolved to the namespace it names | `read_namespace_cards`, `displayed_namespaces` |
| `namespaces.<namespace>.logo` | `namespaces/<namespace>.logo.png` beside `submissions/` | the file's first bytes say whether it is a PNG image; it is copied beside the library | `read_namespace_logos` |
| `places`, `namespaces.<namespace>.categories` | `namespaces/<namespace>.categories.json` beside `submissions/` | `json.load`; `"*"` is replaced by the assets it stands for, and the tree of the namespace an owner is displayed as applies | `read_category_trees`, `displayed_tree`, `asset_places` |
| `validation.passed`, `validation.features`, `benchmark.passed`, `benchmark.results` | `manifest.csv`, then `.metadata/<asset>_validation.json` and `.metadata/<asset>_benchmark.json` in each package | `simready.manage.WorkspaceManager.verify()`, which returns one `VerifyResult` per manifest row and runs no tool | `read_sidecars` |
| `validation.profile`, `validation.profile_version`, `validation.simready_validate_version`, `validation.tier_versions` | the top level of `.metadata/<asset>_validation.json` | `json.load`; `verify()` does not return these | `read_sidecar_header` |
| `license`, `version`, `package.package_id` | `com.nvidia.simready.packaging.json` | `json.load`; the version is what follows `simready.hf.<namespace>.<dataset>.<asset>.` in the id | `read_packaging`, `package_version` |
| `usd_author`, `usd_license`, `category`, `asset_type`, `physics_variants`, `usd_metadata` | `SimReady_Metadata` in the root USD's `customLayerData` | `pxr.Sdf.Layer.FindOrOpen`; the same read `simready-manage` uses for its workspace cache. Only the root layer is opened | `find_root_usd`, `read_usd_metadata` |
| `thumbnail` | `.thumbs/256x256/<root usd>.png` | path check | `find_thumbnail` |
| `lists[].review_report` (library level) | `simready_review_report.html`, written into the workspace by `verify()` | path check | `collect_list` |
| `validation.features[].display_name`, `runtime` | the `features/` and `capabilities/` folders of every installed tier | the `simready.tier` entry-point group, which each tier registers under | `load_feature_names` |
| `validation.failed_features`, `validation.optional_features_not_met` | `validation.features` | the ids of the features that did not pass: one that names optional requirements and no failing one fails nothing and is listed under the second, every other under the first | `optional_only` |
| `tool_versions` | the environment | `importlib.metadata` | `tool_versions` |

Three things to know when reading the records:

- **Two licenses.** `license` is the package definition's, written by
  `simready-package` from the `--license` given at submission. `usd_license` is
  the asset's own `asset_license`, written when the asset was authored. The first
  is what the catalog checks; the second is shown so a mismatch is visible.
- **Two validation results.** `validation` is the submitted run, from the sidecar.
  The USD's `SimReady_Metadata` also carries a `validation` block, which the
  detail drawer shows under *stamped in the USD by the producer*: it is whatever
  was recorded when the asset was made, possibly against older feature ids, and
  it is not what the submission was checked with.
- **List fields are text in the sidecar.** The validator writes
  `failing requirements` and `optional requirements` as Python literals
  (`"['RB.MB.001']"`); `as_list` turns them into lists.

`verify()` also writes `simready_review_report.html` into the workspace, the same
per-asset report `simready-manage verify` produces, and the page links to it
from every asset. You can run that command yourself for the tabular view; the
library is built from the same readers.

## Several submission files

One library can hold the assets of several submission files, of one namespace
or of several. Name them all:

```bash
python <checkout>/docs/examples/index_to_library.py \
  <checkout>/submissions/<namespace>/<dataset> \
  <checkout>/submissions/<other-namespace>/<other-dataset> \
  --output-dir <LibraryDir>
python <checkout>/docs/examples/library_page.py --library <LibraryDir>/library.json
```

Each file is pulled into a workspace of its own,
`<LibraryDir>/<namespace>/<dataset>`: `pull` places a package at
`<workspace>/<asset>`, and two datasets may each hold an asset of one name. A
record's `key`, `<namespace>/<dataset>/<asset>`, tells two assets of one name
apart; on the page the *Dataset* facet does.

## Going further

- **Another facet.** A facet is one entry in the `FACETS` list at the top of
  `library_page.py`: a label and a small JavaScript expression over a record. To
  filter on a field the record does not carry yet, add it in `build_record` in
  `index_to_library.py` first.
- **More than a handful of assets.** The library is plain JSON, so the records
  can be loaded into whatever index you already run. NVIDIA's `simready.search`
  library filters the same feature and profile data at scale.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `401` while pulling | the dataset is private | `hf auth login` with an account that can read it, then build into an empty folder again |
| `is not an empty folder` | `<LibraryDir>` holds an earlier run or other files | name a folder that is empty or does not exist yet |
| `<N> package(s) could not be pulled` | a URL of the submission file could not be fetched; the log line above it says why | a finding about the package or your access; the library lists it under `not_pulled` |
| `No package was pulled, so there is no library to write.` | every URL failed, or the files list none | see the log lines above it |
| `ModuleNotFoundError: No module named 'simready'` or `'pxr'` | the wrong Python | activate `.venv-submit` before running the scripts |
| tiles show *no thumbnail* although the packages have one | `library.html` was moved away from the library | keep it next to `library.json`, or serve that folder over HTTP |
| `WARNING ... is displayed as written` | a namespace card cannot be read or does not have the form of one | a finding about the card; the namespace is shown under its own name |
| `WARNING ... is shown without a logo` | the logo is not a PNG image; in a checkout made without git-lfs it is a pointer to one | install git-lfs and run `git lfs pull` in the checkout |
| `WARNING ... are not arranged` | a category tree cannot be read or does not have the form of one | a finding about the tree; the assets are shown as without one |
| `WARNING a category tree has no "*" and does not name ...` | the tree leaves an asset of the namespace out | a finding about the tree; the asset is shown directly under the display name |
| an asset lists items under *Missing data* | the package does not carry that file or field | a finding about the asset; the submitter regenerates the package |

## References

- [OEM asset submission guide](https://huggingface.co/datasets/nvidia/simready-central-library/blob/main/docs/oem-asset-submission-guide.md): the environment
  and how the packages, sidecars and thumbnails are produced. On the SimReady
  Central dataset, which is open to its contributors.
- [Acceptance criteria](https://huggingface.co/datasets/nvidia/simready-central-library/blob/main/docs/acceptance-criteria.md): the checks a submission passes
  before its URLs enter a submission file. On the same dataset.
- [SimReady Foundation](https://github.com/NVIDIA/simready-foundation): the
  profiles, features and metadata the records refer to.
- `simready-manage pull --help` and `simready-manage verify --help`.
