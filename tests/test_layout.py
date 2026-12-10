from meeting_assistant.layout import compute_layout, geometry_on_screen, lit_bars


def test_narrow_default():
    l = compute_layout(360, 520)
    assert l.mode == "narrow" and l.scale == 1.0 and l.left_width == 0


def test_wide_mode_threshold():
    assert compute_layout(619, 400).mode == "narrow"
    assert compute_layout(700, 560).mode == "wide"  # 700 >= 1.25*560
    assert compute_layout(700, 600).mode == "narrow"  # too tall for wide


def test_wide_splits_columns():
    l = compute_layout(1000, 600)
    assert l.left_width == 400 and l.rec_width == 600 and l.rec_height == 600


def test_scale_grows_and_clamps():
    assert 1.0 < compute_layout(600, 900).scale <= 2.5
    assert compute_layout(4000, 3000).scale == 2.5


def test_layout_tiny_sizes():
    for w, h in [(0, 0), (1, 1), (100, 50)]:
        assert compute_layout(w, h).scale == 1.0


def test_lit_bars_clamps():
    assert lit_bars(0) == 0 and lit_bars(0.25) == 16 and lit_bars(5) == 16
    assert lit_bars(-1) == 0 and lit_bars(float("nan")) == 0
    assert lit_bars(0.125) == 8


def test_offscreen_geometry_rejected():
    assert geometry_on_screen("400x600+100+100", 1920, 1080)
    assert not geometry_on_screen("400x600+2500+100", 1920, 1080)  # 2nd monitor gone
    assert not geometry_on_screen("400x600+-900+100", 1920, 1080)
    assert not geometry_on_screen("garbage", 1920, 1080)


def test_geometry_on_second_monitor_accepted():
    # virtual desktop: primary 1920x1080 at 0,0 plus a monitor to the left and right
    assert geometry_on_screen("400x600+2500+100", 3840, 1080, origin=(0, 0))
    assert geometry_on_screen("400x600+-1500+0", 5760, 1080, origin=(-1920, 0))
    assert not geometry_on_screen("400x600+-1500+0", 1920, 1080)


def test_damaged_geometry_rejected_without_crash():
    for bad in (123, "400x600--5+0", "x", None, "400x600+10"):
        assert not geometry_on_screen(bad, 1920, 1080)


def test_title_bar_must_be_on_screen():
    assert not geometry_on_screen("400x600+100+-540", 1920, 1080)
    assert not geometry_on_screen("400x600+100+1060", 1920, 1080)
