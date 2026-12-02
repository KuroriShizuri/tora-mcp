#!/usr/bin/env python3
"""Round-trip test for tora_problem.py (runs on Linux, no TORA needed).

1. Parse test-template.txt -> LPProblem.
2. Assert mapped fields equal the known Reddy Mikks problem.
3. Write it back -> byte-identical to the template.
4. Build a fresh LPProblem from structured data -> write -> re-parse
   -> fields equal; line count matches 8 + (ncons+5)*(nvars+2)
   (the grid model -- the old 8 + 10*nvars + ncons*(nvars+2)
   formula is wrong for nvars != 2).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tora_problem import LPProblem, LPConstraint  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "test-template.txt")


def main() -> int:
    with open(TEMPLATE, "rb") as f:
        original = f.read()
    prob = LPProblem.from_file(TEMPLATE)
    assert prob.title == "Reddy Mikks", prob.title
    assert prob.sense == "Maximize", prob.sense
    assert prob.var_names == ["Exterior", "Interior"], prob.var_names
    assert prob.objective == [5.0, 4.0], prob.objective
    assert len(prob.constraints) == 4
    assert prob.constraints[0].coeffs == [6.0, 4.0]
    assert prob.constraints[0].sense == "<="
    assert prob.constraints[0].rhs == 24.0
    assert prob.constraints[1].coeffs == [1.0, 2.0]
    assert prob.constraints[1].rhs == 6.0
    assert prob.constraints[2].coeffs == [-1.0, 1.0]
    assert prob.constraints[2].rhs == 1.0
    assert prob.constraints[3].coeffs == [0.0, 1.0]
    assert prob.constraints[3].rhs == 2.0
    assert prob.lower_bounds == [0.0, 0.0]
    assert prob.upper_bounds == ["infinity", "infinity"]
    assert prob.integer_flags == ["n", "n"]
    assert (prob.l1, prob.l2, prob.l4, prob.l6) == ("3000", "5", "1", "2")
    # Round-trip: byte-identical.
    out = os.path.join(HERE, ".roundtrip.txt")
    prob.to_file(out)
    with open(out, "rb") as f:
        rewritten = f.read()
    assert rewritten == original, (
        f"round-trip differs: {len(rewritten)} vs {len(original)} bytes\n"
        + "\n".join(
            f"line {i+1}: {a!r} != {b!r}"
            for i, (a, b) in enumerate(zip(rewritten.split(b"\r\n"), original.split(b"\r\n")))
            if a != b
        )
    )
    os.remove(out)
    print("round-trip: BYTE-IDENTICAL (44 lines, CRLF, quoted fields)")
    # Fresh build from structured data.
    fresh = LPProblem(
        title="Test LP",
        sense="Minimize",
        var_names=["x1", "x2", "x3"],
        objective=[1.0, 2.0, 3.0],
        constraints=[
            LPConstraint([1.0, 1.0, 1.0], "<=", 10.0),
            LPConstraint([2.0, 0.0, 1.0], ">=", 4.0),
        ],
    )
    lines = fresh.to_lines()
    expected = 8 + (2 + 5) * (3 + 2)
    assert len(lines) == expected, f"{len(lines)} != {expected}"
    out2 = os.path.join(HERE, ".fresh.txt")
    fresh.to_file(out2)
    back = LPProblem.from_file(out2)
    assert back.title == "Test LP" and back.sense == "Minimize"
    assert back.var_names == ["x1", "x2", "x3"]
    assert back.objective == [1.0, 2.0, 3.0]
    assert back.constraints[1].sense == ">=" and back.constraints[1].rhs == 4.0
    # L6 is derived from the problem (str(nvars) = "3" for 3 vars),
    # not the stale hardcoded "2" of the pre-grid-model writer.
    assert (back.l1, back.l2, back.l4, back.l6) == ("3000", "5", "1", "3")
    os.remove(out2)
    print(f"fresh build: OK ({expected} lines, re-parse matches)")
    # IPProblem: Reddy-shape integer problem, 48 lines, round-trip.
    from tora_problem import IPProblem  # noqa: E402
    ip = IPProblem(
        title="Reddy IP",
        sense="Maximize",
        var_names=["Exterior", "Interior"],
        objective=[5.0, 4.0],
        constraints=[
            LPConstraint([6.0, 4.0], "<=", 24.0),
            LPConstraint([1.0, 2.0], "<=", 6.0),
            LPConstraint([-1.0, 1.0], "<=", 1.0),
            LPConstraint([0.0, 1.0], "<=", 2.0),
        ],
    )
    ip_lines = ip.to_lines()
    expected_ip = 8 + (4 + 6) * (2 + 2)
    assert len(ip_lines) == expected_ip, f"{len(ip_lines)} != {expected_ip}"
    assert ip_lines[0] == "5000" and ip_lines[4] == '"Reddy IP"'
    assert ip_lines[7] == '"Maximize"'
    out3 = os.path.join(HERE, ".ip.txt")
    ip.to_file(out3)
    back_ip = IPProblem.from_file(out3)
    assert back_ip.title == "Reddy IP" and back_ip.sense == "Maximize"
    assert back_ip.var_names == ["Exterior", "Interior"]
    assert back_ip.objective == [5.0, 4.0]
    assert len(back_ip.constraints) == 4
    assert back_ip.constraints[0].coeffs == [6.0, 4.0]
    assert back_ip.lower_bounds == [0.0, 0.0]
    assert back_ip.upper_bounds == ["infinity", "infinity"]
    assert back_ip.unrestrd_flags == ["n", "n"]
    assert back_ip.integer_flags == ["y", "y"]
    assert (back_ip.l1, back_ip.l6, back_ip.l7) == ("5000", "2", "4")
    os.remove(out3)
    print(f"IP build: OK ({expected_ip} lines, re-parse matches)")

    # --- TransportProblem (TRANS-SOLVE2 layout) ---
    from tora_problem import TransportProblem
    tr = TransportProblem(
        title="Trans 2x2", source_names=["S1", "S2"],
        dest_names=["D1", "D2"], costs=[[1.0, 5.0], [4.0, 2.0]],
        supply=[10.0, 20.0], demand=[15.0, 15.0])
    tr_lines = tr.to_lines()
    expected_tr = 7 + (2 + 2) * (2 + 2)  # 23 lines
    assert len(tr_lines) == expected_tr, f"{len(tr_lines)} != {expected_tr}"
    assert tr_lines[0] == "4000" and tr_lines[4] == '"Trans 2x2"'
    assert tr_lines[5] == "2" and tr_lines[6] == "2"
    # Row 1: "" + dest names + ""; S1 row: name + costs + supply;
    # Demand row: "" + demands + total.
    assert tr_lines[7:11] == ['""', '"D1"', '"D2"', '""']
    assert tr_lines[11:15] == ['"S1"', '"1.00"', '"5.00"', '"10.00"']
    assert tr_lines[15:19] == ['"S2"', '"4.00"', '"2.00"', '"20.00"']
    assert tr_lines[19:23] == ['""', '"15.00"', '"15.00"', '"30.00"']
    out4 = os.path.join(HERE, ".trans.txt")
    tr.to_file(out4)
    back_tr = TransportProblem.from_file(out4)
    assert back_tr.title == "Trans 2x2"
    assert back_tr.source_names == ["S1", "S2"]
    assert back_tr.dest_names == ["D1", "D2"]
    assert back_tr.costs == [[1.0, 5.0], [4.0, 2.0]]
    assert back_tr.supply == [10.0, 20.0]
    assert back_tr.demand == [15.0, 15.0]
    assert (back_tr.l1, back_tr.l6, back_tr.l7) == ("4000", "2", "2")
    os.remove(out4)
    print(f"Transport build: OK ({expected_tr} lines, re-parse matches)")
    # Unbalanced must fail loudly (no dummy row/col yet).
    try:
        TransportProblem(title="Bad", source_names=["S1"],
                         dest_names=["D1"], costs=[[1.0]],
                         supply=[10.0], demand=[5.0]).to_lines()
        raise AssertionError("unbalanced transport was accepted")
    except ValueError as e:
        assert "unbalanced" in str(e)
    print("Transport unbalanced rejection: OK")

    # --- Transport print parser + validator (TRANS-SOLVE2 fixture) ---
    from tora_driver import (parse_print_output,
                             parse_transport_print_output,
                             validate_transport)
    trans_print = (
        "\r\nTRANSPORTATION MODEL OUTPUT SUMMARY\r\n"
        "Title: Trans 2x2\r\n"
        "Final Iteration No.:  1\r\n"
        "Objective Value (minimum cost) =60.00\r\n"
        "From        To           Amt Shipped   Obj Coeff Obj Contrib\r\n"
        "S1:   S1    D1:   D1              10        1.00       10.00\r\n"
        "S2:   S2    D1:   D1               5        4.00       20.00\r\n"
        "S2:   S2    D2:   D2              15        2.00       30.00")
    parsed_tr = parse_transport_print_output(trans_print)
    assert parsed_tr["status"] == "optimal", parsed_tr
    assert parsed_tr["objective_value"] == 60.0, parsed_tr
    assert len(parsed_tr["allocations"]) == 3, parsed_tr
    assert parsed_tr["allocations"][0] == {
        "source": "S1", "dest": "D1", "amount": 10.0,
        "coeff": 1.0, "contrib": 10.0}, parsed_tr["allocations"][0]
    validate_transport(tr, parsed_tr)
    print("Transport print parse + validate: OK (z=60, x=(10,0,5,15))")
    # A wrong allocation must fail validation loudly.
    bad = dict(parsed_tr)
    bad["allocations"] = [dict(a, amount=9.0)
                          for a in parsed_tr["allocations"]]
    try:
        validate_transport(tr, bad)
        raise AssertionError("wrong allocation passed validation")
    except ValueError:
        pass
    print("Transport validation rejects wrong numbers: OK")

    # --- B&B print parser: OPTIMAL SOLUTION wins over FEASIBLE (IP-OUTPUT2) ---
    bb_print = (
        "INTEGER PROGRAMMING B&B OUTPUT SUMMARY\r\n"
        "Title: Reddy IP\r\n"
        "FEASIBLE SOLUTION 1:\r\n"
        "Objective Value = 19\r\n"
        "Solution found at iteration 3\r\n"
        "x1: Exterior = 3\r\n"
        "x2: Interior = 1\r\n"
        "OPTIMAL SOLUTION:\r\n"
        "Objective Value = 20 (MAX) \r\n"
        "Optimum solution found at iteration  4 \r\n"
        "x1: Exterior = 4\r\n"
        "x2: Interior = 0")
    parsed_bb = parse_print_output(bb_print)
    assert parsed_bb["status"] == "optimal", parsed_bb
    assert parsed_bb["objective_value"] == 20.0, parsed_bb
    assert parsed_bb["variables"] == {"Exterior": 4.0,
                                      "Interior": 0.0}, parsed_bb
    print("B&B print parse: OK (z=20, (4,0), not the feasible z=19)")

    # --- QueuingProblem (QUEUE-HDR layout) ---
    from tora_problem import GameProblem, NetworkProblem, QueuingProblem
    q = QueuingProblem(title="Queue M/M/1",
                       scenarios=[[2.0, 3.0, 1, "", ""],
                                  [4.0, 5.0, 2, 10.0, 20.0],
                                  [1.0, 2.0, 1, "", ""]])
    q_lines = q.to_lines()
    expected_q = 6 + 3 * 5  # 21 lines
    assert len(q_lines) == expected_q, f"{len(q_lines)} != {expected_q}"
    assert q_lines[0] == "6000" and q_lines[4] == '"Queue M/M/1"'
    assert q_lines[5] == "3"
    assert q_lines[6:11] == ['"2.00"', '"3.00"', '"1.00"', '""', '""']
    assert q_lines[11:16] == ['"4.00"', '"5.00"', '"2.00"', '"10.00"', '"20.00"']
    out5 = os.path.join(HERE, ".queue.txt")
    q.to_file(out5)
    back_q = QueuingProblem.from_file(out5)
    assert back_q.title == "Queue M/M/1" and back_q.nscen == 3
    assert back_q.scenarios[0] == [2.0, 3.0, 1.0, "", ""]
    assert back_q.scenarios[1] == [4.0, 5.0, 2.0, 10.0, 20.0]
    assert (back_q.l1, back_q.l6) == ("6000", "3")
    os.remove(out5)
    print(f"Queuing build: OK ({expected_q} lines, re-parse matches)")

    # --- QueuingProblem "infinity" limits (GUI word, round 10;
    # round 14 decides whether the FILE reader accepts it) ---
    qi = QueuingProblem(title="Queue M/M/1 inf",
                        scenarios=[[2.0, 3.0, 1, "infinity", "infinity"]])
    qi_lines = qi.to_lines()
    assert len(qi_lines) == 11, qi_lines
    assert qi_lines[6:11] == ['"2.00"', '"3.00"', '"1.00"',
                              '"infinity"', '"infinity"'], qi_lines
    out6 = os.path.join(HERE, ".queue-inf.txt")
    qi.to_file(out6)
    back_qi = QueuingProblem.from_file(out6)
    assert back_qi.scenarios[0] == [2.0, 3.0, 1.0,
                                    "infinity", "infinity"], back_qi.scenarios
    # float("inf") normalizes to the same literal on write.
    qi2 = QueuingProblem(title="Queue M/M/1 inf2",
                         scenarios=[[2.0, 3.0, 1, float("inf"),
                                     float("inf")]])
    assert qi2.to_lines()[9:11] == ['"infinity"', '"infinity"']
    os.remove(out6)
    print("Queuing infinity limits: OK (literal preserved round-trip)")

    # --- GameProblem (GAME-HDR layout, 2x3 A/B confirmed) ---
    g = GameProblem(title="Game 2x3",
                    payoffs=[[2.0, 5.0, 1.0], [1.0, 3.0, 4.0]])
    g_lines = g.to_lines()
    expected_g = 7 + 2 * 3  # 13 lines
    assert len(g_lines) == expected_g, f"{len(g_lines)} != {expected_g}"
    assert g_lines[0] == "9000" and g_lines[4] == '"Game 2x3"'
    assert g_lines[5] == "2" and g_lines[6] == "3"
    assert g_lines[7:10] == ['"2.00"', '"5.00"', '"1.00"']
    assert g_lines[10:13] == ['"1.00"', '"3.00"', '"4.00"']
    out6 = os.path.join(HERE, ".game.txt")
    g.to_file(out6)
    back_g = GameProblem.from_file(out6)
    assert back_g.title == "Game 2x3" and (back_g.m, back_g.n) == (2, 3)
    assert back_g.payoffs == [[2.0, 5.0, 1.0], [1.0, 3.0, 4.0]]
    assert (back_g.l1, back_g.l6, back_g.l7) == ("9000", "2", "3")
    os.remove(out6)
    print(f"Game build: OK ({expected_g} lines, re-parse matches)")

    # --- NetworkProblem (NET-HDR layout, MST 4 nodes) ---
    nw = NetworkProblem(title="MST 4", subtype="mst",
                        weights=[[0.0, 1.0, 4.0, 3.0],
                                 [1.0, 0.0, 2.0, 5.0],
                                 [4.0, 2.0, 0.0, 6.0],
                                 [3.0, 5.0, 6.0, 0.0]])
    nw_lines = nw.to_lines()
    expected_nw = 6 + 5 * 5 + 1  # 32 lines
    assert len(nw_lines) == expected_nw, f"{len(nw_lines)} != {expected_nw}"
    assert nw_lines[0] == "7001" and nw_lines[4] == '"MST 4"'
    assert nw_lines[5] == "4"
    # Extra row: label-col "0" + 4 zeros; node rows: "0" + weights.
    assert nw_lines[6:11] == ['"0"', '"0.00"', '"0.00"', '"0.00"', '"0.00"']
    assert nw_lines[11:16] == ['"0"', '"0.00"', '"1.00"', '"4.00"', '"3.00"']
    assert nw_lines[-1] == '"0"'
    out7 = os.path.join(HERE, ".net.txt")
    nw.to_file(out7)
    back_nw = NetworkProblem.from_file(out7)
    assert back_nw.title == "MST 4" and back_nw.subtype == "mst"
    assert back_nw.n == 4
    assert back_nw.weights[1] == [1.0, 0.0, 2.0, 5.0]
    assert (back_nw.l1, back_nw.l6) == ("7001", "4")
    os.remove(out7)
    print(f"Network build: OK ({expected_nw} lines, re-parse matches)")
    print("ALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
