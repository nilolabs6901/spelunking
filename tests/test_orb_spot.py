"""Where the orb sits, and where the text field goes around it."""

from PySide6.QtCore import QPoint, QRect, QSize

from spelunking.ui.bar import ORB_LIFT, bar_position
from spelunking.ui.orb import ORB_BOX
from spelunking.ui.orb_spot import (
    bar_near_orb,
    clamp_spot,
    forget_spot,
    home_spot,
    saved_spot,
    read_spots,
    screen_key,
    spot_from,
    spot_of,
    write_spots,
)

SCREEN = QRect(0, 25, 1920, 1055)      # below a 25 px menu bar
BAR = QSize(600, 56)


def test_home_is_where_the_orb_has_always_been():
    assert home_spot(SCREEN) == QPoint((1920 - ORB_BOX) // 2, 25 + 1055 - 104 - ORB_BOX)


def test_the_orb_stays_wholly_on_the_screen():
    assert clamp_spot(QPoint(-50, -50), SCREEN) == QPoint(0, 25)
    assert clamp_spot(QPoint(5000, 5000), SCREEN) == QPoint(1920 - ORB_BOX, 25 + 1055 - ORB_BOX)
    assert clamp_spot(QPoint(300, 400), SCREEN) == QPoint(300, 400)


def test_a_spot_is_kept_as_a_share_of_the_screen_so_it_survives_a_new_resolution():
    share = spot_of(QPoint(1920 - ORB_BOX, 25), SCREEN)          # top right corner
    assert share == (1.0, 0.0)
    smaller = QRect(0, 25, 1440, 875)
    assert spot_from(share, smaller) == QPoint(1440 - ORB_BOX, 25)
    middle = spot_of(QPoint((1920 - ORB_BOX) // 2, 25 + (1055 - ORB_BOX) // 2), SCREEN)
    assert spot_from(middle, smaller) == QPoint((1440 - ORB_BOX) // 2, 25 + (875 - ORB_BOX) // 2)


def test_spots_are_written_and_read_per_screen_and_junk_is_ignored():
    text = write_spots({"Built-in 1512x949": (0.25, 1.0), "LG 2560x1415": (1.0, 0.5)})
    assert read_spots(text) == {"Built-in 1512x949": (0.25, 1.0), "LG 2560x1415": (1.0, 0.5)}
    assert read_spots("") == {}
    assert read_spots("nonsense;a=b,c;x=2,0.5;ok=0.5,0.5") == {"ok": (0.5, 0.5)}


def test_a_screen_key_holds_no_characters_that_would_break_the_list():
    key = screen_key("Odd;Name=Display", QRect(0, 0, 1512, 949))
    assert ";" not in key and "=" not in key and key.endswith("1512x949")


def test_with_the_orb_at_home_the_field_sits_where_it_always_has():
    orb = QRect(home_spot(SCREEN), QSize(ORB_BOX, ORB_BOX))
    assert bar_near_orb(SCREEN, BAR, orb) == bar_position(SCREEN, BAR, lift=ORB_LIFT)


def test_the_field_follows_the_orb_and_stays_on_the_screen():
    orb = QRect(QPoint(0, 600), QSize(ORB_BOX, ORB_BOX))               # far left
    spot = bar_near_orb(SCREEN, BAR, orb)
    assert spot.x() == 0 and spot.y() + BAR.height() == orb.y() + ORB_BOX - ORB_LIFT
    orb = QRect(QPoint(1000, 600), QSize(ORB_BOX, ORB_BOX))            # middle: centred over the ball
    assert bar_near_orb(SCREEN, BAR, orb).x() == 1000 + ORB_BOX // 2 - BAR.width() // 2


def test_with_the_orb_at_the_top_the_field_opens_below_it():
    orb = QRect(QPoint(800, 25), QSize(ORB_BOX, ORB_BOX))
    spot = bar_near_orb(SCREEN, BAR, orb)
    assert spot.y() == orb.y() + ORB_LIFT                               # the same overlap, mirrored
    assert spot.y() > orb.y()


FULL = QRect(0, 0, 1920, 1080)


def test_a_spot_survives_a_dock_that_changes_size():
    spots = read_spots("HP 24 1920x986=0.1,0.1;LG 2560x1415=0.4,0.4;HP 24 1920x989=0.9556,0.9988")
    assert saved_spot(spots, "HP 24", FULL) == (0.9556, 0.9988)       # the newest of the old ones
    assert saved_spot(spots, "LG", QRect(0, 0, 2560, 1440)) == (0.4, 0.4)
    assert saved_spot(spots, "HP 24", QRect(0, 0, 1280, 720)) is None
    assert saved_spot(spots, "Other", FULL) is None
    spots[screen_key("HP 24", FULL)] = (0.5, 0.5)
    assert saved_spot(spots, "HP 24", FULL) == (0.5, 0.5)


def test_saving_or_forgetting_a_spot_clears_the_old_ones_of_that_screen():
    spots = read_spots("HP 24 1920x986=0.1,0.1;LG 2560x1415=0.4,0.4;HP 24 1920x989=0.9,0.9;HP 24 1920x1080=0.5,0.5")
    assert forget_spot(spots, "HP 24", FULL) == {"LG 2560x1415": (0.4, 0.4)}
