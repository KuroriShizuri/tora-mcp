#!/usr/bin/env python3
"""Parser + validator tests for the Game and Network print files.

Fixtures are REAL TORA print files captured on the Windows runner
(no hand-written samples): GAME-SOLVE4 (run 46773437829, value
2.00, saddle (A1,B1)) and NET-SOLVE4 (run 46773444052, MST length
6.00, edges 1-2/2-3/1-4). The validators must ACCEPT the real
prints and REJECT tampered numbers -- a misread must fail loudly,
never reach the user as a confident answer.
"""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_driver import (parse_flow_print_output, parse_game_print_output,  # noqa: E402
                         parse_network_print_output,
                         parse_queuing_print_output,
                         parse_shortest_print_output, validate_flow,
                         validate_game,
                         validate_network, validate_queuing,
                         validate_shortest)
from tora_problem import GameProblem, NetworkProblem, QueuingProblem  # noqa: E402


def _fixture(name: str) -> str:
    with open(os.path.join(HERE, "test-fixtures", name),
              encoding="cp1252") as f:
        return f.read()


class GameParseTests(unittest.TestCase):
    def setUp(self):
        self.text = _fixture("tora-print-game.txt")
        self.problem = GameProblem(title="Game saddle",
                                   payoffs=[[2.0, 5.0], [1.0, 3.0]])
        self.parsed = parse_game_print_output(self.text)

    def test_real_print_parses(self):
        self.assertEqual(self.parsed["status"], "optimal")
        self.assertEqual(self.parsed["value"], 2.0)
        self.assertEqual(self.parsed["a_mix"], {"A1": 1.0, "A2": 0.0})
        self.assertEqual(self.parsed["b_mix"], {"B1": 1.0, "B2": 0.0})
        self.assertEqual(self.parsed["payoffs"],
                         [[2.0, 5.0], [1.0, 3.0]])

    def test_validator_accepts_real_print(self):
        validate_game(self.problem, self.parsed)  # must not raise

    def test_validator_rejects_wrong_value(self):
        bad = dict(self.parsed, value=3.0)
        with self.assertRaises(ValueError):
            validate_game(self.problem, bad)

    def test_validator_rejects_non_equilibrium_mix(self):
        bad = dict(self.parsed, a_mix={"A1": 0.0, "A2": 1.0})
        with self.assertRaises(ValueError):
            validate_game(self.problem, bad)

    def test_validator_rejects_wrong_payoffs(self):
        bad = dict(self.parsed, payoffs=[[2.0, 5.0], [1.0, 9.0]])
        with self.assertRaises(ValueError):
            validate_game(self.problem, bad)

    def test_empty_text_is_unknown(self):
        self.assertEqual(parse_game_print_output("")["status"], "unknown")


class NetworkParseTests(unittest.TestCase):
    def setUp(self):
        self.text = _fixture("tora-print-network-mst.txt")
        self.problem = NetworkProblem(
            title="MST 4", subtype="mst",
            weights=[[0.0, 1.0, 4.0, 3.0],
                     [1.0, 0.0, 2.0, 5.0],
                     [4.0, 2.0, 0.0, 6.0],
                     [3.0, 5.0, 6.0, 0.0]])
        self.parsed = parse_network_print_output(self.text)

    def test_real_print_parses(self):
        self.assertEqual(self.parsed["status"], "optimal")
        self.assertEqual(self.parsed["length"], 6.0)
        self.assertEqual(self.parsed["edges"], [
            {"from_node": 2, "to_node": 1, "length": 1.0},
            {"from_node": 3, "to_node": 2, "length": 2.0},
            {"from_node": 4, "to_node": 1, "length": 3.0},
        ])

    def test_validator_accepts_real_print(self):
        validate_network(self.problem, self.parsed)  # must not raise

    def test_validator_rejects_wrong_length(self):
        bad = dict(self.parsed, length=7.0)
        with self.assertRaises(ValueError):
            validate_network(self.problem, bad)

    def test_validator_rejects_wrong_edge_length(self):
        bad = dict(self.parsed, edges=[
            {"from_node": 2, "to_node": 1, "length": 9.0},
            {"from_node": 3, "to_node": 2, "length": 2.0},
            {"from_node": 4, "to_node": 1, "length": 3.0},
        ])
        with self.assertRaises(ValueError):
            validate_network(self.problem, bad)

    def test_validator_rejects_cycle(self):
        bad = dict(self.parsed, edges=[
            {"from_node": 2, "to_node": 1, "length": 1.0},
            {"from_node": 3, "to_node": 2, "length": 2.0},
            {"from_node": 1, "to_node": 2, "length": 1.0},
        ])
        with self.assertRaises(ValueError):
            validate_network(self.problem, bad)

    def test_empty_text_is_unknown(self):
        self.assertEqual(parse_network_print_output("")["status"],
                         "unknown")


class ShortestParseTests(unittest.TestCase):
    """Real TORA SHORTEST ROUTES -- FLOYD'S print: round 2
    (run 46782593334). The validator recomputes the distance with
    Bellman-Ford and checks the route's endpoints, simplicity,
    arcs, and edge-weight sum."""

    def setUp(self):
        self.text = _fixture("tora-print-network-shortest-floyd.txt")
        self.problem = NetworkProblem(
            title="Shortest 4", subtype="shortest",
            weights=[[0.0, 1.0, 10.0, 10.0],
                     [1.0, 0.0, 1.0, 10.0],
                     [10.0, 1.0, 0.0, 1.0],
                     [10.0, 10.0, 1.0, 0.0]])
        self.parsed = parse_shortest_print_output(self.text)

    def test_real_print_parses(self):
        self.assertEqual(self.parsed["status"], "optimal")
        self.assertEqual(self.parsed["algorithm"], "floyd")
        self.assertEqual(self.parsed["from_node"], 1)
        self.assertEqual(self.parsed["to_node"], 4)
        self.assertEqual(self.parsed["distance"], 3.0)
        self.assertEqual(self.parsed["route"], [1, 2, 3, 4])

    def test_validator_accepts_real_print(self):
        validate_shortest(self.problem, self.parsed)  # must not raise

    def test_validator_rejects_wrong_distance(self):
        bad = dict(self.parsed, distance=3.5)
        with self.assertRaises(ValueError):
            validate_shortest(self.problem, bad)

    def test_validator_rejects_direct_route(self):
        # 1->4 is an arc (weight 10) but its sum is not the
        # printed distance, so it is not the shortest route.
        bad = dict(self.parsed, route=[1, 4])
        with self.assertRaises(ValueError):
            validate_shortest(self.problem, bad)

    def test_validator_rejects_wrong_route(self):
        # 1->3->4 sums to 11, not the printed 3.00.
        bad = dict(self.parsed, route=[1, 3, 4])
        with self.assertRaises(ValueError):
            validate_shortest(self.problem, bad)

    def test_empty_text_is_unknown(self):
        self.assertEqual(parse_shortest_print_output("")["status"],
                         "unknown")


class FlowParseTests(unittest.TestCase):
    """Real TORA MAXIMUM FLOW print: round 4 (run 46783803452).
    The validator recomputes the max flow with Edmonds-Karp and
    checks the value, per-arc capacities, flow conservation at
    every intermediate node, and source outflow / sink inflow.
    (The round-4 probe reported pass=false only because its
    brief expected 16 -- the cut {N1,N2}|{N3,N4} -- which is
    NOT minimal; the binding cut {N1,N2,N3}|{N4} is 14, and
    Edmonds-Karp agrees with TORA's 14.)"""

    def setUp(self):
        self.text = _fixture("tora-print-network-flow.txt")
        self.problem = NetworkProblem(
            title="Flow 4", subtype="flow",
            weights=[[0.0, 10.0, 10.0, 0.0],
                     [0.0, 0.0, 2.0, 4.0],
                     [0.0, 0.0, 0.0, 10.0],
                     [0.0, 0.0, 0.0, 0.0]])
        self.parsed = parse_flow_print_output(self.text)

    def test_real_print_parses(self):
        self.assertEqual(self.parsed["status"], "optimal")
        self.assertEqual(self.parsed["value"], 14.0)
        self.assertEqual(self.parsed["flows"], [
            [0.0, 4.0, 10.0, 0.0],
            [0.0, 0.0, 0.0, 4.0],
            [0.0, 0.0, 0.0, 10.0],
            [0.0, 0.0, 0.0, 0.0],
        ])

    def test_validator_accepts_real_print(self):
        validate_flow(self.problem, self.parsed)  # must not raise

    def test_validator_rejects_wrong_value(self):
        # 16 was the round-4 probe's wrong expectation -- the
        # binding cut is 14, so 16 must fail.
        bad = dict(self.parsed, value=16.0)
        with self.assertRaises(ValueError):
            validate_flow(self.problem, bad)

    def test_validator_rejects_conservation_break(self):
        # N1->N2 5.0: N2 would take in 5 but only send out 4.
        bad = dict(self.parsed, flows=[
            [0.0, 5.0, 10.0, 0.0],
            [0.0, 0.0, 0.0, 4.0],
            [0.0, 0.0, 0.0, 10.0],
            [0.0, 0.0, 0.0, 0.0],
        ])
        with self.assertRaises(ValueError):
            validate_flow(self.problem, bad)

    def test_validator_rejects_sink_shortfall(self):
        # N3->N4 9.0: sink inflow is 13, not the printed 14.
        bad = dict(self.parsed, flows=[
            [0.0, 4.0, 10.0, 0.0],
            [0.0, 0.0, 0.0, 4.0],
            [0.0, 0.0, 0.0, 9.0],
            [0.0, 0.0, 0.0, 0.0],
        ])
        with self.assertRaises(ValueError):
            validate_flow(self.problem, bad)

    def test_empty_text_is_unknown(self):
        self.assertEqual(parse_flow_print_output("")["status"],
                         "unknown")


class QueuingParseTests(unittest.TestCase):
    """Real TORA QUEUEING OUTPUT ANALYSIS prints: round 14 M/M/1
    (run 46779693844, "infinity" limits) and round 4 finite
    100/100 (run 46773431888). The validator recomputes every
    metric from the general M/M/c/K/N birth-death chain."""

    def setUp(self):
        self.mm1_text = _fixture("tora-print-queuing-mm1.txt")
        self.mm1_problem = QueuingProblem(
            title="Queue M/M/1 inf",
            scenarios=[[2.0, 3.0, 1, "infinity", "infinity"]])
        self.mm1 = parse_queuing_print_output(self.mm1_text)
        self.fin_text = _fixture("tora-print-queuing-finite100.txt")
        self.fin_problem = QueuingProblem(
            title="Queue M/M/1",
            scenarios=[[2.0, 3.0, 1, 100.0, 100.0]])
        self.fin = parse_queuing_print_output(self.fin_text)

    def test_mm1_print_parses(self):
        self.assertEqual(self.mm1["status"], "optimal")
        self.assertEqual(self.mm1["scenario"], 1)
        self.assertEqual(self.mm1["model"], "M/M/1")
        self.assertEqual(self.mm1["system_limit"], "infinity")
        self.assertEqual(self.mm1["source_limit"], "infinity")
        self.assertEqual(self.mm1["lambda"], 2.0)
        self.assertEqual(self.mm1["mu"], 3.0)
        self.assertEqual(self.mm1["lambda_eff"], 2.0)
        self.assertEqual(self.mm1["rho"], 0.66667)
        self.assertEqual(self.mm1["ls"], 2.0)
        self.assertEqual(self.mm1["lq"], 1.33333)
        self.assertEqual(self.mm1["ws"], 1.0)
        self.assertEqual(self.mm1["wq"], 0.66667)
        self.assertEqual(self.mm1["pn"][0], 0.33333)
        self.assertEqual(self.mm1["pn"][1], 0.22222)

    def test_validator_accepts_mm1(self):
        validate_queuing(self.mm1_problem, self.mm1)  # must not raise

    def test_validator_rejects_wrong_ls(self):
        bad = dict(self.mm1, ls=2.5)
        with self.assertRaises(ValueError):
            validate_queuing(self.mm1_problem, bad)

    def test_validator_rejects_wrong_rho(self):
        bad = dict(self.mm1, rho=0.5)
        with self.assertRaises(ValueError):
            validate_queuing(self.mm1_problem, bad)

    def test_finite100_print_parses(self):
        self.assertEqual(self.fin["status"], "optimal")
        self.assertEqual(self.fin["system_limit"], "100")
        self.assertEqual(self.fin["source_limit"], "100")
        self.assertEqual(self.fin["lambda_eff"], 3.0)
        self.assertEqual(self.fin["ls"], 98.5)
        self.assertEqual(self.fin["lq"], 97.5)
        self.assertEqual(self.fin["ws"], 32.83)
        self.assertEqual(self.fin["wq"], 32.5)

    def test_validator_accepts_finite100(self):
        validate_queuing(self.fin_problem, self.fin)  # must not raise

    def test_validator_rejects_wrong_finite_ls(self):
        bad = dict(self.fin, ls=90.0)
        with self.assertRaises(ValueError):
            validate_queuing(self.fin_problem, bad)

    def test_empty_text_is_unknown(self):
        self.assertEqual(parse_queuing_print_output("")["status"],
                         "unknown")


if __name__ == "__main__":
    unittest.main()
