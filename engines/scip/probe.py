"""验证真实 ARM64 扩展、内置 SCIP DLL 和 3.13 运行契约。"""

import ctypes
import json
from pathlib import Path
import struct
import sys
import sysconfig
from zipfile import ZipFile

import numpy
import pyscipopt
from pyscipopt import Model, SCIP_PARAMSETTING


def machine(data):
    assert data[:2] == b"MZ"
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    assert data[offset : offset + 4] == b"PE\0\0"
    assert struct.unpack_from("<H", data, offset + 24)[0] == 0x20B
    return struct.unpack_from("<H", data, offset + 4)[0]


def result(model, objective):
    model.optimize()
    assert model.getStatus() == "optimal", model.getStatus()
    value = model.getObjVal()
    assert abs(value - objective) < 1e-5, (objective, value)
    return {"status": str(model.getStatus()), "objective": value}


def new_model(name):
    model = Model(name)
    model.hideOutput()
    model.setPresolve(SCIP_PARAMSETTING.OFF)
    return model


def linear():
    model = new_model("lp")
    x = model.addVar("x", lb=0, ub=5)
    y = model.addVar("y", lb=0, ub=5)
    model.addCons(x + y <= 6.5)
    model.setObjective(3 * x + y, sense="maximize")
    return result(model, 16.5)


def mixed_integer():
    model = new_model("milp")
    x = model.addVar("x", vtype="I", lb=0, ub=5)
    y = model.addVar("y", vtype="I", lb=0, ub=5)
    model.addCons(2 * x + y <= 9.5)
    model.setObjective(3 * x + y, sense="maximize")
    return result(model, 13)


def quadratic():
    model = new_model("qcp")
    x = model.addVar("x", lb=0, ub=5)
    model.addCons(x * x <= 4)
    model.setObjective(x, sense="maximize")
    return result(model, 2)


def infeasible():
    model = Model("iis")
    model.hideOutput()
    x = model.addVar("x", lb=0, ub=6)
    model.addCons(x <= 1, name="upper")
    model.addCons(x >= 2, name="lower")
    model.optimize()
    assert model.getStatus() == "infeasible", model.getStatus()
    model.generateIIS()
    iis = model.getIIS()
    assert iis.isSubscipInfeasible()
    included = sorted(item.name for item in iis.getSubscip().getConss())
    assert included == ["lower", "upper"], included
    return {"status": "infeasible", "conflicting_constraints": included}


def rounding(lib):
    dll = ctypes.CDLL(str(lib))
    current = dll.SCIPintervalGetRoundingMode
    current.restype = ctypes.c_int
    supported = dll.SCIPintervalHasRoundingControl
    supported.restype = ctypes.c_uint
    assert supported()
    previous = current()
    restore = dll.SCIPintervalSetRoundingMode
    restore.restype = None
    restore.argtypes = [ctypes.c_int]
    below = dll.SCIPintervalSetRoundingModeDownwards
    below.restype = None
    above = dll.SCIPintervalSetRoundingModeUpwards
    above.restype = None
    try:
        below()
        lower = current()
        above()
        upper = current()
    finally:
        restore(previous)
    assert lower != upper and current() == previous
    return {"available": True, "down": lower, "up": upper}


def main():
    wheel, report = map(Path, sys.argv[1:])
    assert sys.version_info[:3] == (3, 13, 9)
    assert sysconfig.get_platform() == "win-arm64"
    assert wheel.name.lower() == "pyscipopt-6.2.1-cp313-cp313-win_arm64.whl"
    with ZipFile(wheel) as archive:
        binaries = {
            name: f"0x{machine(archive.read(name)):04x}"
            for name in archive.namelist()
            if name.lower().endswith((".dll", ".pyd", ".exe"))
        }
    assert binaries and all(item == "0xaa64" for item in binaries.values()), binaries
    assert any(item.endswith(".pyd") for item in binaries)
    libraries = [item for item in binaries if "libscip" in item.lower() and item.endswith(".dll")]
    assert len(libraries) == 1, libraries
    assert pyscipopt.__version__ == "6.2.1"
    assert numpy.__version__ == "2.5.2"
    model = Model()
    version = (model.getMajorVersion(), model.getMinorVersion(), model.getTechVersion())
    assert version == (10, 0, 2), version
    site = Path(pyscipopt.__file__).parent.parent
    evidence = {
        "wheel": wheel.name,
        "python_platform": sysconfig.get_platform(),
        "engine_version": ".".join(map(str, version)),
        "pe": binaries,
        "rounding": rounding(site / libraries[0]),
        "lp": linear(),
        "milp": mixed_integer(),
        "qcp": quadratic(),
        "iis": infeasible(),
    }
    report.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
