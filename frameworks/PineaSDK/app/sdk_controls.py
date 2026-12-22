"""Small, verifiable actions for the foreground UI thread.

The caller owns the foreground and cancels on physical input. No global touch
injection, device opens, frame capture, timers or implicit app switching here.
"""


def _available(page):
    if (
        getattr(page, "name", None) != "settings"
        or not page.handle
        or page.screen is None
        or page.result
        or page.press is not None
    ):
        raise RuntimeError("设置页未就绪或正在触摸")


def _read_level(page):
    _available(page)
    value = page._display_level
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise RuntimeError("显示页未返回亮度")
    level = int(value)
    if not 0 <= level <= 100:
        raise RuntimeError("显示页亮度超出范围")
    return level


def _tap(page, x, y):
    # Use the normal in-process touch recognizer, including the release. The
    # Rust page decides what was hit and sends its normal hardware request.
    page.touch(x, y, True)
    page.touch(x, y, False)


def enter_display(page):
    """Enter Display on a newly opened settings page. Return its initial %."""
    _available(page)
    if page._display_level is None:
        _tap(page, 505, 122)
    level = _read_level(page)
    from pathlib import Path

    pwm = Path("/sys/class/pwm/pwmchip0/pwm3")
    if (
        type(page.screen).__module__.startswith("maix")
        or Path(__file__).resolve().is_relative_to("/opt/pineacam")
    ) and pwm.is_dir():
        if (pwm / "enable").read_text().strip() == "1" and int(
            (pwm / "period").read_text()
        ) == 100000:
            real = (int((pwm / "duty_cycle").read_text()) + 475) // 950
            if 10 <= real <= 100 and level != real:
                page._display_level = str(real)
                page.event(5, data=b"brightness\n" + str(real).encode())
                level = _read_level(page)
    return level


def set_brightness(page, percent=70):
    """Use the Display slider, then verify both the page and hardware reading."""
    if type(percent) is not int or not 10 <= percent <= 100:
        raise ValueError("亮度应为 10 到 100 的整数")
    _read_level(page)  # Never interpret a slider coordinate on another page.
    # Invert Settings::tap's integer rounding over the 544 px track.
    x = 48 + ((percent - 10) * 544 + 45) // 90
    _tap(page, x, 207)
    return verify_brightness(page, percent)


def verify_brightness(page, percent):
    """Read back a requested level. Never rewrite an already satisfied goal."""
    _available(page)
    if type(percent) is not int or not 10 <= percent <= 100:
        raise ValueError("亮度应为 10 到 100 的整数")
    # The Maix display wrapper can report its previous integer after a write.
    # On this board verify the actual PWM duty independently before reconciling
    # the display page. Never issue a second slider event to fix a stale read.
    from pathlib import Path

    pwm = Path("/sys/class/pwm/pwmchip0/pwm3")
    if (
        type(page.screen).__module__.startswith("maix")
        or Path(__file__).resolve().is_relative_to("/opt/pineacam")
    ) and pwm.is_dir():
        import time

        for attempt in range(6):
            if (
                (pwm / "enable").read_text().strip() == "1"
                and int((pwm / "period").read_text()) == 100000
                and abs(int((pwm / "duty_cycle").read_text()) - 950 * percent) <= 1
            ):
                if page._display_level != str(percent):
                    page._display_level = str(percent)
                    page.event(5, data=b"brightness\n" + str(percent).encode())
                return _read_level(page)
            time.sleep(0.012)
        raise RuntimeError("背光硬件读数不符")
    confirmed = _read_level(page)
    try:
        measured = round(page.screen.get_backlight())
    except (AttributeError, TypeError, ValueError, OverflowError, OSError, RuntimeError) as error:
        raise RuntimeError("无法读回屏幕亮度") from error
    if measured != percent or confirmed != percent:
        raise RuntimeError("实际亮度与设置目标不符")
    return measured


def pet_ready(host):
    """Return False during a transition or while another component owns input."""
    pet = getattr(host, "buddy", None)
    ui = getattr(host, "ui", None)
    if (
        not pet
        or not ui
        or not getattr(ui, "banner", None)
        or getattr(host, "home_image", None) is None
    ):
        return False
    if any(
        getattr(host, k, None)
        for k in (
            "current",
            "ending",
            "error",
            "confirm",
            "pressed",
            "drag",
            "pull",
            "rising",
            "wait_lift",
            "queued",
        )
    ):
        return False
    if (
        ui.settings
        or not host.companion_allowed()
        or getattr(getattr(host, "controls", None), "busy", False)
        or getattr(getattr(host, "overlay", None), "busy", False)
    ):
        return False
    return not (pet.opened or pet.sheet or pet.contact is not None or pet.lens_request)


def pat_pet(host):
    """Deliver a short tap to the visible home pet and check the reaction."""
    if not pet_ready(host):
        raise RuntimeError("请等桌面宠物就绪后再试")
    from buddy_ui import hit

    pet = host.buddy
    x, y = 285, 62
    if hit(x, y, False) != "hello":
        raise RuntimeError("宠物触摸位置已改变")
    start = pet.clock()
    previous = pet.pat_until, pet.pat_index, pet.jump
    if not pet.intercept(x, y, True):
        raise RuntimeError("宠物未收到触摸")
    # Refuse to turn a delayed press into a long-press camera/overlay request.
    try:
        if not pet.contact or pet.contact[0] not in ("hello", "pat") or pet.clock() - start >= 0.5:
            raise RuntimeError("宠物触摸已取消")
        accepted = pet.intercept(x, y, False)
    finally:
        pet.contact = None
    if (
        not accepted
        or pet.lens_request
        or pet.opened
        or pet.pat_until <= start
        or not pet.message
        or previous == (pet.pat_until, pet.pat_index, pet.jump)
    ):
        raise RuntimeError("没有检测到宠物回应")
    host.companion_tick()
    return True
