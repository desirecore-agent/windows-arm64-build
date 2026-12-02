"""校验 OR-Tools wheel 的 ARM64 PE 载荷和 CP-SAT 行为。"""

import hashlib
import json
from pathlib import Path
import struct
import sys
import sysconfig
from zipfile import ZipFile

import ortools
from ortools.sat.python import cp_model, cp_model_helper


def verify_wheel(wheel: Path) -> list[str]:
    native_files = []
    with ZipFile(wheel) as archive:
        for name in archive.namelist():
            if not name.lower().endswith((".dll", ".pyd", ".exe")):
                continue
            with archive.open(name) as binary:
                header = binary.read(64)
                assert header.startswith(b"MZ"), name
                pe_offset = struct.unpack_from("<I", header, 0x3C)[0]
                binary.seek(pe_offset)
                signature, machine = struct.unpack("<4sH", binary.read(6))
                assert signature == b"PE\x00\x00" and machine == 0xAA64, (name, machine)
            native_files.append(name)
    assert any("/cp_model_helper." in name and name.endswith(".pyd") for name in native_files)
    return native_files


def verify_solver() -> dict:
    model = cp_model.CpModel()
    start_a = model.new_int_var(0, 9, "start_a")
    start_b = model.new_int_var(0, 9, "start_b")
    end_b = model.new_int_var(0, 9, "end_b")
    a = model.new_fixed_size_interval_var(start_a, 3, "a")
    present = model.new_bool_var("present")
    b = model.new_optional_interval_var(start_b, 2, end_b, present, "b")
    model.add(present == 1)
    model.add_no_overlap([a, b])
    model.add_cumulative([a, b], [2, 2], 2)
    model.add_all_different([start_a, start_b])
    model.add_allowed_assignments([start_a, start_b], [(0, 3), (2, 0)])
    selection = model.new_int_var(0, 1, "selection")
    model.add_element(selection, [0, 2], start_a)
    model.add(start_a == 0).only_enforce_if(present)
    arc_a = model.new_bool_var("arc_a")
    arc_b = model.new_bool_var("arc_b")
    model.add_circuit([(0, 1, arc_a), (1, 0, arc_b)])
    model.minimize(end_b)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 10
    assert solver.solve(model) == cp_model.OPTIMAL
    assert (solver.value(start_a), solver.value(start_b), solver.value(end_b)) == (0, 3, 5)
    assert solver.value(arc_a) == solver.value(arc_b) == 1
    assert solver.objective_value == solver.best_objective_bound == 5

    impossible = cp_model.CpModel()
    x = impossible.new_bool_var("x")
    a1 = impossible.new_bool_var("a1")
    a2 = impossible.new_bool_var("a2")
    impossible.add(x == 0).only_enforce_if(a1)
    impossible.add(x == 1).only_enforce_if(a2)
    impossible.add_assumptions([a1, a2])
    assert solver.solve(impossible) == cp_model.INFEASIBLE
    assert set(solver.sufficient_assumptions_for_infeasibility()) == {a1.index, a2.index}
    return {"objective": 5, "search_workers": 1, "infeasible_core_size": 2}


def main() -> None:
    wheel, receipt = (Path(value) for value in sys.argv[1:])
    assert sysconfig.get_platform() == "win-arm64"
    assert sys.version_info[:3] == (3, 13, 9)
    assert ortools.__version__ == "9.15.6755"
    assert Path(cp_model_helper.__file__).is_relative_to(sys.prefix)
    native_files = verify_wheel(wheel)
    result = verify_solver()
    with wheel.open("rb") as data:
        digest = hashlib.file_digest(data, "sha256").hexdigest()
    receipt.write_text(
        json.dumps({
            "python": "3.13.9",
            "version": ortools.__version__,
            "platform": sysconfig.get_platform(),
            "native_machine": "0xaa64",
            "native_files": native_files,
            "solver": result,
            "wheel_sha256": digest,
        }, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
