"""Local preview on MaixCAM2. No physical output without a separate foreground action."""
from pinea_vision import VisionAdapter
from pathlib import Path
from itertools import islice
import time

ID="usb_pose_mario"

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
        self._detector=nn.YOLO11(model="/root/models/yolo11n_pose.mud",dual_buff=True)
        self.baseline=None
        self.jumping=False

    def _control(self,value):
        if value!="on" or self.out is not None:return "blocked"
        self.out=Controller()
        self.until=time.monotonic()+120
        self.baseline=None
        return "enabled"

    def _keys(self,p,h):
        if len(p)<26 or min(*p[10:14],*p[22:26])<0:return None
        span=abs(p[10]-p[12])
        if span<20:return None
        center=(p[11]+p[13]+p[23]+p[25])/(4*h)
        lean=(p[10]+p[12]-p[22]-p[24])/(2*span)
        if self.baseline is None:
            self.baseline=center
            self.jumping=False
        keys=[]
        if lean>.15:keys.append((79,"右"))
        elif lean<-.15:keys.append((80,"左"))
        rise=self.baseline-center
        if center>.7:
            keys.append((81,"蹲"));self.jumping=False
        elif rise>(.024 if self.jumping else .055):
            self.jumping=True
            keys.append((22,"跳"))
        else:
            self.jumping=False
            self.baseline=.94*self.baseline+.06*center
        if 0<=p[19]<p[11] or 0<=p[21]<p[13]:keys.append((29,"举手"))
        return keys

    def _process(self,pic):
        det=self._detector
        hits=det.detect(pic,conf_th=.5,iou_th=.45,keypoint_th=.5)
        obj=max(hits,key=lambda o:o.w*o.h,default=None)
        keys=self._keys(obj.points,pic.height()) if obj is not None else None
        if keys is None:
            self._dispatch(None)
            self.baseline=None
            return [],"等待站定","请露出肩膀与髋部"
        codes=[k for k,_ in keys]
        self._dispatch([0,0]+codes+[0]*(6-len(codes)))
        det.draw_pose(pic,obj.points,4,self._image.COLOR_GREEN)
        return [obj]," · ".join(k for _,k in keys) or "站立","←  →  ↓  S  Z"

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
