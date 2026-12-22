"""Local, single-frame MaixCAM2 bridge for PineaSDK's Rust vision viewer.

The Maix SDK retains all camera/NPU ownership. No frame files, model downloads,
or per-frame logging. The host must not cache the @camera bitmap.
"""
import math
import time
from itertools import islice

_MODELS={
    "depth":"depth_anything_v2_vits",
    "pose":"yolo11s_pose",
    "classify":"yolo11n_pose",
    "mask":"yolo11n_seg",
    "obb":"yolo11n_obb",
    "ocr":"pp_ocr",
    "hands":"hand_landmarks",
}
_LIMIT=48


def _coords(points):
    return [max(-8192,min(8192,int(n))) for n in islice(points,128)]


def _row(x,y,w,h,score,kind,angle,points,label):
    score=max(0,min(1000,round(float(score)*1000)))
    fields=(int(x),int(y),int(w),int(h),score,int(kind),angle)
    label="".join(ch for ch in str(label)[:90] if ch.isprintable() and ch!="|")
    return " ".join(map(str,fields))+"|"+" ".join(map(str,points))+"|"+label


def _ocr_row(obj):
    points=_coords(obj.box.to_list())[:8]
    if len(points)!=8:return None
    xs,ys=points[::2],points[1::2]
    x=min(xs)
    y=min(ys)
    return _row(x,y,max(xs)-x,max(ys)-y,1,0,0,points,obj.char_str())


def _params(spec):
    method,name,a,b,c=spec.split()
    if _MODELS.get(method)!=name:raise ValueError
    thresholds=tuple(map(float,(a,b,c)))
    if not all(0<=v<=1 for v in thresholds):raise ValueError
    return method,"/root/models/"+name+".mud",thresholds


class VisionAdapter:
    def __init__(self):
        self.error=None
        self._image=None
        self._camera=None
        self._detector=None
        self._frame=None
        self._method=None
        self._thresholds=()
        self._labels=()
        self._paused=False

    def _diagnose(self,exc):
        # Never retain the exception, message, traceback, model data or text.
        tb=exc.__traceback__
        while tb is not None and tb.tb_next is not None:tb=tb.tb_next
        self.error=(type(exc).__name__,tb.tb_lineno if tb else 0)

    def request(self,key,value):
        if key=="freeze":
            if value in ("0","1"):self._paused=value=="1"
            return None
        if key!="model":return None
        self.close()
        self.error=None
        try:
            method,path,thresholds=_params(value)
            from maix import camera,image,nn
            if method=="depth":model=nn.DepthAnything(model=path,dual_buff=True)
            elif method=="hands":model=nn.HandLandmarks(model=path)
            elif method=="ocr":model=nn.PP_OCR(path)
            elif method=="classify":model=nn.YOLO11(model=path,dual_buff=False)
            elif method=="obb":model=nn.YOLO11(model=path,dual_buff=True)
            else:model=nn.YOLO11(model=path)
            self._detector=model
            self._method=method
            self._thresholds=thresholds
            self._image=image
            if method not in ("ocr","depth"):self._labels=tuple(model.labels)
            w,h=(640,480) if method=="hands" else (model.input_width(),model.input_height())
            options={"fps":60} if method=="classify" else {}
            self._camera=camera.Camera(w,h,model.input_format(),**options)
            return "vision","ready"
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision","error"

    def _objects(self,img):
        model,method=self._detector,self._method
        a,b,c=self._thresholds
        if method=="ocr":
            objects=model.detect(img)
            for obj in islice(objects,_LIMIT):
                row=_ocr_row(obj)
                if row:yield row
            return
        if method=="hands":
            objects=model.detect(img,conf_th=a,iou_th=b,conf_th2=c,landmarks_rel=False)
        else:
            objects=model.detect(img,conf_th=a,iou_th=b,keypoint_th=c)
        for obj in islice(objects,_LIMIT):
            kind=int(obj.class_id)
            label=self._labels[kind] if 0<=kind<len(self._labels) else str(kind)
            angle=0
            points=()
            if method=="mask":
                model.draw_seg_mask(img,obj.x,obj.y,obj.seg_mask,threshold=127)
            elif method=="obb":
                points=_coords(obj.get_obb_points())
                # YOLO11 stores a fraction of pi; HandLandmarks stores radians.
                angle=round(obj.angle*180)
                label=f"{label} {angle}°"
            elif method=="hands":
                raw=obj.points
                points=_coords(raw)
                angle=round(math.degrees(obj.angle))
                model.draw_hand(img,kind,raw,3,6,box=True)
            else:
                raw=obj.points
                points=_coords(raw)
                model.draw_pose(img,raw,8 if img.width()>480 else 4,self._image.COLOR_RED)
            yield _row(obj.x,obj.y,obj.w,obj.h,obj.score,kind,angle,points,label)

    def read(self):
        if self._paused or self._camera is None:return None
        try:
            start=time.monotonic_ns()
            # Return the previous buffer to the ISP before requesting the next one.
            self._frame=None
            img=self._camera.read()
            if img is None:return None
            if self._method=="depth":
                sdk=self._image
                img=self._detector.get_depth_image(img,sdk.Fit.FIT_CONTAIN,sdk.CMap.TURBO)
                if not img:return None  # dual buffer warm-up
                rows=[]
            else:
                rows=list(self._objects(img))
            self._frame=img
            elapsed=(time.monotonic_ns()-start+500_000)//1_000_000
            rows.insert(0,f"{img.width()} {img.height()} {elapsed}")
            return "frame","\n".join(rows)
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision","error"

    def media(self,path,w,h,zoom=False):
        if path!="@camera" or self._frame is None or not (1<=w<=640 and 1<=h<=480):return None
        try:
            img=self._frame
            rgb=self._image.Format.FMT_RGB888
            if img.format()!=rgb:img=img.to_format(rgb)
            if (img.width(),img.height())!=(w,h):
                fit=self._image.Fit.FIT_COVER if zoom else self._image.Fit.FIT_FILL
                img=img.resize(w,h,fit)
            raw=img.to_bytes()
            if len(raw)!=w*h*3:raise ValueError
            return w,h,raw if isinstance(raw,bytes) else bytes(raw)
        except Exception as exc:
            self._diagnose(exc)
            return None

    def close(self):
        self._frame=None
        camera,self._camera=self._camera,None
        self._detector=None
        self._image=None
        self._method=None
        self._labels=()
        self._thresholds=()
        self._paused=False
        if camera is not None:
            try:camera.close()
            except Exception as exc:
                if self.error is None:self._diagnose(exc)
