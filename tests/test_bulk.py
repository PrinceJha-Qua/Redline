"""Rows read out of a bz2 file in stretches are the rows of the file, each once."""
import bz2
import random

import pytest

from ingest import bulk


@pytest.mark.parametrize("size", [40_000, 170_000, 10_000_000])
def test_the_stretches_together_are_the_file(size):
    rng = random.Random(7)
    lines = [f'"{i}","2024-01-02 03:04:05+00","{rng.randbytes(rng.choice((5, 400, 9000))).hex()} say \\"hi\\"\nnext line"' for i in range(1, 900)]
    whole = "id,date_created,text\n" + "\n".join(lines) + "\n"
    file = bz2.compress(whole.encode(), 1)
    got = [row for start in range(0, len(file), size)
           for row in bulk.rows(bulk.stretch("", start, len(file), size, 200_000, lambda _, a, b: file[a:b + 1]))]
    assert got[0] == ["id", "date_created", "text"]
    assert [r[0] for r in got[1:]] == [str(i) for i in range(1, 900)]
    assert all(r[2].endswith('say "hi"\nnext line') for r in got[1:])
