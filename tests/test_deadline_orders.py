"""Post-study, language-free analysis of where an origin appears in a list.

Enumerate every edit list up to length three, over four distinguishable clocks.
This never imports the independent cases or estimates a population frequency.
"""
from collections import Counter
from itertools import permutations, product
import unittest

from deadline_revisions import terminal


def enumerate_orders():
    # Reference: paths are all ordered selections of non-repeating clocks.
    # Convert each path to a multiset of edges, keeping the origin explicit.
    clocks = range(4)
    edges = list(product(clocks, repeat=2))
    results = {}
    for count in (1, 2, 3):
        valid = {(path[0], tuple(sorted(zip(path, path[1:])))): path[-1]
                 for path in permutations(clocks, count + 1)}
        totals = Counter()
        for original, changes in product(clocks, product(edges, repeat=count)):
            truth = valid.get((original, tuple(sorted(changes))))
            origin = (None, original)
            first = terminal((origin, *changes), ordered=True)
            for at in range(count + 1):
                sequence = (*changes[:at], origin, *changes[at:])
                totals["inputs"] += 1
                totals["decidable"] += truth is not None
                if terminal(sequence, ordered=False) != truth:
                    raise ValueError("chain disagreed with finite path reference")
                for arm, value in (("sequential", terminal(sequence, ordered=True)), ("origin_first", first)):
                    if value is not None:
                        if value != truth:
                            raise ValueError("ordered method inferred an incorrect terminal")
                        totals[arm] += 1
        results[count] = dict(totals)
    return results


class FiniteOrderTests(unittest.TestCase):
    def test_all_origin_positions(self):
        counts = enumerate_orders()
        for n, cases, paths in ((1, 128, 12), (2, 3072, 24), (3, 65536, 24)):
            # Each valid path has (n + 1)! renderings. Preserving edit order
            # leaves n + 1 placements, of which only one starts at the origin.
            self.assertEqual(counts[n], dict(inputs=cases, sequential=paths,
                                             origin_first=paths * (n+1),
                                             decidable=paths * {1: 2, 2: 6, 3: 24}[n]))


if __name__ == "__main__":
    print(enumerate_orders())
