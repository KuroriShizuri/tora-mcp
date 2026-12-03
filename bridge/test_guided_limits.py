#!/usr/bin/env python3
"""Local tests for the Opus #11 Q2 guided-loop limits, tightened
per Opus #12 §B-4/Q2 and made sense-aware per Opus #13 S1.

verify_guided_tree_complete() is the fail-closed gate that stops
the guided loop from returning a partial tree as a success:
- every recorded branch must be confirmed by the print
  (a child node exists) -- else "unverified";
- the print must carry an optimum block -- else "unverified";
- the print must carry the optimization sense
  (parsed["sense"], threaded from the problem file) -- else
  "unverified" (fail-closed: never default to Maximize);
- NO childless node may be left open at ANY depth: a node
  that is not an integer solution, not infeasible, and not
  fathomed by bound, with a bound BETTER than the incumbent
  -- above it for Maximize (z > optimum + 1e-6), below it
  for Minimize (z < optimum - 1e-6) -- "unsupported".
  This covers every non-terminal branching text: fractional
  "xN=v.v", TORA's "x?" placeholder for a never-branched node
  (recorded as "unknown" by the parser), or anything else
  unparseable. An unparseable branching is treated as open,
  never skipped.

The two case-8 trees below are the EXACT node lists from the
blob-final run v5r9 (47061116133). x1-first must PASS the gate;
x2-first must FAIL it: N31 (x2<=1, x1>=4) has z=23.33 above
the 23.0 incumbent and was never branched, so the tree is
unfinished (the complete tree has 7 nodes, needing a level-2
choice) and the run must report "unsupported" (Opus #12
option (a)), not optimal.

The MIN trees are the exact negations (min z=-5x1-4x2, same
constraints; optimum (3,2), z=-23): the SAME hole existed
for minimization under the old sense-blind rule -- the min
x2-first tree (N31, z=-23.33 below the -23.0 incumbent)
passed as optimal. The live proof is probe_min_ip.py
(run on the fork); these tests pin the gate logic. The
fathomed-by-bound text "z >= UBound" was confirmed live in
run 47098549182 (the min print's N30).
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_driver import verify_guided_tree_complete  # noqa: E402

X1_TREE = [
    {"id": "N10", "parent": None, "branches": "", "z": 23.75,
     "branching": "x1=3.75"},
    {"id": "N20", "parent": "N10", "branches": "x1<=3", "z": 23.0,
     "branching": "None (integer solution)"},
    {"id": "N21", "parent": "N10", "branches": "x1>=4", "z": 23.33,
     "branching": "x2=0.83"},
    {"id": "N30", "parent": "N21", "branches": "x1>=4, x2<=0",
     "z": 22.5, "branching": "z <= LBound"},
    {"id": "N31", "parent": "N21", "branches": "x1>=4, x2>=1",
     "branching": "infeasible"},
]

X2_TREE = [
    {"id": "N10", "parent": None, "branches": "", "z": 23.75,
     "branching": "x2=1.25"},
    {"id": "N20", "parent": "N10", "branches": "x2<=1", "z": 23.5,
     "branching": "x1=3.90"},
    {"id": "N21", "parent": "N10", "branches": "x2>=2", "z": 23.0,
     "branching": "None (integer solution)"},
    {"id": "N30", "parent": "N20", "branches": "x2<=1, x1<=3",
     "z": 19.0, "branching": "None (integer solution)"},
    # N31's branching is "unknown": TORA prints "x?" for a node
    # whose branching variable was never chosen (the ug7
    # screenshot shows the live tree cell reading "x?" while
    # the branch grid shows the node's values), and the parser
    # records that placeholder as "unknown" explicitly -- never
    # a guessed value. N31 is (x2<=1, x1>=4), z=23.33, i.e.
    # above the 23.0 incumbent: an open node, so this tree
    # must FAIL the gate (see test_x2_first_is_unsupported).
    {"id": "N31", "parent": "N20", "branches": "x2<=1, x1>=4",
     "z": 23.33, "branching": "unknown"},
]


def _parsed(nodes, opt_node, opt_z, sense="Maximize"):
    return {"status": "optimal", "objective_value": opt_z,
            "optimum_node": opt_node, "nodes": nodes,
            "sense": sense}


# Minimization trees (Opus #13 S1): exact negations of the
# case-8 max trees -- min z=-5x1-4x2, same constraints,
# optimum (3,2), z=-23. The fathomed-by-bound text flips
# with the sense: "z >= UBound" (the incumbent is an upper
# bound on a minimum). That text is the symmetric
# counterpart of the max "z <= LBound" printed in the real
# v6r7 run; the live min print (probe_min_ip.py) confirms
# it -- if TORA prints anything else, the gate still holds
# (a fathomed node's z is on the worse side of the
# incumbent, so rule 3 excludes it either way) and the
# fixture here is updated to the live text.
MIN_X1_TREE = [
    {"id": "N10", "parent": None, "branches": "", "z": -23.75,
     "branching": "x1=3.75"},
    {"id": "N20", "parent": "N10", "branches": "x1<=3", "z": -23.0,
     "branching": "None (integer solution)"},
    {"id": "N21", "parent": "N10", "branches": "x1>=4", "z": -23.33,
     "branching": "x2=0.83"},
    {"id": "N30", "parent": "N21", "branches": "x1>=4, x2<=0",
     "z": -22.5, "branching": "z >= UBound"},
    {"id": "N31", "parent": "N21", "branches": "x1>=4, x2>=1",
     "branching": "infeasible"},
]

MIN_X2_TREE = [
    {"id": "N10", "parent": None, "branches": "", "z": -23.75,
     "branching": "x2=1.25"},
    {"id": "N20", "parent": "N10", "branches": "x2<=1", "z": -23.5,
     "branching": "x1=3.90"},
    {"id": "N21", "parent": "N10", "branches": "x2>=2", "z": -23.0,
     "branching": "None (integer solution)"},
    {"id": "N30", "parent": "N20", "branches": "x2<=1, x1<=3",
     "z": -19.0, "branching": "None (integer solution)"},
    # N31 is the min mirror of the max x2-first hole: (x2<=1,
    # x1>=4), z=-23.33 BELOW the -23.0 incumbent, never
    # branched ("x?" -> "unknown"). Under the old sense-blind
    # rule (z > optimum) it passed as optimal -- the S1 bug.
    {"id": "N31", "parent": "N20", "branches": "x2<=1, x1>=4",
     "z": -23.33, "branching": "unknown"},
]


class TestGuidedTreeComplete(unittest.TestCase):
    def test_x1_first_passes(self):
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False},
                   "N20": {"branched": None, "level": 1,
                           "complete": True, "assumed": False},
                   "N21": {"branched": "x2", "level": 1,
                           "assumed": True}}
        out = verify_guided_tree_complete(
            {"visited": visited}, _parsed(X1_TREE, "N20", 23.0))
        self.assertEqual(out["branches_confirmed"], 2)
        self.assertEqual(out["nodes"], 5)

    def test_x2_first_is_unsupported(self):
        # Opus #12 §B-4/Q2 option (a): the 5-node x2-first tree
        # is UNFINISHED -- N31 (z=23.33) sits above the 23.0
        # incumbent and was never branched -- so the gate must
        # fail it with "unsupported" naming N31 and its z,
        # never return it as optimal.
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unsupported") as cm:
            verify_guided_tree_complete(
                {"visited": visited}, _parsed(X2_TREE, "N21", 23.0))
        self.assertIn("N31", str(cm.exception))
        self.assertIn("23.33", str(cm.exception))

    def test_raw_x_placeholder_is_unsupported(self):
        # Defense in depth: the gate must NOT depend on the
        # parser rewriting "x?" to "unknown". The raw literal
        # must fail exactly the same way.
        nodes = [dict(n) for n in X2_TREE]
        nodes[-1] = dict(nodes[-1], branching="x?")
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            verify_guided_tree_complete(
                {"visited": visited}, _parsed(nodes, "N21", 23.0))

    def test_open_node_at_depth1_is_unsupported(self):
        # Rule 3 applies at EVERY depth, not only depth >= 2:
        # N20 here is a depth-1 node with fractional branching,
        # no children, and z above the optimum.
        nodes = [dict(n) for n in X2_TREE[:3]]  # N10/N20/N21 only
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            verify_guided_tree_complete(
                {"visited": visited}, _parsed(nodes, "N21", 23.0))

    def test_open_node_at_depth0_is_unsupported(self):
        # Same at the root: a childless root with a fractional
        # branching and z above the optimum is an open tree.
        nodes = [dict(X2_TREE[0])]  # N10 only
        with self.assertRaisesRegex(ValueError, "unsupported"):
            verify_guided_tree_complete(
                {"visited": {}}, _parsed(nodes, "N21", 23.0))

    def test_assumed_branch_without_child_is_unverified(self):
        # The L1 branch click did nothing (no child in the print).
        nodes = [dict(n) for n in X1_TREE[:3]]  # N10/N20/N21 only
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False},
                   "N21": {"branched": "x2", "level": 1,
                           "assumed": True}}
        with self.assertRaisesRegex(ValueError, "unverified"):
            verify_guided_tree_complete(
                {"visited": visited}, _parsed(nodes, "N20", 23.0))

    def test_no_optimum_block_is_unverified(self):
        parsed = {"status": "unknown", "nodes": X1_TREE}
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unverified"):
            verify_guided_tree_complete({"visited": visited}, parsed)

    def test_branchable_depth2_node_is_unsupported(self):
        # A depth-2 node with fractional branching, no children,
        # and z above the optimum: the tree needs a level-2 click.
        nodes = [dict(n) for n in X2_TREE]
        nodes[-1] = dict(nodes[-1], branching="x2=0.83")
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            verify_guided_tree_complete(
                {"visited": visited}, _parsed(nodes, "N21", 23.0))

    def test_depth2_node_below_optimum_is_fine(self):
        # A depth-2 node with fractional branching but z below
        # the optimum cannot change the answer.
        nodes = [dict(n) for n in X2_TREE]
        nodes[-1] = dict(nodes[-1], branching="x2=0.83", z=22.0)
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        out = verify_guided_tree_complete(
            {"visited": visited}, _parsed(nodes, "N21", 23.0))
        self.assertEqual(out["nodes"], 5)

    def test_integer_depth2_node_is_fine(self):
        nodes = [dict(n) for n in X1_TREE]
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False},
                   "N21": {"branched": "x2", "level": 1,
                           "assumed": True}}
        out = verify_guided_tree_complete(
            {"visited": visited}, _parsed(nodes, "N20", 23.0))
        self.assertEqual(out["branches_confirmed"], 2)

    # -- Opus #13 S1: minimization -------------------------------
    def test_min_x1_first_passes(self):
        # The complete min tree: N30 is fathomed by bound
        # ("z >= UBound", z=-22.5 worse than the -23.0
        # incumbent), N31 infeasible, N20 the integer optimum.
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False},
                   "N20": {"branched": None, "level": 1,
                           "complete": True, "assumed": False},
                   "N21": {"branched": "x2", "level": 1,
                           "assumed": True}}
        out = verify_guided_tree_complete(
            {"visited": visited},
            _parsed(MIN_X1_TREE, "N20", -23.0, "Minimize"))
        self.assertEqual(out["branches_confirmed"], 2)
        self.assertEqual(out["nodes"], 5)
        self.assertEqual(out["sense"], "Minimize")

    def test_min_x2_first_is_unsupported(self):
        # The S1 bug, pinned: N31 (z=-23.33) sits BELOW the
        # -23.0 incumbent and was never branched, so the min
        # tree is unfinished -- the gate must fail it with
        # "unsupported" naming N31 and its z. The old
        # sense-blind rule (z > optimum) let this tree pass.
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unsupported") as cm:
            verify_guided_tree_complete(
                {"visited": visited},
                _parsed(MIN_X2_TREE, "N21", -23.0, "Minimize"))
        self.assertIn("N31", str(cm.exception))
        self.assertIn("-23.33", str(cm.exception))

    def test_missing_sense_is_unverified(self):
        # Fail-closed: no sense threaded means the gate cannot
        # tell which side of the incumbent is "better" -- it
        # must NOT default to Maximize.
        parsed = _parsed(X1_TREE, "N20", 23.0)
        del parsed["sense"]
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False},
                   "N21": {"branched": "x2", "level": 1,
                           "assumed": True}}
        with self.assertRaisesRegex(ValueError, "unverified"):
            verify_guided_tree_complete({"visited": visited}, parsed)

    def test_unknown_sense_is_unverified(self):
        parsed = _parsed(X1_TREE, "N20", 23.0, sense="Bogus")
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unverified"):
            verify_guided_tree_complete({"visited": visited}, parsed)

    def test_min_fathom_text_is_terminal(self):
        # A min node explicitly fathomed by bound is terminal
        # even when its z looks "better" than the incumbent
        # (contradictory print data -- the fathom verdict is
        # trusted, as in the max "z <= LBound" case).
        nodes = [dict(n) for n in MIN_X1_TREE]
        nodes[3] = dict(nodes[3], z=-23.5)
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False},
                   "N21": {"branched": "x2", "level": 1,
                           "assumed": True}}
        out = verify_guided_tree_complete(
            {"visited": visited},
            _parsed(nodes, "N20", -23.0, "Minimize"))
        self.assertEqual(out["nodes"], 5)

    def test_max_fathom_text_not_terminal_under_minimize(self):
        # The fathom text is sense-aware: "z <= LBound" does
        # NOT terminal-ize a node in a Minimize run. A min
        # node carrying the max text with z below the
        # incumbent is open.
        nodes = [dict(n) for n in MIN_X1_TREE]
        nodes[3] = dict(nodes[3], branching="z <= LBound",
                        z=-23.5)
        visited = {"N10": {"branched": "x1", "level": 0,
                           "assumed": False},
                   "N21": {"branched": "x2", "level": 1,
                           "assumed": True}}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            verify_guided_tree_complete(
                {"visited": visited},
                _parsed(nodes, "N20", -23.0, "Minimize"))

    def test_min_node_within_tolerance_is_fine(self):
        # z = optimum - 5e-7 is within the explicit 1e-6
        # tolerance: not an open node (two-decimal print
        # values cannot resolve finer than this).
        nodes = [dict(n) for n in MIN_X2_TREE]
        nodes[-1] = dict(nodes[-1], z=-23.0 - 5e-7)
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        out = verify_guided_tree_complete(
            {"visited": visited},
            _parsed(nodes, "N21", -23.0, "Minimize"))
        self.assertEqual(out["nodes"], 5)

    def test_min_node_beyond_tolerance_is_unsupported(self):
        # z = optimum - 2e-6 is beyond the 1e-6 tolerance:
        # an open node.
        nodes = [dict(n) for n in MIN_X2_TREE]
        nodes[-1] = dict(nodes[-1], z=-23.0 - 2e-6)
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            verify_guided_tree_complete(
                {"visited": visited},
                _parsed(nodes, "N21", -23.0, "Minimize"))

    def test_max_node_within_tolerance_is_fine(self):
        # Mirror on the Maximize side: z = optimum + 5e-7
        # is within tolerance.
        nodes = [dict(n) for n in X2_TREE]
        nodes[-1] = dict(nodes[-1], z=23.0 + 5e-7)
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        out = verify_guided_tree_complete(
            {"visited": visited}, _parsed(nodes, "N21", 23.0))
        self.assertEqual(out["nodes"], 5)

    def test_max_node_beyond_tolerance_is_unsupported(self):
        # z = optimum + 2e-6 is beyond tolerance (the old
        # 1e-9 comparison would have flagged even 5e-7 --
        # the 1e-6 tolerance is the Opus #13 S1 change).
        nodes = [dict(n) for n in X2_TREE]
        nodes[-1] = dict(nodes[-1], z=23.0 + 2e-6)
        visited = {"N10": {"branched": "x2", "level": 0,
                           "assumed": False},
                   "N20": {"branched": "x1", "level": 1,
                           "assumed": True},
                   "N21": {"branched": None, "level": 1,
                           "complete": True, "assumed": False}}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            verify_guided_tree_complete(
                {"visited": visited}, _parsed(nodes, "N21", 23.0))


if __name__ == "__main__":
    unittest.main()
