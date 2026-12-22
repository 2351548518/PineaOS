"""Local preview on MaixCAM2. No physical output without a separate foreground action."""
from pinea_vision import VisionAdapter
from pathlib import Path
from itertools import islice
import time

ID="face_tracking"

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
        self._detector=nn.YOLO11(model="/root/models/yolo11s_face.mud",dual_buff=False)

    def _control(self,value):
        if value!="on" or self.out is not None:return "blocked"
        self.out=Gimbal()
        self.until=time.monotonic()+45
        return "enabled"

    def _process(self,pic):
        hits=list(islice(self._detector.detect(pic,conf_th=.4,iou_th=.45),16))
        if not hits:
            self._dispatch(None)
            return hits,"寻找目标","暂停移动"
        f=max(hits,key=lambda o:o.w*o.h)
        x=(f.x+f.w*.5)/pic.width()*2-1
        y=(f.y+f.h*.5)/pic.height()*2-1
        self._dispatch((x,y))
        desc="已居中" if max(abs(x),abs(y))<.08 else (
            ("向右" if x>0 else "向左") if abs(x)>abs(y) else ("向下" if y>0 else "向上"))
        return [f],desc,f"偏差 {x:+.2f}  {y:+.2f}"

class Gimbal:
    """MaixCAM2 B2/B3 PWM, bounded slew, dead band and stopping on loss."""
    def __init__(self):
        from maix import pinmap,pwm
        self.pinmap=pinmap
        self.channels=[]
        self.previous=[]
        self.center=[50.,80.]
        self.last=time.monotonic()
        self.stable=0
        self.prev_error=[0.,0.]
        pins=[]
        for pin in ("B2","B3"):
            f=next((v for v in pinmap.get_pin_functions(pin) if v.startswith("PWM") and v[3:].isdigit()),None)
            prior=pinmap.get_pin_function(pin)
            if not f or not prior or prior.startswith("PWM"):raise ValueError
            pins.append((pin,prior,f))
        try:
            for pin,prior,fn in pins:
                if int(pinmap.set_pin_function(pin,fn))!=0:raise OSError
                self.previous.append((pin,prior))
                self.channels.append(pwm.PWM(int(fn[3:]),50))
            self._drive()
            for channel in self.channels:channel.enable()
        except Exception:
            self.close()
            raise

    def _drive(self):
        self.channels[0].duty(2.5+.1*self.center[0])
        self.channels[1].duty(3.5+.06*self.center[1])

    def update(self,offset):
        now=time.monotonic()
        dt=min(.08,max(.005,now-self.last));self.last=now
        if offset is None:
            self.stable=0
            self.prev_error=[0.,0.]
            return
        self.stable+=1
        if self.stable<3:return
        for i,x in enumerate(offset):
            err=0. if abs(x)<.08 else x*(-10 if i==0 else 10)
            delta=.3*err+.0018*(err-self.prev_error[i])/dt
            self.prev_error[i]=err
            self.center[i]=min(95.,max(5.,self.center[i]+max(-dt*26,min(dt*26,delta))))
        self._drive()

    def close(self):
        for ch in self.channels:
            try:ch.disable()
            except Exception:pass
        self.channels.clear()
        for pin,fn in reversed(self.previous):
            try:self.pinmap.set_pin_function(pin,fn)
            except Exception:pass
        self.previous.clear()
