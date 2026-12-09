"""A drawing is wrong when something is written on cells that belong to
something else: a loop on another edge's lane, a label on another edge's
line, an arrival on another edge's slot."""
from __future__ import annotations

import termaid.routing.router as router
from termaid import render


class TestOneCountOfSideEnds:
    def test_a_labelled_fan_in_is_laid_out_and_routed_once(self, monkeypatch):
        calls: list[int] = []
        route = router.route_edges

        def counted(*args, **kwargs):
            calls.append(1)
            return route(*args, **kwargs)

        monkeypatch.setattr(router, "route_edges", counted)
        out = render("graph LR\nA-->|yes|C\nB-->|no|C")
        assert len(calls) == 1, out
        assert out.count("►") == 2, out
