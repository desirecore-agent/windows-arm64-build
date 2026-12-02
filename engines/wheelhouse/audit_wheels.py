"""静态核对 wheel 架构，并在目标 Python 上实际执行两种求解。"""

import argparse
import hashlib
import json
import struct
import sys
import sysconfig
import zipfile
from pathlib import Path


def pe_machine(stream):
    header = stream.read(64)
    if len(header) != 64 or header[:2] != b"MZ":
        raise ValueError("缺少 Windows PE 文件头")
    offset = struct.unpack_from("<I", header, 0x3C)[0]
    stream.seek(offset)
    coff = stream.read(26)
    if len(coff) != 26 or coff[:4] != b"PE\0\0":
        raise ValueError("缺少 Windows COFF 文件头")
    return struct.unpack_from("<H", coff, 4)[0], struct.unpack_from("<H", coff, 24)[0]


def wheel_architectures(wheel):
    binaries = []
    with zipfile.ZipFile(wheel) as archive:
        for member in archive.namelist():
            if Path(member).suffix.lower() not in (".pyd", ".dll", ".exe"):
                continue
            with archive.open(member) as stream:
                machine, image_format = pe_machine(stream)
            if (machine, image_format) != (0xAA64, 0x20B):
                raise ValueError(f"{wheel.name}/{member} 不是 ARM64 PE32+：0x{machine:04x}")
            binaries.append(member)
    if wheel.name.endswith("-win_arm64.whl") != bool(binaries):
        raise ValueError(f"{wheel.name} 的平台标签与实际原生文件不符")
    return binaries


def audit_wheels(wheel_directory):
    wheels = sorted(wheel_directory.glob("*.whl"))
    if not wheels:
        raise ValueError("wheel 目录为空")
    return {
        wheel.name: {
            "bytes": wheel.stat().st_size,
            "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
            "arm64_pe_entries": wheel_architectures(wheel),
        }
        for wheel in wheels
    }


def verify_native_python():
    if not (sys.platform == "win32" and sysconfig.get_platform() == "win-arm64"):
        raise RuntimeError(f"Python 平台必须是 win-arm64，实测 {sysconfig.get_platform()}")
    if sys.version_info[:3] != (3, 13, 9):
        raise RuntimeError(f"预期 CPython 3.13.9，实测 {sys.version}")
    with open(sys.executable, "rb") as stream:
        if pe_machine(stream) != (0xAA64, 0x20B):
            raise RuntimeError("CPython 可执行程序不是 ARM64")


def scip_smoke():
    from pyscipopt import Model
    from pyscipopt import scip

    with open(scip.__file__, "rb") as stream:
        assert pe_machine(stream) == (0xAA64, 0x20B)

    def maximize(kind, quadratic, expected):
        model = Model()
        model.hideOutput()
        x = model.addVar("x", lb=0, ub=5, vtype=kind)
        y = model.addVar("y", lb=0, ub=5, vtype=kind)
        if quadratic:
            model.addCons(x * x + y * y <= 4)
            model.addCons(y == 0)
        else:
            model.addCons(2 * x + y <= 5)
        model.setObjective(x, "maximize")
        model.optimize()
        assert model.getStatus() == "optimal"
        assert abs(model.getVal(x) - expected) < 1e-5
        return model.getObjVal()

    impossible = Model()
    impossible.hideOutput()
    x = impossible.addVar("x", lb=0, ub=3)
    impossible.addCons(x >= 2)
    impossible.addCons(x <= 1)
    impossible.optimize()
    assert impossible.getStatus() == "infeasible"
    iis = impossible.generateIIS()
    assert iis.isSubscipInfeasible() and iis.getSubscip().getConss()

    version = (
        impossible.getMajorVersion(), impossible.getMinorVersion(), impossible.getTechVersion()
    )
    assert version == (10, 0, 2)
    return {
        "version": ".".join(map(str, version)),
        "lp": maximize("C", False, 2.5),
        "milp": maximize("I", False, 2),
        "qcp": maximize("C", True, 2),
        "iis": "pass",
    }


def cp_sat_smoke():
    from ortools import __version__
    from ortools.sat.python import cp_model, cp_model_helper

    with open(cp_model_helper.__file__, "rb") as stream:
        assert pe_machine(stream) == (0xAA64, 0x20B)
    assert __version__ == "9.15.6755"

    model = cp_model.CpModel()
    first_start = model.new_int_var(0, 1, "first_start")
    next_start = model.new_int_var(0, 4, "next_start")
    choice = model.new_int_var(4, 5, "choice")
    present = model.new_bool_var("present")
    forward = model.new_bool_var("forward")
    backward = model.new_bool_var("backward")
    first = model.new_optional_fixed_size_interval_var(first_start, 2, present, "first")
    next_interval = model.new_fixed_size_interval_var(next_start, 1, "next")
    model.add(present == 1)
    model.add(next_start >= 2).only_enforce_if(present)
    model.add_all_different([first_start, next_start])
    model.add_allowed_assignments([first_start, next_start], [(0, 2), (1, 3)])
    model.add_element(first_start, [4, 5], choice)
    model.add_no_overlap([first, next_interval])
    model.add_cumulative([first, next_interval], [1, 2], 2)
    model.add_circuit([(0, 1, forward), (1, 0, backward)])
    model.minimize(next_start)
    solver = cp_model.CpSolver()
    assert solver.solve(model) == cp_model.OPTIMAL
    assert (solver.value(first_start), solver.value(next_start), solver.value(choice)) == (0, 2, 4)
    assert solver.value(forward) == 1
    return {"version": __version__, "objective": solver.objective_value, "global_constraints": "pass"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("wheels", "native"))
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    if args.stage == "wheels":
        if args.directory is None:
            parser.error("wheels 需要 --directory")
        result = audit_wheels(args.directory)
    else:
        verify_native_python()
        from pydantic import BaseModel

        class Sample(BaseModel):
            value: int

        assert Sample.model_validate({"value": 2}, strict=True).value == 2
        result = {
            "python": sys.version.split()[0],
            "platform": sysconfig.get_platform(),
            "scip": scip_smoke(),
            "cp_sat": cp_sat_smoke(),
            "pydantic": "pass",
        }
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
