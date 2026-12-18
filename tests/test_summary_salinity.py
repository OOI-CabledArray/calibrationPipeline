"""bottle salinity from a discrete summary."""
import numpy as np
import pandas as pd
import pytest

from rca_sal import discrete
from rca_sal.pipeline import SALINITY_BOTTLE_SOURCES, salinity_bottle_roles

OK, BAD, MISSING = "*0000000000000100", "*0000000000001000", -9999999
SINGLE, DUPLICATE, TRIPLICATE = "*0000000000000100", "*0000000000001000", "*0000000000010000"   # replicate flag bits 2, 3, 4


def _row(niskin, sal, flag=OK, rep=SINGLE, nisk=OK, cast="CTD-001"):
    return {"Cast": cast, "Niskin/Bottle Position": niskin, "Niskin Flag": nisk, "CTD Depth [m]": 10.0 * niskin,
            "Discrete Salinity [psu]": sal, "Discrete Salinity Flag": flag, "Discrete Salinity Replicate Flag": rep}


def _read(tmp_path, rows, cast="CTD-001"):
    f = tmp_path / "s.csv"
    pd.DataFrame(rows).to_csv(f, index=False)
    return discrete.read_summary_salinity(f, cast, "No problems noted", "Acceptable")


def test_replicates_are_averaged_and_bad_ones_left_out(tmp_path):
    samples, autosal = _read(tmp_path, [_row(1, 33.0, rep=TRIPLICATE), _row(1, 33.2, rep=TRIPLICATE), _row(1, 35.0, flag=BAD, rep=TRIPLICATE),
                                        _row(2, 34.0), _row(3, MISSING), _row(4, 31.0, cast="CTD-002")])
    s, a = samples.set_index("niskin"), autosal.set_index("bottle_id")
    assert s.index.tolist() == [1, 2]
    assert a.loc["1", "salinity"] == pytest.approx(33.1) and a.loc["2", "salinity"] == pytest.approx(34.0)
    assert (s["salinity_flag"] == "Acceptable").all() and (s["niskin_flag"] == "No problems noted").all()
    # replicate flag counts, does not judge
    assert s.loc[1, "replicate_flag"] == "triplicate samples from one Niskin" and s.loc[2, "replicate_flag"] == "single sample"
    assert s.loc[1, "sample_id"] == "CTD-001 Niskin 1" and s.loc[1, "target_depth_m"] == pytest.approx(10.0)
    assert np.isnan(a.loc["1", "ratio_2rt"]) and not a["is_standard_check"].any()


def test_replicate_flag_does_not_exclude_a_replicate(tmp_path):
    _, autosal = _read(tmp_path, [_row(1, 33.0, rep=DUPLICATE), _row(1, 33.4, rep=DUPLICATE)])
    assert autosal.set_index("bottle_id").loc["1", "salinity"] == pytest.approx(33.2)


def test_flagged_bottles_keep_their_value_with_a_flag_the_check_excludes(tmp_path):
    samples, autosal = _read(tmp_path, [_row(1, 33.0, flag=BAD), _row(2, 34.0, nisk=BAD), _row(3, 35.0, flag=np.nan)])
    s = samples.set_index("niskin")
    assert s.loc[1, "salinity_flag"] == "not acceptable" and s.loc[2, "niskin_flag"] == "not acceptable"
    assert pd.isna(s.loc[3, "salinity_flag"])                      # absent flag keeps the bottle
    assert autosal.set_index("bottle_id").loc["1", "salinity"] == pytest.approx(33.0)


def test_unknown_cast_is_an_error(tmp_path):
    with pytest.raises(ValueError):
        _read(tmp_path, [_row(1, 33.0)], cast="CTD-009")


def test_bottle_source_is_the_workbooks_unless_only_the_summary_is_configured():
    workbooks, summary = SALINITY_BOTTLE_SOURCES
    assert salinity_bottle_roles({"autosal_xlsx": "a", "cast_log_xlsm": "b", "discrete_summary_csv": "c"}) == workbooks
    assert salinity_bottle_roles({"discrete_summary_csv": "c"}) == summary
    assert salinity_bottle_roles({"autosal_xlsx": "a", "discrete_summary_csv": "c"}) == workbooks     # half a workbook set is reported missing
    assert salinity_bottle_roles({}) == workbooks


def test_a_cast_label_over_two_ctd_files_keeps_the_rows_of_the_named_file(tmp_path):
    rows = [{**_row(1, 33.0), "CTD File": "S_CTD-006"}, {**_row(2, 33.5), "CTD File": "S_CTD-006"}, {**_row(11, 32.0), "CTD File": "S_CTD-006a"}]
    f = tmp_path / "s.csv"
    pd.DataFrame(rows).to_csv(f, index=False)
    samples, _ = discrete.read_summary_salinity(f, "CTD-001", "No problems noted", "Acceptable", ctd_file="S_CTD-006")
    assert samples["niskin"].tolist() == [1, 2]
    both, _ = discrete.read_summary_salinity(f, "CTD-001", "No problems noted", "Acceptable", ctd_file="other_name")      # no row has it: no filter
    assert both["niskin"].tolist() == [1, 2, 11]
    assert discrete.read_summary_salinity(f, "CTD-001", "No problems noted", "Acceptable")[0]["niskin"].tolist() == [1, 2, 11]
