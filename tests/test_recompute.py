"""recompute.py must reproduce results/benchmark.json from the committed
public replay plus the HumAID labels (needs data/ from scripts/get_data.py)."""

import json
from pathlib import Path

import pytest

from scripts.recompute import DATA_PATH, MissingLabelsError, _same, recompute

ROOT = Path(__file__).resolve().parent.parent
BENCHMARK_PATH = ROOT / "results" / "benchmark.json"


def test_missing_labels_gives_instruction(tmp_path):
    with pytest.raises(MissingLabelsError) as exc:
        recompute(data_path=tmp_path / "missing.json")
    assert "scripts/get_data.py" in str(exc.value)


@pytest.mark.skipif(
    not DATA_PATH.exists(),
    reason="needs data/kerala_floods_2018/test.json (run python scripts/get_data.py)",
)
def test_recompute_matches_benchmark():
    result = recompute()
    bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    arm = bench["arms"]["A"]
    for key, expected in arm.items():
        if key == "reviewer":
            for sub, sub_expected in expected.items():
                assert _same(result["metrics"]["reviewer"][sub], sub_expected), f"reviewer.{sub}"
        else:
            assert _same(result["metrics"][key], expected), key
    comps = bench["comparisons"]
    spec = comps["arm_a_board_p1_specific"]
    for key in ("count", "total", "cards_specific", "cards_total"):
        assert result["specific"][key] == spec[key], f"specific.{key}"
    assert result["missed"] == comps["arm_a_missed_board_p1"]["count"]
    assert result["joined"] == arm["n"]
