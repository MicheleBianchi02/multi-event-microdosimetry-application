"""
The running window's histogram (MCA), drawn like the live ramp CDS
histogram: bars of 2^b LSB (a selectable bin width) over the occupied
span of the model's full-resolution histogram, capped in number, on a
pyqtgraph BarGraphItem.

The model keeps accumulating one bin per ADC count: a measurement holds
10^6..10^7 points, so the histogram cannot be recomputed from the raw
series on every dashboard refresh the way the CDS tab does — only the
display is grouped, and the choice of bin width never costs data.
"""

import os
import sys

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_app = QApplication.instance() or QApplication([])

import pyqtgraph as pg  # noqa: E402

from models.data_model import DataModel  # noqa: E402
from models.session_model import SessionModel  # noqa: E402
from views.running_window import (  # noqa: E402
    MCA_HIST_MAX_BARS,
    RunningWindow,
    _mca_hist_bars,
)


# ------------------------------------------------------- pure grouping

def test_one_bar_per_lsb_over_the_occupied_span():
    bar = np.zeros(64, dtype=int)
    bar[3] = 1
    bar[7] = 2
    start, counts, group = _mca_hist_bars(bar)
    assert (start, group) == (3, 1)
    # empty levels inside the span keep their zero-height bar
    assert counts.tolist() == [1, 0, 0, 0, 2]


def test_grouping_is_a_power_of_two_lsb_aligned_to_the_lsb_grid():
    bar = np.zeros(64, dtype=int)
    bar[:17] = 1
    start, counts, group = _mca_hist_bars(bar, group_lsb=4)
    assert (start, group) == (0, 4)
    assert counts.tolist() == [4, 4, 4, 4, 1]        # last group partial

    # the first occupied bin not on a group boundary: the bar still starts
    # on the multiple of the group
    bar = np.zeros(64, dtype=int)
    bar[5] = 3
    bar[6] = 3
    start, counts, group = _mca_hist_bars(bar, group_lsb=4)
    assert (start, counts.tolist(), group) == (4, [6], 4)

    # a width that is not a power of two rounds up (the alignment holds)
    assert _mca_hist_bars(bar, group_lsb=3)[2] == 4


def test_wide_spectrum_is_grouped_further_up_to_the_cap():
    bar = np.zeros(40_000, dtype=int)
    bar[0] = 1
    bar[20_000] = 1
    start, counts, group = _mca_hist_bars(bar, max_bars=8192)
    assert group == 4                              # 20001 LSB / 8192 -> 2^2
    assert (start, counts.size) == (0, 5001)       # ceil(20001 / 4)
    assert counts.sum() == 2 and counts[0] == 1 and counts[-1] == 1

    # the requested width wins when it is already coarse enough
    start, counts, group = _mca_hist_bars(bar, group_lsb=64, max_bars=8192)
    assert group == 64 and counts.size == 313

    # a spectrum wider than the cap at the requested width
    bar = np.ones(1 << 16, dtype=int)
    start, counts, group = _mca_hist_bars(bar, group_lsb=2)
    assert group == 8 and counts.size == 8192      # 2^16 LSB / 8192 -> 2^3
    assert counts.sum() == 1 << 16                 # nothing is lost


def test_default_cap_is_the_cds_histogram_cap():
    assert MCA_HIST_MAX_BARS == 8192


def test_empty_histogram_and_partial_tail():
    empty = np.zeros(0, dtype=np.int64)
    assert _mca_hist_bars(np.zeros(1024, dtype=int))[1].size == 0

    bar = np.zeros(10, dtype=int)                  # length not a multiple
    bar[9] = 1                                     # of the group
    start, counts, group = _mca_hist_bars(bar, group_lsb=4)
    assert (start, counts.tolist(), group) == (8, [1], 4)
    assert empty.dtype == counts.dtype


def test_grouping_conserves_every_count():
    rng = np.random.default_rng(3)
    bar = np.bincount(rng.integers(0, 2**20, 5000), minlength=2**20)
    for group_lsb in (1, 4, 128, 2**16):
        _start, counts, group = _mca_hist_bars(bar, group_lsb)
        assert counts.size <= 8192
        assert counts.sum() == 5000
        assert group >= group_lsb and group & (group - 1) == 0


# ------------------------------------------------------- the window

@pytest.fixture()
def bench():
    session = SessionModel()
    data = DataModel()
    data.configure_adc(20)                         # the NI USB-6451
    win = RunningWindow(session, data, simulate=True)
    session.adc_bits = 20                          # the selector follows this
    yield session, data, win
    win.close()


def ingest(data, values):
    """Feed ch1 differences through the classic pipeline (other channel
    absent)."""
    data.ingest_raw_batch(
        [((0, v), (2**20, 2**20)) for v in values],
        debug_mode=True,
        rois=None,
        sample_frequency=1.0,
        time_rois=[],
    )


def bars_of(item):
    opts = item.opts
    return opts["x0"], opts["x1"], opts["height"]


def assert_bars_match_histogram(item, histogram):
    """Every bar covers exactly its slice of the model's histogram."""
    x0, x1, height = bars_of(item)
    for a, b, h in zip(x0, x1, height):
        assert a == int(a) and b == int(b)
        assert h == histogram[int(a):int(b)].sum()
    assert height.sum() == histogram.sum()
    assert np.all(x1[:-1] == x0[1:])               # adjacent, no gaps


def test_mca_items_are_bar_graphs(bench):
    _session, _data, win = bench
    assert isinstance(win.mca_item_ch1, pg.BarGraphItem)
    assert isinstance(win.mca_item_ch2, pg.BarGraphItem)
    assert win.mca_item_ch1.name() == "CH 1"
    assert win.mca_item_ch2.name() == "CH 2"
    # no outline: a pen makes pyqtgraph draw the bars one at a time
    assert win.mca_item_ch1.opts["pen"] is None


def test_show_mc_draws_the_model_histogram(bench):
    _session, data, win = bench
    ingest(data, [5000, 5001, 5001])
    win.show_mc()
    assert_bars_match_histogram(win.mca_item_ch1, data.bar_data_ch1)
    x0, _x1, height = bars_of(win.mca_item_ch1)
    assert x0[0] == 5000 and height.tolist() == [1, 2]   # 1 LSB by default
    # the absent channel draws nothing
    assert bars_of(win.mca_item_ch2)[2].size == 0


def test_bin_width_rebins_the_display_only(bench):
    _session, data, win = bench
    ingest(data, range(4992, 5056))                # 64 consecutive LSB,
                                                 # on a 2^4 LSB boundary
    win.show_mc()
    fine = bars_of(win.mca_item_ch1)
    assert len(fine[2]) == 64
    before = data.bar_data_ch1.copy()

    win.mca_bin_combo.setCurrentIndex(win.mca_bin_combo.findData(4))   # 2^4 LSB
    assert win.mca_bin_combo.currentText() == "2^4 LSB"
    coarse = bars_of(win.mca_item_ch1)
    assert len(coarse[2]) == 4 and (coarse[1] - coarse[0]).tolist() == [16] * 4
    assert_bars_match_histogram(win.mca_item_ch1, data.bar_data_ch1)
    # the accumulated data and the model histogram are untouched
    assert np.array_equal(data.bar_data_ch1, before)
    assert data.ptr == 64


def test_wide_spectrum_reports_the_automatic_width(bench):
    _session, data, win = bench
    ingest(data, [100, 100] + list(range(30_000, 30_100)))
    win.show_mc()
    _x0, _x1, height = bars_of(win.mca_item_ch1)
    assert height.size <= MCA_HIST_MAX_BARS
    assert "auto 2^2 LSB" in win.mca_bin_info.text()  # 30000 LSB / 8192

    # coarse enough by request: no automatic grouping
    win.mca_bin_combo.setCurrentIndex(win.mca_bin_combo.findData(6))   # 2^6 LSB
    assert "auto" not in win.mca_bin_info.text()


def test_log_scale_takes_the_log_of_the_grouped_sum(bench):
    _session, data, win = bench
    ingest(data, [5000, 5000, 5000, 5001])
    win.mca_bin_combo.setCurrentIndex(win.mca_bin_combo.findData(1))   # 2^1 LSB
    win.show_plt_log_y.setChecked(True)
    try:
        win.show_mc()
        _x0, _x1, height = bars_of(win.mca_item_ch1)
        # the bar sums the two LSB levels first: log10(3 + 1), not a
        # sum of logs
        assert height.tolist() == [pytest.approx(np.log10(4))]
        assert win.plot_widget.getAxis("left").labelText == "Log10(Counts)"
    finally:
        win.show_plt_log_y.setChecked(False)


def test_units_scale_the_bar_edges_not_the_counts(bench):
    session, data, win = bench
    session.adc_input_range = (-5.0, 5.0)
    session.capacitance_pf_ch1 = 100.0
    ingest(data, range(5000, 5016))
    full = 2**20 - 1

    win.setting_tab.type_box.setCurrentText("Voltage")
    x0, x1, height = bars_of(win.mca_item_ch1)
    assert x0[0] == pytest.approx(5000 / full * 10.0)
    assert x1[-1] == pytest.approx(5016 / full * 10.0)
    assert height.tolist() == [1] * 16

    win.setting_tab.type_box.setCurrentText("Charge")
    x0, _x1, height = bars_of(win.mca_item_ch1)
    assert x0[0] == pytest.approx(5000 / full * 100.0 * 10.0)
    assert height.tolist() == [1] * 16

    win.setting_tab.type_box.setCurrentText("Channel")
    assert bars_of(win.mca_item_ch1)[0][0] == 5000


def test_selector_is_shown_with_the_histogram(bench):
    _session, _data, win = bench
    win.init_mc_chart()
    assert not win.mca_widget.isHidden()
    win.on_show_time()
    assert win.mca_widget.isHidden()
    win.on_show_hist()
    assert not win.mca_widget.isHidden()
    win.on_show_results_press()
    assert win.mca_widget.isHidden()


def test_selector_choices_follow_the_adc_depth():
    session = SessionModel()                       # 12 bit by default
    win = RunningWindow(session, DataModel(), simulate=True)
    combo = win.mca_bin_combo
    assert [combo.itemData(i) for i in range(combo.count())] == list(range(9))
    assert combo.currentData() == 0 and combo.currentText() == "2^0 LSB (1 LSB)"
    try:
        session.adc_bits = 20
        assert [combo.itemData(i) for i in range(combo.count())] == list(range(17))

        combo.setCurrentIndex(combo.findData(12))          # 2^12 LSB
        session.adc_bits = 12                              # no longer offered
        assert combo.currentData() == 8                    # falls back: coarsest
    finally:
        win.close()


def test_restart_empties_the_histogram(bench, monkeypatch):
    _session, data, win = bench
    ingest(data, [5000, 5001])
    win.show_mc()
    assert bars_of(win.mca_item_ch1)[2].size == 2

    monkeypatch.setattr(
        "views.running_window.QMessageBox.question",
        lambda *_a, **_k: QMessageBox.StandardButton.Yes,
    )
    win.on_restart_press()
    assert bars_of(win.mca_item_ch1)[2].size == 0
    assert bars_of(win.mca_item_ch2)[2].size == 0


def test_histogram_and_its_legend_sample_render(bench):
    """The bar items live in the plot and in its legend: paint both (an
    exception inside a paint method aborts a PyQt application)."""
    session, data, win = bench
    session.adc_input_range = (-5.0, 5.0)
    rng = np.random.default_rng(0)
    ingest(data, rng.normal(262_000, 4000, 200_000).astype(int))
    win.resize(1200, 800)
    win.show()
    try:
        win.show_mc()
        assert not win.plot_widget.grab().isNull()
        legend_items = [sample.item for sample, _label in win.legend.items]
        assert win.mca_item_ch1 in legend_items and win.mca_item_ch2 in legend_items

        # out of the histogram view the bars are hidden and leave the
        # legend (safeRemove keeps the item in the scene)
        win.on_show_time()
        assert not win.mca_item_ch1.isVisible()
        assert [s.item for s, _ in win.legend.items].count(win.mca_item_ch1) == 0
        win.on_show_hist()
        assert win.mca_item_ch1.isVisible()
        assert win.mca_item_ch1 in [s.item for s, _ in win.legend.items]
    finally:
        win.close()

