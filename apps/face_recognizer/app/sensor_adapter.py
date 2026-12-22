"""Local preview on MaixCAM2. No physical output without a separate foreground action."""
from pinea_vision import VisionAdapter
from pathlib import Path
from itertools import islice
import time

ID="face_recognizer"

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
        self.folder=Path("/root/.pineadesk/face_recognizer")
        self.database=self.folder/"known.bin"
        self._detector=nn.FaceRecognizer(detect_model="/root/models/yolo11s_face.mud",
            feature_model="/root/models/insghtface_webface_r50.mud",dual_buff=False)
        if self.database.exists():
            self._protected()
            result=self._detector.load_faces(str(self.database))
            if result is not None and int(result)!=0:raise OSError
        self.last_single=False

    def _protected(self):
        import os, stat
        for obj in (self.folder,self.database):
            if obj.resolve()!=obj:raise OSError
            if obj.exists():
                s=obj.lstat()
                if s.st_uid!=os.getuid() or s.st_mode&0o077:raise OSError
                if obj==self.database and (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>2097152):
                    raise OSError

    def _control(self,value):
        if value=="clear":
            self._protected()
            if self.database.exists():self.database.unlink()
            for _ in range(len(self._detector.labels)-1):
                self._detector.remove_face(0)
            return "cleared"
        if value!="learn":return "blocked"
        # Extract a feature only from a new single-subject frame, never reuse
        # a stale dual-buffer result or the last face seen before confirmation.
        if not self.last_single:return "single"
        n=len(self._detector.labels)-1
        if n>=32:return "limit"
        self._frame=None
        pic=self._camera.read(block_ms=500)
        if pic is None:return "single"
        faces=self._detector.recognize(pic,.5,.45,.85,True,True)
        if len(faces)!=1:return "single"
        if int(faces[0].class_id)!=0:return "known"
        import os,tempfile
        self._protected()
        self.folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        self._protected()
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            target=Path(folder)/"enrolled.bin"
            self._detector.add_face(faces[0],f"id_{n+1}")
            try:
                if len(self._detector.labels)!=n+2:raise OSError
                status=self._detector.save_faces(str(target))
                if status is not None and int(status)!=0:raise OSError
                if not target.is_file() or not 0<target.stat().st_size<=2097152:raise OSError
                target.chmod(0o600)
                with target.open("r+b") as f:os.fsync(f.fileno())
                os.replace(target,self.database)
            except Exception:
                if len(self._detector.labels)==n+2:self._detector.remove_face(n)
                raise
        return "saved"

    def _process(self,pic):
        faces=list(islice(self._detector.recognize(pic,.5,.45,.85,False,False),32))
        self.last_single=len(faces)==1
        known=sum(int(o.class_id)>0 for o in faces)
        return faces,(f"已识别 {known} 人" if faces else "等待人脸"),f"已登记 {len(self._detector.labels)-1} 人"
