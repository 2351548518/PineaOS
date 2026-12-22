"""Local preview on MaixCAM2. No physical output without a separate foreground action."""
from pinea_vision import VisionAdapter
from pathlib import Path
from itertools import islice
import time

ID="usb_hand_ctrl"

def box(o):
    return f"{int(o.x)} {int(o.y)} {int(o.w)} {int(o.h)} {round(100*o.score)} {int(o.class_id)}"

class SensorAdapter(VisionAdapter):
    def __init__(self):
        super().__init__()
        self.out=None
        self.until=0.
        self.half=False
        self.started=0.
        self.missing=0

    def _stop(self):
        item,self.out=self.out,None
        if item is not None:
            try:item.close()
            except Exception:pass
        self.until=0.

    def close(self):
        self._stop()
        super().close()

    def request(self,key,value):
        if key=="model" and value==ID:
            self.close()
            self.error=None
            self.missing=0
            self.half=False
            try:
                from maix import nn, camera,image
                self._image=image
                self._setup(nn)
                model=self._detector
                w,h=(640,480) if ID=="usb_hand_ctrl" else (model.input_width(),model.input_height())
                self._camera=camera.Camera(w,h,model.input_format())
                if ID.startswith("usb_"):self._camera.hmirror(1)
                return "vision","ready"
            except Exception as exc:
                self._diagnose(exc)
                self.close()
                return "vision","error"
        if key=="freeze":
            self._stop()
            return super().request(key,value)
        if key=="control":
            if value=="off":
                self._stop()
                return "control","disabled"
            if self._camera is None or (self._paused and value!="clear"):return "control","blocked"
            try:return "control",self._control(value)
            except Exception:
                self._stop()
                return "control","storage" if ID=="face_recognizer" else "blocked"

    def read(self):
        if self._paused or self._camera is None:return None
        if self.out is not None and time.monotonic()>=self.until:self._stop()
        try:
            before=time.monotonic()
            self._frame=None
            pic=self._camera.read(block_ms=420)
            if pic is None:
                self._stop()
                self.missing+=1
                if self.missing>2:raise RuntimeError
                return None
            self.missing=0
            objs,line,detail=self._process(pic)
            elapsed=round((time.monotonic()-before)*1000)
            self._frame=pic
            state="on" if self.out is not None else "off"
            fields=[f"{pic.width()} {pic.height()} {elapsed}",f"{len(objs)}|{line}|{detail}|{state}"]
            fields.extend(box(o) for o in objs[:10])
            return "frame","\n".join(fields)
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision","error"

    def _dispatch(self,*args):
        if self.out is not None:
            if time.monotonic()>=self.until:self._stop()
            else:
                try:self.out.update(*args)
                except Exception:self._stop()

    def _setup(self,nn):
        self._detector=nn.HandLandmarks(model="/root/models/hand_landmarks.mud")
        self.pressed=False
        self.smooth=None

    def _control(self,value):
        if self.out is not None:return "blocked"
        if value in ("full","half"):
            self.half=value=="half"
            self.smooth=None
            return value
        if value!="on":return "blocked"
        self.out=Controller()
        self.until=time.monotonic()+120
        self.pressed=False
        return "enabled"

    def _process(self,pic):
        hands=self._detector.detect(pic,conf_th=.7,iou_th=.45,conf_th2=.8,landmarks_rel=False)
        hand=max(hands,key=lambda o:o.w*o.h,default=None)
        if hand is None or len(hand.points)<47:
            self._dispatch(None)
            self.smooth=None
            self.pressed=False
            return [],"请伸出食指","掌心朝向镜头"
        pts=hand.points
        # Input coordinates include the first eight palm-box values.
        x,y=pts[32],pts[33]
        if min(x,y,pts[44],pts[45],pts[20],pts[21])<0 or x>=640 or y>=480:
            self._dispatch(None); self.pressed=False; self.smooth=None
            return [],"手部不完整","请靠近取景中心"
        gap=(pts[44]-pts[20])**2+(pts[45]-pts[21])**2
        self.pressed=gap<(40 if self.pressed else 30)**2
        a,b=max(0,min(1,(x-64)/512)),max(0,min(1,(y-48)/336))
        if self.half:a=.5+.5*a
        if self.smooth is not None:
            a=.7*a+.3*self.smooth[0];b=.7*b+.3*self.smooth[1]
        self.smooth=(a,b)
        u,v=round(a*32767),round(b*32767)
        self._dispatch([int(self.pressed),u&255,u>>8,v&255,v>>8,0])
        self._detector.draw_hand(pic,hand.class_id,pts,2,4,box=False)
        return [hand],"捏合按下" if self.pressed else "移动光标",f"X {a:.0%}   Y {b:.0%}"

class Controller:
    def __init__(self):
        from maix import hid
        self.pad=ID=="usb_hand_ctrl"
        kind=hid.DeviceType.DEVICE_TOUCHPAD if self.pad else hid.DeviceType.DEVICE_KEYBOARD
        self.device=hid.Hid(kind)
        self.last=None

    def update(self,report):
        if report is None:
            if not self.last:return
            report=[0,*self.last[1:5],0] if self.pad else [0]*8
        if report==self.last:return
        self.last=list(report)
        status=self.device.write(report)
        if status is not None and int(status)<0:raise OSError

    def close(self):
        if self.device is None:return
        try:self.update(None)
        finally:
            d,self.device=self.device,None
            if hasattr(d,"close"):d.close()
