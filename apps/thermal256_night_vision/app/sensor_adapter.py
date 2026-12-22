"""On-demand sensor scope. Sample data never touches hardware or storage."""
from pathlib import Path
import os
import time
import json
import tempfile
import math

ID="thermal256_night_vision"
TOF=ID=="tof_camera"
NIGHT=ID=="thermal256_night_vision"
ENHANCED=ID.startswith("thermal256")
CAL=Path("/root/.pineadesk/thermal256_night_vision/alignment.json")
SRC=Path("/root/models")
SD=Path("/maixapp/share/picture/thermal")
NO_VALUE=-99999
SIZE=(256,192)
MODE_COUNT=4

def _dispose(device):
    if device is not None and hasattr(device,"close"):
        try:device.close()
        except Exception:pass

class Pins:
    def __init__(self):
        self.prior=[]
    def apply(self,pairs):
        from maix import pinmap
        self.api=pinmap
        for pin,func in pairs:
            old=pinmap.get_pin_function(pin)
            if old==func:continue
            if not old or func not in pinmap.get_pin_functions(pin):raise RuntimeError
            if old.startswith(("PWM","UART","I2C","SPI")):raise RuntimeError
            if int(pinmap.set_pin_function(pin,func))!=0:raise OSError
            self.prior.append((pin,old))
    def close(self):
        for pin,fn in reversed(self.prior):
            try:self.api.set_pin_function(pin,fn)
            except Exception:pass
        self.prior.clear()

I2C=(("A8","I2C7_SCL"),("A9","I2C7_SDA"))
SPI=(("B21","SPI2_CS1"),("B19","SPI2_MISO"),("B18","SPI2_MOSI"),("B20","SPI2_SCK"))
class Sensor(Pins):
    bus=spi=None
    # Poll the three setup stages between events. No blocking eight-second delay.
    startup=(
        (bytes.fromhex("1d 00 0f 02 00 00 00 00 08 00"),1.),
        (bytes.fromhex("1d 00 0f c1 00 00 00 00 08 00 00 00 01 00 00 c0 19 08"),5.),
        (bytes.fromhex("1d 00 0a 01 00 00 00 00 00 00"),2.))
    def open(self,size):
        from maix import i2c,spi
        self.apply(I2C+SPI)
        self.bus=i2c.I2C(7,i2c.Mode.MASTER)
        self.spi=spi.SPI(2,spi.Mode.MASTER,30000000,1,1,hw_cs=1)
        self.cmd=bytes([0xaa])+bytes(4095)
        self.more=bytes([0x55])+bytes(4095)
        self.step=self.deadline=0
    def _read(self,cmd):
        data=self.spi.write_read(cmd,4096)
        if not data or len(data)!=4096:raise OSError
        return bytes(data)
    def fetch(self,np,now):
        if now<self.deadline:return
        if self.step<len(self.startup):
            message,delay=self.startup[self.step]
            result=self.bus.writeto(0x3c,message)
            if result is not None and int(result)<0:raise OSError
            self.step+=1
            self.deadline=now+delay
            return
        first=self._read(self.cmd)
        if first[480]!=1:return
        size=256*192*2
        buf=bytearray(size)
        buf[:3584]=first[512:]
        for start in range(3584,size,4096):
            block=self._read(self.more)
            buf[start:start+4096]=block[:size-start]
        self._read(self.more)
        raw=np.frombuffer(buf,dtype="<u2").reshape(192,256)
        return raw,raw.astype(np.float32)*(1./64)-273.15
    def close(self):
        if self.bus is not None and getattr(self,"step",0)>=2:
            try:self.bus.writeto(0x3c,self.startup[0][0])
            except Exception:pass
        _dispose(self.spi);_dispose(self.bus)
        self.spi=self.bus=None
        super().close()

class SensorAdapter:
    def __init__(self):
        self.device=self.cam=self.model=self.image=self.source=self.raw=self.values=self.last=self.high=None
        self.sample=self.paused=self.enabled=self.fixed=self.dirty=self.changed=False
        self.mode=self.colour=self.dx=self.dy=0
        self.sr_flags=[False]*4
        self.zoom=100
        self.resolution=50 if TOF else 1
        self.count=self.rate=0
        self.epoch=self.last_ok=self.due=0.
        self.error=None
        self.info=None
        self.spot=None

    def close(self):
        _dispose(self.cam)
        _dispose(self.device)
        self.cam=self.device=self.model=self.image=self.source=self.raw=self.values=self.last=self.high=None
        if NIGHT and self.changed and not self.sample:
            try:self._save_settings()
            except (ValueError,OSError):pass
        self.enabled=self.changed=False

    def _config(self):
        return [self.zoom,self.dx,self.dy,self.colour,*map(int,self.sr_flags[:3])]

    def _load_settings(self):
        try:
            if CAL.resolve()!=CAL or CAL.stat().st_size>1024:return
            v=json.loads(CAL.read_text("utf8"))
            if type(v)!=list or len(v)!=7 or any(type(n)!=int for n in v):return
            if not (10<=v[0]<=300 and abs(v[1])<=400 and abs(v[2])<=300 and 0<=v[3]<6):return
            self.zoom,self.dx,self.dy,self.colour=v[:4]
            self.sr_flags[:3]=[n==1 for n in v[4:]]
        except (ValueError,OSError):pass

    def _save_settings(self):
        if CAL.resolve()!=CAL:return
        CAL.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CAL.parent) as d:
            p=Path(d)/"alignment"
            p.write_text(json.dumps(self._config()),encoding="utf8")
            p.chmod(0o600)
            os.replace(p,CAL)

    def _open(self,sample):
        self.close()
        self.__init__()
        self.sample=sample
        import cv2, numpy as np
        self.cv,self.np=cv2,np
        self.maps=(cv2.COLORMAP_MAGMA,cv2.COLORMAP_HOT,cv2.COLORMAP_COOL,
                   cv2.COLORMAP_TURBO,cv2.COLORMAP_OCEAN,None)
        if not sample:
            if NIGHT:self._load_settings()
            self.device=Sensor()
            self.device.open(self.resolution)
        self.last_ok=self.epoch=time.monotonic()
        self.enabled=self.dirty=True
        return self._state()

    def _state(self):
        self.dirty=True
        self.spot=None
        return "state",f"{self.colour} {self.mode} {int(self.sr_flags[self.mode])} {self.resolution} {self.zoom}"

    def _change(self,key,value):
        if key=="sensor":
            if value=="palette":self.colour=(self.colour+1)%6
            elif value=="mode":
                if self.paused:return "note","请先恢复采集再切换模式"
                wanted=(self.mode+1)%MODE_COUNT
                if wanted:
                    if TOF and self.resolution!=50:self._resize(50)
                    if not self.sample and self.cam is None:
                        try:
                            from maix import camera,image
                            self.cam=camera.Camera(400,300,image.Format.FMT_RGB888)
                        except Exception:return "note","可见光镜头不可用"
                else:
                    _dispose(self.cam)
                    self.cam=None
                self.mode=wanted
            elif value=="range":self.fixed=not self.fixed
            elif value=="resolution" and TOF:
                if self.paused:return "note","请先恢复采集再调整分辨率"
                if self.mode:return "note","请切回深度模式后调整"
                self._resize({25:50,50:100,100:25}[self.resolution])
            elif value in ("sr","model") and ENHANCED:
                if self.sample:return "note","实际连接后可使用超分模型"
                if self.mode==3:return "note","可见光模式不启用红外超分"
                if value=="model":self.resolution=self.resolution%3+1
                self.sr_flags[self.mode]=True if value=="model" else not self.sr_flags[self.mode]
                self.model=None
            elif value=="save":
                if self.sample or self.image is None or self.mode==3:return "note","没有可保存的测量画面"
                try:self._save()
                except Exception:return "note","保存失败，请检查存储"
                return "note","图像和原始数据已保存"
            else:return
        elif key=="zoom":
            self.zoom=max(10,min(300,self.zoom+int(value)*10))
        elif key=="pan":
            x,y=map(int,value.split())
            self.dx=max(-400,min(400,self.dx+x));self.dy=max(-300,min(300,self.dy+y))
        else:return
        self.changed=True
        return self._state()

    def _resize(self,size):
        if not self.sample:self.device.resize(size)
        self.resolution=size
        self.last=self.raw=None
        self.paused=False
        self.last_ok=time.monotonic()

    def _save(self):
        if SD.resolve()!=SD:raise OSError
        SD.mkdir(parents=True,mode=0o755,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SD) as folder:
            p=Path(folder)
            name=ID+"_"+str(time.time_ns())
            if not self.cv.imwrite(str(p/(name+".jpg")),self.image):raise OSError
            self.np.save(p/(name+".npy"),self.raw,allow_pickle=False)
            if self.high is not None:self.np.save(p/(name+"_sr.npy"),self.high,allow_pickle=False)
            done=[]
            try:
                for file in p.iterdir():
                    file.chmod(0o600)
                    with file.open("r+b") as f:os.fsync(f.fileno())
                    os.link(file,SD/file.name)
                    done.append(file)
            except Exception:
                for f in done:
                    if f.samefile(SD/f.name):(SD/f.name).unlink()
                raise

    def request(self,key,value):
        try:
            if key=="sensor" and value=="close":
                self.close()
                return
            if key=="sensor" and value in ("connect","sample"):
                return self._open(value=="sample")
            if not self.enabled:return
            if key=="freeze":
                self.paused=value=="1"
                self.last_ok=time.monotonic()
                return
            if key=="spot" and self.values is not None:
                x,y=map(int,value.split())
                if min(x,y)<0 or max(x,y)>999:return
                self.spot=(x,y)
                return "spot",self._spot()
            return self._change(key,value)
        except Exception as exc:
            return self._fail(exc)

    def _fail(self,exc):
        tb=exc.__traceback__
        while tb.tb_next:tb=tb.tb_next
        self.error=(type(exc).__name__,tb.tb_lineno)
        self.close()
        return "sensor_error","模组不可用，请检查连接、接口占用和驱动"

    def _example(self):
        np=self.np
        w,h=(self.resolution,self.resolution) if TOF else SIZE
        y,x=np.ogrid[-1:1:h*1j,-1:1:w*1j]
        z=np.exp(-7*((x-.22)**2+(y+.12)**2))+.65*np.exp(-15*((x+.5)**2+(y-.36)**2))
        v=(620-410*z if TOF else 17+28*z).astype(np.float32)
        return v,v

    def _spot(self):
        x,y=self.spot
        h,w=self.values.shape
        v=self.values[y*h//1000,x*w//1000]
        if not math.isfinite(v):return "无读数"
        return f"{v:.0f} mm" if TOF else f"{v:.1f} °C"

    def _visible(self,w,h):
        cv,np=self.cv,self.np
        if self.sample:
            y,x=np.indices((h,w),dtype=np.uint16)
            rgb=np.dstack((100+(y//18%2)*20,65+x//7,38+(x//18%2)*24)).astype(np.uint8)
        else:
            pic=self.cam.read(block_ms=350)
            if pic is None:raise RuntimeError
            rgb=np.frombuffer(pic.to_bytes(),np.uint8).reshape((300,400,3))
            rgb=cv.cvtColor(rgb,cv.COLOR_RGB2BGR)
            if TOF:rgb=rgb[:,50:350]
        if self.mode!=3 and (self.zoom!=100 or self.dx or self.dy):
            a=cv.getRotationMatrix2D((w/2,h/2),0,self.zoom/100)
            a[:,2]+=(self.dx,self.dy)
            rgb=cv.warpAffine(rgb,a,(w,h))
        return rgb

    def _render(self,raw,values):
        np,cv=self.np,self.cv
        h,w=values.shape
        cw,ch=(300,300) if TOF else (400,300)
        self.raw,self.values=raw,values
        valid=np.isfinite(values)
        if valid.any():
            a,b=np.nanargmin(values),np.nanargmax(values)
            lo,hi=values.flat[a],values.flat[b]
            cx=values[h//2,w//2]
            def number(n):
                return int(round(n*(1 if TOF else 10))) if np.isfinite(n) else NO_VALUE
            data=[number(cx),number(lo),number(hi),int((a%w+.5)*1000/w),int((a//w+.5)*1000/h),
                  int((b%w+.5)*1000/w),int((b//w+.5)*1000/h)]
        else:
            lo,hi=0,1
            data=[NO_VALUE]*3+[0]*4
        source=raw if not valid.any() else values
        low,high=(40,750) if TOF and self.fixed else ((5,60) if self.fixed else (lo,hi))
        if not valid.any():low,high=0,255
        scaled=np.clip((source.astype(np.float32)-low)*(255/max(.01,high-low)),0,255)
        gray=np.nan_to_num(scaled).astype(np.uint8)
        self.high=None
        self.alert=None
        if ENHANCED and self.sr_flags[self.mode] and not self.sample:
            try:self.high=self._sr(gray)
            except Exception:
                self.sr_flags[self.mode]=False
                self.model=None
                self.alert="超分模型不可用，已恢复原始分辨率"
        gray=cv.resize(gray if self.high is None else self.high,(cw,ch),interpolation=cv.INTER_LINEAR)
        palette=self.maps[self.colour]
        colour=cv.applyColorMap(gray,palette) if palette is not None else cv.cvtColor(gray,cv.COLOR_GRAY2BGR)
        if self.mode:
            bg=self._visible(cw,ch)
            if self.mode==3:colour=bg
            elif self.mode==2:
                colour=bg.copy()
                if hi-lo>=5:
                    edges=cv.Canny(gray,45,120)>0
                    colour[edges]=(30,180,255)
            else:
                alpha=min(.78,.35+float(hi-lo)/(1400 if TOF else 60))
                colour=cv.addWeighted(colour,alpha,bg,1-alpha,0.)
        self.image=colour
        self.info=data+[w,h,self.rate,int(self.fixed)]

    def _sr(self,gray):
        from maix import nn,image,tensor
        if self.model is None:
            name="sr2.5_ir32_npu1" if NIGHT else ("sr3_ir_32","sr2.5_ir32","sr2.5_ir48")[self.resolution-1]
            path=SRC/(name+".mud")
            if not path.is_file():raise OSError
            self.model=nn.NN(str(path))
        source=image.cv2image(gray)
        result=self.model.forward_image(source)
        dims=(480,640) if NIGHT or self.resolution!=1 else (576,768)
        return tensor.tensor_to_numpy_uint8(result["output"],copy=True).reshape(dims)

    def read(self):
        if not self.enabled:return
        try:
            now=time.monotonic()
            if self.paused and not self.dirty:return
            if self.dirty and self.last is not None:pair=self.last
            elif self.sample:
                if not self.dirty:return
                pair=self._example()
            else:
                if now<self.due:return
                self.due=now+.025
                pair=self.device.fetch(self.np,now)
                if pair is None:
                    if now-self.last_ok>12:raise TimeoutError
                    return
            self.last_ok=now
            self.last=pair
            self.count+=1
            if now-self.epoch>=.8:
                self.rate=round(self.count/(now-self.epoch))
                self.epoch=now;self.count=0
            self.dirty=False
            self._render(*pair)
            if self.alert:
                self.dirty=True
                return "sr_error",self.alert
            row=" ".join(map(str,self.info))
            if self.spot is not None:row+="|"+self._spot()
            return "frame",row
        except Exception as exc:return self._fail(exc)

    def media(self,path,w,h,zoom=False):
        if self.image is None or path!="@sensor" or not(1<=w<=640 and 1<=h<=480):return
        out=self.image
        if out.shape[:2]!=(h,w):out=self.cv.resize(out,(w,h))
        return w,h,self.cv.cvtColor(out,self.cv.COLOR_BGR2RGB).tobytes()
