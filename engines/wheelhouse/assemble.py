"""固定来源下载、运行凭据核对及离线求解器发布包组装。"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

from audit_wheels import audit_wheels

ROOT = Path(__file__).resolve().parent
SELECTION = ROOT / "builds.json"
PYTHON_NAME = "cpython-3.13.9+20251014-aarch64-pc-windows-msvc-install_only_stripped.tar.gz"
PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20251014/"
    + PYTHON_NAME.replace("+", "%2B")
)
PYTHON_SHA = "419cce7a099d21389fca32a9fd4f7364fc61b91a760369c803de57c6ee1ddb99"
ENGINE_ASSETS = {
    "scip": (
        "ci/scip-arm64",
        ".github/workflows/engine-scip-arm64.yml",
        "scip-win-arm64",
        "pyscipopt-6.2.1-cp313-cp313-win_arm64.whl",
    ),
    "cp_sat": (
        "ci/cpsat-arm64",
        ".github/workflows/engine-cpsat-arm64.yml",
        "cp-sat-win-arm64",
        "ortools-9.15.6755-cp313-cp313-win_arm64.whl",
    ),
}


def download(url, file, expected_size, expected_hash):
    partial = file.with_suffix(file.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as response, partial.open("xb") as output:
        shutil.copyfileobj(response, output)
    with partial.open("rb") as checked:
        digest = hashlib.file_digest(checked, "sha256").hexdigest()
    if partial.stat().st_size != expected_size or digest != expected_hash:
        raise ValueError(f"来源文件大小或 SHA-256 不符：{file.name}")
    partial.replace(file)


def gh(*arguments):
    return subprocess.check_output(["gh", *arguments], text=True, encoding="utf-8")


def import_engine(package_root, assets, selection):
    branch, workflow, artifact, file = assets
    run_id = selection.get("run")
    commit = selection.get("sha", "")
    if not isinstance(run_id, int) or run_id <= 0 or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("引擎来源须为明确的 run 和完整提交")
    repository = os.environ["GITHUB_REPOSITORY"]
    info = json.loads(gh("api", f"repos/{repository}/actions/runs/{run_id}"))
    if (info["head_sha"], info["head_branch"], info["conclusion"], info["path"]) != (
        commit, branch, "success", workflow
    ) or info["head_repository"]["full_name"] != repository:
        raise ValueError(f"{artifact} 的运行来源、提交或状态不符")
    output = package_root / "sources" / artifact
    gh("run", "download", str(run_id), "--repo", repository, "--name", artifact, "--dir", str(output))
    wheels = list(output.rglob("*.whl"))
    if len(wheels) != 1 or wheels[0].name.lower() != file:
        raise ValueError(f"{artifact} 的 wheel 文件不符")
    wheels[0].replace(package_root / "wheels" / file)
    return {"run": run_id, "sha": commit, "wheel": file}


def prepare(workspace):
    package_root = workspace / "offline"
    wheel_directory = package_root / "wheels"
    wheel_directory.mkdir(parents=True)
    lock = json.loads((ROOT / "dependencies.json").read_text())
    for asset in lock["files"]:
        target = wheel_directory / asset["file"]
        if target.parent != wheel_directory:
            raise ValueError("无效的依赖文件名")
        download(asset["url"], target, asset["bytes"], asset["sha256"])

    selection = json.loads(SELECTION.read_text()) if SELECTION.exists() else None
    dependencies = dict(lock)
    if selection is not None:
        engines = {name: import_engine(package_root, values, selection[name])
                   for name, values in ENGINE_ASSETS.items()}
        dependencies["engine_builds"] = engines
    dependencies["wheel_evidence"] = audit_wheels(wheel_directory)
    (package_root / "WHEELHOUSE.json").write_text(json.dumps(dependencies, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(ROOT / "audit_wheels.py", package_root)
    download(PYTHON_URL, workspace / PYTHON_NAME, 20_048_395, PYTHON_SHA)
    subprocess.run(["tar", "-xzf", str(workspace / PYTHON_NAME), "-C", str(workspace)], check=True)
    print(f"已核验 {len(dependencies['wheel_evidence'])} 个 wheel")


def publishable(workspace):
    package_root = workspace / "offline"
    with (package_root / "WHEELHOUSE.json").open(encoding="utf-8") as manifest:
        declared = json.load(manifest)
    run_proof = package_root / "NATIVE-SMOKE.json"
    proof = json.loads(run_proof.read_text(encoding="utf-8"))
    if (proof.get("platform") != "win-arm64" or proof.get("python") != "3.13.9"
            or not proof.get("cp_sat") or not proof.get("scip") or not declared.get("engine_builds")):
        raise ValueError("发布需要两种引擎在原生 Python 上的求解记录")
    release = workspace / "release"
    release.mkdir()
    archive_name = "offline-solvers-cp313-windows-arm64.zip"
    with zipfile.ZipFile(release / archive_name, "w", zipfile.ZIP_STORED) as bundle:
        for file in sorted(package_root.rglob("*")):
            if file.is_file():
                bundle.write(file, file.relative_to(package_root).as_posix())
    for engine in declared["engine_builds"].values():
        name = engine["wheel"]
        shutil.copy2(package_root / "wheels" / name, release / name)
    for file in ("WHEELHOUSE.json", "NATIVE-SMOKE.json"):
        shutil.copy2(package_root / file, release / file)
    checksums = []
    for file in sorted(release.iterdir()):
        with file.open("rb") as contents:
            checksums.append(f"{hashlib.file_digest(contents, 'sha256').hexdigest()}  {file.name}")
    (release / "SHA256SUMS.txt").write_bytes(("\n".join(checksums) + "\n").encode("ascii"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "publishable"))
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    (prepare if args.stage == "prepare" else publishable)(args.workspace.resolve())
