#!/usr/bin/env python3
"""build.py: assemble the plugin users install, as the release workflow publishes it.

  build.py --release-tag X.Y.Z [--plugin-version V] --out DIR
      Downloads the release's difyctl checksums and this computer's difyctl, checks it,
      takes the difyctl skill from `difyctl install skills`, and writes the plugin to
      DIR/connectors/agent-plugin. --plugin-version defaults to the release tag.
  build.py --rollback-tree DIR --plugin-version V --out DIR
      Republishes an earlier built plugin unchanged, under a new version.

Standard library only, the same in CI and on a developer's computer.
"""

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import difyctl_setup  # noqa: E402

PLUGIN_PATH = pathlib.PurePosixPath("connectors/agent-plugin")
LEFT_OUT = ("tests", "release", "__pycache__", ".DS_Store")
MANIFESTS = (".claude-plugin/plugin.json", ".codex-plugin/plugin.json")
PLUGIN_VERSION = re.compile(r"\d+\.\d+\.\d+(\+\d+)?")


def parse_checksums(text, version):
    """Release from a difyctl checksums file, or raise ValueError."""
    by_name = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        name, digest = parts[1].lstrip("*"), parts[0].lower()
        if by_name.get(name, digest) != digest:
            raise ValueError(f"the checksums file lists {name} twice with different checksums")
        by_name[name] = digest
    hashes = {}
    for target in difyctl_setup.TARGETS:
        name = difyctl_setup.asset_name(version, target)
        if name not in by_name:
            raise ValueError(f"the checksums file has no {name}")
        hashes[target] = by_name[name]
    return difyctl_setup.parse_release({"version": version, "sha256": hashes})


def write_version(plugin, version):
    if not PLUGIN_VERSION.fullmatch(version):
        raise ValueError(f"plugin version {version!r} is not X.Y.Z or X.Y.Z+N")
    for rel in MANIFESTS:
        path = plugin / rel
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["version"] = version
        path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def fresh_plugin_dir(out):
    plugin = pathlib.Path(out) / PLUGIN_PATH
    if plugin.exists():
        raise ValueError(f"{plugin} already exists: pass an empty --out")
    return plugin


def build(skill_dir, release, plugin_version, out):
    """Write the plugin to out/connectors/agent-plugin and return that folder."""
    skill_dir = pathlib.Path(skill_dir)
    if not (skill_dir / "SKILL.md").is_file():
        raise ValueError(f"{skill_dir} has no SKILL.md: pass the difyctl folder that `difyctl install skills` wrote")
    plugin = fresh_plugin_dir(out)
    shutil.copytree(ROOT, plugin, ignore=shutil.ignore_patterns(*LEFT_OUT))
    shutil.copytree(skill_dir, plugin / "skills" / "difyctl")
    (plugin / "scripts" / difyctl_setup.RELEASE_FILE.name).write_text(
        json.dumps(release._asdict(), indent=2) + "\n", encoding="utf-8"
    )
    write_version(plugin, plugin_version)
    return plugin


def rebuild(tree, plugin_version, out):
    """Copy an earlier built plugin unchanged, except for its version."""
    plugin = fresh_plugin_dir(out)
    shutil.copytree(tree, plugin)
    write_version(plugin, plugin_version)
    return plugin


def download_skill(release, tmp):
    """Install this computer's difyctl into tmp, check its SHA-256, and return the skill it writes."""
    target = difyctl_setup.target()
    exe = pathlib.Path(tmp) / difyctl_setup.EXE
    difyctl_setup.fetch(
        f"{difyctl_setup.RELEASES}/{release.version}/{difyctl_setup.asset_name(release.version, target)}", exe
    )
    if difyctl_setup.sha256(exe) != release.sha256[target]:
        raise ValueError(f"checksum mismatch for the {target} difyctl")
    exe.chmod(0o755)
    skills = pathlib.Path(tmp) / "skills"
    subprocess.run([str(exe), "install", "skills", str(skills)], check=True, capture_output=True, text=True)
    return skills / "difyctl"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--release-tag", help="Dify release whose difyctl the plugin installs")
    source.add_argument("--rollback-tree", help="an earlier built connectors/agent-plugin folder")
    p.add_argument("--plugin-version", help="defaults to the release tag")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    try:
        if a.rollback_tree:
            if not a.plugin_version:
                raise ValueError("--rollback-tree needs --plugin-version")
            plugin = rebuild(a.rollback_tree, a.plugin_version, a.out)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                sums = pathlib.Path(tmp) / "checksums.txt"
                difyctl_setup.fetch(
                    f"{difyctl_setup.RELEASES}/{a.release_tag}/difyctl-v{a.release_tag}-checksums.txt",
                    sums,
                    progress=False,
                )
                release = parse_checksums(sums.read_text(encoding="utf-8"), a.release_tag)
                plugin = build(download_skill(release, tmp), release, a.plugin_version or a.release_tag, a.out)
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"build failed: {e}")
    print(plugin)


if __name__ == "__main__":
    main()
