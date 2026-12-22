"""Maix camera leases, two-channel capture and bounded preview conversion."""

from pinea_hal import device


class CameraOwner:
    """Hold one aggregate lease until all camera channels have been closed."""

    _lease = None

    def _acquire(self, *, npu=True):
        if self._lease is not None:
            raise RuntimeError("Camera already held")
        self._lease = device.acquire("camera", "npu") if npu else device.acquire("camera")

    def _release(self):
        lease, self._lease = self._lease, None
        if lease is not None:
            device.release(lease)


def open_capture(camera, image, w, h, raw):
    primary = camera.Camera(w, h, image.Format.FMT_YVU420SP, fps=30, buff_num=3, raw=raw)
    try:
        sw, sh = primary.get_sensor_size()
        if w > sw or h > sh or (primary.width(), primary.height()) != (w, h):
            raise ValueError("Resolution not native")
        preview = primary.add_channel(512, 288, image.Format.FMT_RGB888)
        return primary, preview
    except BaseException:
        primary.close()
        raise


def rgb(frame, image, w, h, zoom=False):
    if frame is None or not (1 <= w <= 640 and 1 <= h <= 480):
        return None
    fmt = image.Format.FMT_RGB888
    if frame.format() != fmt:
        frame = frame.to_format(fmt)
    if (frame.width(), frame.height()) != (w, h):
        fit = image.Fit.FIT_COVER if zoom else image.Fit.FIT_FILL
        frame = frame.resize(w, h, fit)
    raw = frame.to_bytes()
    if len(raw) != w * h * 3:
        raise ValueError("Bad preview size")
    return w, h, raw if isinstance(raw, bytes) else bytes(raw)
