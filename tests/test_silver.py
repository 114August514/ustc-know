import unittest

from ustc_know.evaluation.silver import _available_in_split


class SilverLabelReuseTests(unittest.TestCase):
    def test_reuse_is_allowed_only_inside_the_assigned_split(self):
        assigned = {}
        self.assertTrue(_available_in_split("doc-a", "dev", assigned))
        assigned["doc-a"] = "dev"
        self.assertTrue(_available_in_split("doc-a", "dev", assigned))
        self.assertFalse(_available_in_split("doc-a", "held_out", assigned))


if __name__ == "__main__":
    unittest.main()
