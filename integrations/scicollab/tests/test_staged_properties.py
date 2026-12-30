"""Exercise the local research response validator without a worker or model."""

import unittest

from hypothesis import example, given, settings, strategies as st

from integrations.scicollab.capabilities.outline import OutlineValidation
from integrations.scicollab.capabilities.staged_outline import (
    RESEARCH_31_SCHEMA,
    RESEARCH_ID,
    RESEARCH_SCHEMA,
    validate_reply,
)
from integrations.scicollab.tests.test_staged_outline import research


class SearchProperties(unittest.TestCase):
    @settings(print_blob=True)
    @given(
        path=st.sampled_from([
            "query_a", "query_b", "query_c", "first.query", "second.query",
            "first.topic", "second.topic",
        ]),
        term=st.sampled_from([
            "2MASS", "2MRS", "2dF", "2dFGRS", "6dF", "6dFGS", "4MOST",
            "21 cm neutral hydrogen", "H I 21 cm", "21-cm emission",
        ]),
        separator=st.sampled_from([" ", "\n", "\t", "  ", " sample "]),
        number=st.integers(1, 99999),
        suffix=st.sampled_from([" sources", ") sources", ". Sources", ".5 m/s", " km/s"]),
    )
    @example(path="query_a", term="2MASS", separator="\n", number=999, suffix=") sources")
    def test_term_cannot_hide_following_number(self, path, term, separator, number, suffix):
        for schema in (RESEARCH_SCHEMA, RESEARCH_31_SCHEMA):
            reply = research()
            v31 = schema is RESEARCH_31_SCHEMA
            if v31:
                del reply["overview"]

            def validate():
                return validate_reply(
                    RESEARCH_ID, reply, schema, set(), cutoff="2026-10",
                    repairs=[] if v31 else None,
                )

            parent, _, field = path.rpartition(".")
            target = reply[parent] if parent else reply
            target[field] = term
            self.assertEqual(validate(), reply)
            target[field] = f"{term}{separator}{number}{suffix}"
            with self.assertRaises(OutlineValidation) as caught:
                validate()
            self.assertEqual(tuple(caught.exception.details), (path, "unexpected_number"))
