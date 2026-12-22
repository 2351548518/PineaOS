"""Narrow board SDK bridge for the Rust settings view.

Only explicitly listed, existing SDK preferences are editable in the shared config.
Preserve all unrelated bytes and never display, log or back up the config.
No shell evaluation, scan, sensor capture or automatic remote check.
"""
import os
from pathlib import Path
import re
import stat
import tempfile
import time

ROOT=Path("/maixapp")
CONFIG=Path("/boot/configs")
BOOT=Path("/boot")
WLAN=Path("/sys/class/net/wlan0")
ZONES=Path("/usr/share/zoneinfo/zone.tab")
LIMIT=6
FIELDS={
    "locale":(("locale","language","locale"),),
    "camera":(("isp","npu","ai_isp"),),
    "comm":(("method","comm","method"),("port","comm","uart_port")),
    "usb":tuple((k,"usb",k) for k in ("mode","ncm","rndis","mass_storage","uvc","hid_mouse","hid_keyboard","hid_touchpad","hid_adb")),
    "sound":(("speaker","audio","output_volume"),("mic","audio","input_volume")),
}
COMMON=("Asia/Shanghai","Asia/Hong_Kong","Asia/Tokyo","Asia/Singapore","Europe/London","Etc/UTC")
PREFS={field:(group,key) for section in FIELDS.values() for field,group,key in section
       if field not in ("hid_adb","mass_storage")}
USB_KEYS={field for field,(group,_) in PREFS.items() if group=="usb"}
UART=("default","uart1","uart2","uart3","uart4")
LOCALES=("zh","en","zh-tw","ja")
MAX_CONFIG=65536


class _NativePrefs:
    """ABI shared by SDK 16 and the settings library, without sharing state."""
    def __init__(self,path):
        import ctypes as c
        self.c=c
        self.callback=c.CFUNCTYPE(c.c_int,c.c_int)
        lib=c.CDLL(str(path))
        self.read=lib.pd_settings_read
        self.read.argtypes=(c.c_void_p,c.c_size_t,c.c_void_p,c.c_size_t)
        self.read.restype=c.c_ssize_t
        self.write=lib.pd_settings_write
        self.write.argtypes=(c.c_void_p,c.c_size_t,self.callback)
        self.write.restype=c.c_int

    def query(self,section):
        key=section.encode("ascii")
        buf=self.c.create_string_buffer(512)
        n=self.read(key,len(key),buf,len(buf))
        if not 0<n<=len(buf):return None
        fields=dict(pair.split("=",1) for pair in buf.raw[:n].decode().split("|"))
        if tuple(fields)!=tuple(f[0] for f in FIELDS[section]):return None
        return fields

    def update(self,field,before,after,verify):
        @self.callback
        def policy(phase):
            try:
                if phase==1:return int(field not in USB_KEYS or _remote_idle())
                if phase==2:return int(verify())
            except BaseException:
                # Keep the transaction fail-closed. Do not print vendor errors.
                pass
            return 0
        request=f"{field}:{before}:{after}".encode("ascii")
        return self.write(request,len(request),policy)==1


_prefs=None
def _native_prefs(path):
    # Test fixtures and alternate configuration roots never access /boot.
    # The board is the only place where the optional extension is loaded.
    global _prefs
    if path!=Path("/boot/configs") or os.name!="posix":return None
    if _prefs is None:
        try:
            lib=Path(__file__).resolve().with_name("libapp.so")
            if not (_trusted(lib.parent,True) and _trusted(lib)):return None
            _prefs=_NativePrefs(lib)
        except (AttributeError,ImportError,OSError,ValueError):
            return None
    return _prefs


def _pref_allowed(field,value):
    if not isinstance(value,str):return False
    if field=="locale":return value in LOCALES
    if field=="port":return value in UART
    if field=="method":return value in ("none","uart")
    if field=="mode":return value in ("device","host")
    if field=="isp" or field in USB_KEYS:return value in ("0","1")
    return field in ("mic","speaker") and bool(re.fullmatch(r"0|[1-9][0-9]?|100",value))


def _changed_bytes(raw,field,before,after):
    """Reject ambiguity rather than normalizing an unknown boot config."""
    if (not _pref_allowed(field,before) or not _pref_allowed(field,after)
            or b"\0" in raw or len(raw)>MAX_CONFIG):return None
    target=("maix_%s_%s"%PREFS[field]).encode("ascii")
    seen=set()
    out=[]
    for line in raw.splitlines(keepends=True):
        text=line.removesuffix(b"\n").removesuffix(b"\r")
        if text.strip() and not text.lstrip().startswith(b"#"):
            match=re.fullmatch(rb"(maix_[a-zA-Z0-9]+_[a-zA-Z0-9_]+)=([^=\x00-\x1f]*)",text)
            if not match or match[1] in seen:return None
            key,value=match.groups()
            seen.add(key)
            if key==target:
                if value!=before.encode("ascii"):return None
                line=key+b"="+after.encode("ascii")+line[len(text):]
        out.append(line)
    if field in USB_KEYS:
        # A future USB device boot must still have at least one network function.
        if not any(line.strip() in (b"maix_usb_ncm=1",b"maix_usb_rndis=1") for line in out):
            return None
    return b"".join(out) if target in seen else None


def _remote_idle(proc=Path("/proc/net"),*,wifi_save=False):
    """Conservative guard against dropping SSH and other inbound TCP sessions."""
    servers={22}
    sessions=[]
    usb_hosts=set()
    try:
        if wifi_save:
            # The Wi-Fi profile writer cannot affect a USB-only SSH session.
            # Power and USB changes still use the original strict check.
            import ipaddress
            from maix import sys as sdk
            addresses=sdk.ip_address()
            for interface in ("usb0","usb1","ncm0","rndis0"):
                address=addresses.get(interface)
                if not address:continue
                ip=ipaddress.ip_address(address)
                if ip.is_unspecified:continue
                packed=ip.packed
                local=b"".join(packed[i:i+4][::-1] for i in range(0,len(packed),4)).hex().upper()
                usb_hosts.add(local)
                if ip.version==4:usb_hosts.add("0000000000000000FFFF0000"+local)
        for name in ("tcp","tcp6"):
            with (proc/name).open("r",encoding="ascii") as f:
                if "local_address" not in f.readline():return False
                for row in f:
                    fields=row.split()
                    if len(fields)<4:return False
                    host,port=fields[1].split(":")
                    port=int(port,16)
                    if fields[3]=="0A":servers.add(port)
                    if port==22 and host.upper() in usb_hosts:continue
                    if fields[3] in ("01","02","03") and host.upper() not in (
                            "0100007F","00000000000000000000000001000000","0000000000000000FFFF00000100007F"):
                        sessions.append(port)
        return servers.isdisjoint(sessions)
    except (OSError,ValueError):return False


def _uart_supported(port):
    if port=="default":port="uart4"
    if port not in UART[1:]:return False
    from maix import comm
    expected="/dev/ttyS"+port[-1]
    entries=dict(comm.CommProtocol.get_uart_ports())
    return entries.get(port)==expected and stat.S_ISCHR(os.lstat(expected).st_mode)


def _power(which):
    if which not in ("poweroff","reboot") or not _remote_idle():return "blocked"
    import subprocess
    # A zero status means systemd accepted the job. It cannot prove shutdown.
    result=subprocess.run(["/usr/bin/systemctl","--no-ask-password","--no-block",which],
                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,check=False,timeout=3)
    return "submitted" if result.returncode==0 else "error"


def _package_version():
    """Read only the public MaixPy version over verified TLS, without redirects."""
    import http.client
    import json
    import ssl
    client=http.client.HTTPSConnection("pypi.org",timeout=5,context=ssl.create_default_context())
    try:
        client.request("GET","/pypi/maixpy/json",headers={"Accept":"application/json","User-Agent":"PineaSettings"})
        response=client.getresponse()
        if response.status!=200:raise OSError
        limit=4*1024*1024
        raw=response.read(limit+1)
        if len(raw)>limit:raise ValueError
        version=json.loads(raw)["info"]["version"]
        if not re.fullmatch(r"[0-9][0-9A-Za-z.+_-]{0,35}",version):raise ValueError
        return version
    finally:client.close()


def _lock(f):
    import fcntl
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)


def _identity(s):
    return s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_nlink


def _matches(path,f,content):
    now=path.lstat()
    if not stat.S_ISREG(now.st_mode) or now.st_nlink!=1:return False
    if _identity(os.fstat(f.fileno()))!=_identity(now) or now.st_size!=len(content):return False
    f.seek(0)
    return f.read(MAX_CONFIG+1)==content


def _replace_locked(path,locked,before,after,verify=None,guard=None):
    """Keep both descriptors locked. Never roll back over someone else's edit."""
    original=os.fstat(locked.fileno())
    temp=None
    # Never allow a buffered repeat read to hide writes through another fd.
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,buffering=0) as stage:
        temp=Path(stage.name)
        try:
            _lock(stage)
            if stat.S_IMODE(os.fstat(stage.fileno()).st_mode)!=stat.S_IMODE(original.st_mode):
                os.fchmod(stage.fileno(),stat.S_IMODE(original.st_mode))
            # FAT normally exposes a fixed owner and permission mask.
            expected=_identity(os.fstat(stage.fileno()))
            if expected[2:]!=_identity(original)[2:]:return False
            stage.write(after)
            stage.flush()
            os.fsync(stage.fileno())
            if guard is not None and not guard():return False
            if not _matches(temp,stage,after) or not _matches(path,locked,before):return False
            if _identity(original)!=_identity(path.lstat()):return False
            os.replace(temp,path)
            temp=None
            try:
                if _matches(path,stage,after) and (verify is None or verify()):
                    return expected==_identity(path.lstat()) and _matches(path,stage,after)
            except Exception:
                # No shared config or vendor error strings in the host log.
                pass
            if verify is not None and expected==_identity(path.lstat()) and _matches(path,stage,after):
                _replace_locked(path,stage,after,before)
            return False
        finally:
            if temp is not None:
                # If another process swapped the temporary name, leave its file alone.
                if _identity(os.fstat(stage.fileno()))==_identity(temp.lstat()):
                    stage.close()
                    temp.unlink(missing_ok=True)


def _set_pref(path,field,before,after):
    """Only called by the Rust confirmation screen. Never open an audio stream."""
    if not _pref_allowed(field,before) or not _pref_allowed(field,after):return False
    from maix import app
    group,key=PREFS[field]
    def verify():
        return app.get_sys_config_kv(group,key,"",False)==after
    native=_native_prefs(path)
    if native is not None:
        # Never retry a failed or uncertain write using the legacy path.
        return native.update(field,before,after,verify)
    info=path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>MAX_CONFIG
            or info.st_uid!=os.geteuid() or path.resolve()!=path):return False
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb",buffering=0) as f:
        _lock(f)
        if _identity(os.fstat(fd))!=_identity(info):return False
        raw=f.read(MAX_CONFIG+1)
        updated=_changed_bytes(raw,field,before,after)
        if updated is None or not _matches(path,f,raw):return False
        if raw==updated:return verify()
        return _replace_locked(path,f,raw,updated,verify,_remote_idle if field in USB_KEYS else None)


def _flat(data):
    def safe(value):
        return "".join(c for c in str(value) if c.isprintable() and c not in "|\0=\r\n")[:128]
    return "settings","|".join(k+"="+safe(v) for k,v in data.items() if v is not None)


def _wifi_startup(name,password,connected):
    """Update the existing MaixCAM2 STA pair only after verified association.

    The unmodified system consumes these two files on the next Wi-Fi startup.
    No reboot, unsolicited disconnect or rewrite of the global config.
    """
    from contextlib import ExitStack
    def safe():
        sta=(BOOT/"wifi.sta").lstat()
        return (stat.S_ISREG(sta.st_mode) and sta.st_uid==os.geteuid() and sta.st_nlink==1
                and not os.path.lexists(BOOT/"wifi.ap") and _remote_idle(wifi_save=True) and connected())
    def locked(path,stack):
        info=path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1
                or info.st_size>128 or path.resolve()!=path):raise OSError
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        f=stack.enter_context(os.fdopen(fd,"rb",buffering=0))
        _lock(f)
        raw=f.read(129)
        if _identity(info)!=_identity(os.fstat(fd)) or not _matches(path,f,raw):raise OSError
        return f,raw
    # Reject ambiguous values that a legacy service may interpret as quoting.
    if (not 1<=len(name.encode("utf8"))<=32 or not name.isprintable()
            or name!=name.strip() or not all(c.isalnum() or c in " ._-@" for c in name)
            or password and not re.fullmatch(rb"[A-Za-z0-9!@#%+_:.,/-]{8,63}",password)):
        return "savefail"
    targets=((BOOT/"wifi.pass",bytes(password)),(BOOT/"wifi.ssid",name.encode("utf8")))
    with ExitStack() as stack:
        changed=[]
        try:
            if not safe():return "savefail"
            files=[(path,*locked(path,stack),new) for path,new in targets]
            for path,f,previous,new in files:
                if previous==new:continue
                if not _replace_locked(path,f,previous,new,guard=safe):raise OSError
                changed.append((path,_identity(path.lstat()),previous,new))
            if not safe():raise OSError
            for path,new in targets:
                if path.read_bytes()!=new:raise OSError
            return "saved"
        except Exception:
            ok=True
            for path,ident,previous,new in reversed(changed):
                try:
                    f,current=locked(path,stack)
                    if current!=new or _identity(path.lstat())!=ident:raise OSError
                    if not _replace_locked(path,f,new,previous):raise OSError
                except Exception:ok=False
            return "savefail" if ok else "rollback"


def _try(f,*args):
    try:return f(*args)
    except (RuntimeError,OSError,ValueError,TypeError,AttributeError,KeyError,OverflowError):return None


def _read_small(file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size>160:return None
    return file.read_text("utf8").strip()


def _trusted(path,directory=False):
    try:
        info=path.lstat()
        return ((stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)
                and info.st_uid==os.geteuid() and not info.st_mode&2
                and not (info.st_mode&0o020 and info.st_gid))
    except (OSError,AttributeError):return False


def _apps(root):
    """Match the system session's launch checks, including the executable."""
    from registry import _valid_id
    base=root/"apps"
    info=base/"app.info"
    if (not _trusted(base,True) or not _trusted(info) or info.stat().st_nlink!=1
            or info.stat().st_size>1048576):return []
    # Startup is stricter than the visual registry. Native entry_for rejects
    # duplicate IDs and duplicate executable declarations.
    entries={}
    reject=set()
    key=None
    with info.open(encoding="utf8",errors="replace") as f:
        for line in f:
            if "\0" in line:return []
            line=line.strip()
            if line.startswith("["):
                key=line[1:-1] if line.endswith("]") else ""
                if key in entries:reject.add(key)
                if not _valid_id(key) or len(key)>128:key=None
                if key:entries[key]={}
            elif key:
                name,sep,val=line.partition("=")
                name=name.strip()
                if not sep or name not in ("exec","name","name[zh]","name[zh-cn]"):continue
                if name=="exec" and name in entries[key]:reject.add(key)
                entries[key][name]=val.strip()
    rows=[]
    for key,entry in entries.items():
        exe=entry.get("exec")
        if (key in reject or exe not in (key,"main.py","main.sh") or
                not _trusted(base/key,True) or not _trusted(base/key/exe)):continue
        name=entry.get("name[zh]") or entry.get("name[zh-cn]") or entry.get("name") or key
        rows.append((key,name[:18]))
    return rows


def _autostart(root):
    path=root/"auto_start.txt"
    if not path.is_symlink() and not path.exists():return ""
    if not _trusted(path) or path.stat().st_nlink!=1:return None
    return _read_small(path)


def _set_autostart(root,key):
    if not _trusted(root,True) or root.resolve()!=root or _autostart(root) is None:return False
    if key and key not in dict(_apps(root)):return False
    path=root/"auto_start.txt"
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as f:
            tmp=Path(f.name)
            f.write(key.encode("ascii"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
        return _autostart(root)==key
    finally:
        if tmp:tmp.unlink(missing_ok=True)


def _zones(path=None):
    if path is None:path=ZONES
    valid=[]
    if path.is_file() and path.stat().st_size<1024*1024:
        for row in path.read_text("utf8").splitlines():
            if not row or row.startswith("#"):continue
            fields=row.split("\t")
            if len(fields)<3:continue
            name=fields[2]
            if (name.isascii() and 2<=len(name)<=45 and "/" in name and
                all(c.isalnum() or c in "_+-/" for c in name)):
                valid.append(name)
    return list(dict.fromkeys((*COMMON,*sorted(valid))))


def _choice_page(items,page):
    count=max(1,(len(items)+LIMIT-1)//LIMIT)
    page=max(0,min(count-1,page))
    data={"page":page,"pages":count}
    for i,(k,name) in enumerate(items[page*LIMIT:page*LIMIT+LIMIT]):
        data["id"+str(i)]=k
        data["name"+str(i)]=name
    return data


def _station_down(wlan):
    # These sysfs attributes can be missing, report a nominal size of 4096,
    # or return EINVAL while the interface is down. Check them independently.
    for name,value in (("carrier",b"0"),("operstate",b"down")):
        try:
            with (wlan/name).open("rb") as f:
                if f.read(16).strip()==value:return True
        except OSError:pass
    return False


def _network(ip,proc=Path("/proc/net"),wlan=None):
    info={iface:ip.get(iface) or "—" for iface in ("wlan0","eth0","usb0","usb1")}
    info["usb0"]=ip.get("usb0") or ip.get("rndis0") or "—"
    info["usb1"]=ip.get("usb1") or ip.get("ncm0") or "—"
    # DHCP and /proc may still report the previous hotspot after link loss.
    if wlan is not None and _station_down(wlan):
        info["wlan0"]="未连接"
        return info
    try:
        for line in (proc/"wireless").read_text("ascii").splitlines():
            cols=line.split()
            if len(cols)>3 and cols[0]=="wlan0:":
                signal=int(float(cols[3]))
                if -127<=signal<0:info["signal"]=f"{signal} dBm"
    except (OSError,ValueError):pass
    try:
        for line in (proc/"route").read_text("ascii").splitlines():
            cols=line.split()
            if len(cols)>3 and cols[0]=="wlan0" and cols[1]=="00000000" and int(cols[3],16)&3==3:
                gateway=bytes.fromhex(cols[2])[::-1]
                if len(gateway)==4:info["gateway"]=".".join(map(str,gateway))
    except (OSError,ValueError):pass
    return info


class SettingsAdapter:
    def __init__(self):
        self._zones=None
        self._apps=None
        self._seen={}
        self._wifi=None
        self._power_armed=False
        self._checking=None

    def _wireless(self,value):
        if self._wifi is None:
            if value=="exit":return "wifi","exit"
            if value not in ("scan","qr"):return "wifi","result invalid"
            # Runtime drivers are loaded from each independently deployed directory.
            import importlib.util
            path=Path(__file__).with_name("settings_wireless.py")
            spec=importlib.util.spec_from_file_location("settings_wireless",path)
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self._wifi=module.Wireless(save=_wifi_startup)
        return self._wifi.request(value)

    def media(self,path,w,h,zoom=False):
        if self._wifi is not None:return self._wifi.media(path,w,h)

    def read(self):
        if self._checking is not None and self._checking:
            result=self._checking.pop()
            self._checking=None
            return "version",result
        if self._wifi is not None:return self._wifi.read()

    def _version_check(self):
        import threading
        if self._checking is not None:return "version","error"
        results=[]
        def run():
            try:version=_package_version()
            except Exception:version="error"
            results.append(version)
        self._checking=results
        threading.Thread(target=run,name="maixpy-version",daemon=True).start()
        return None

    def close(self):
        if self._wifi is not None:self._wifi.close()
        self._wifi=None
        self._seen.clear()
        self._power_armed=False
        self._checking=None

    def _list(self,kind,page):
        if kind=="boot":
            if self._apps is None or not page:self._apps=_apps(ROOT)
            return _choice_page([("","只进入桌面"),*self._apps],page)
        if self._zones is None:self._zones=_zones()
        return _choice_page([(z,z) for z in self._zones],page)

    def _apply(self,item):
        section,sep,new=item.partition(":")
        if not sep:return False
        if section in PREFS:
            try:
                if section=="port" and not _uart_supported(new):return False
                if section=="method" and new=="uart" and not _uart_supported(self._seen.get("port")):
                    return False
                if section in USB_KEYS and not _remote_idle():return False
                return _set_pref(CONFIG,section,self._seen.get(section),new)
            except Exception:
                return False
        if section=="boot":
            return _set_autostart(ROOT,new)
        if section=="timezone":
            if new not in _zones() or not (ZONES.parent/new).is_file():return False
            from maix import time as sdk_time
            before=sdk_time.timezone().strip()
            # SDK writes /etc/timezone and symlinks /etc/localtime. Verify both.
            if (_try(sdk_time.timezone,new)!=new or _try(sdk_time.timezone)!=new
                    or not _try(os.path.samefile,"/etc/localtime",ZONES.parent/new)):
                if before in _zones():_try(sdk_time.timezone,before)
                return False
            if hasattr(time,"tzset"):time.tzset()
            return True
        return False

    def _query(self,section):
        self._power_armed=False
        self._seen.clear()
        if section=="power":
            self._power_armed=_remote_idle()
            return {"guard":"idle" if self._power_armed else "busy"}
        if section=="info":
            v=os.statvfs(ROOT)
            return {"free":"%.1f"%(v.f_bavail*v.f_frsize/(1<<30)),
                    "size":"%.1f"%(v.f_blocks*v.f_frsize/(1<<30))}
        if section in ("about","maixpy","runtime"):
            from maix import sys as sdk
            data={"os":_try(sdk.os_version),"py":_try(sdk.maixpy_version),
                  "lib":_try(_read_small,ROOT/"maixcam_lib.version")}
            if section=="about":
                data.update(device=_try(sdk.device_name),host=_try(sdk.host_domain))
            if section=="runtime":
                lib=Path("/usr/lib/libmaixcam_lib.so")
                info=_try(lib.stat)
                data["size"]="%.1f MiB"%(info.st_size/(1<<20)) if info and stat.S_ISREG(info.st_mode) else "—"
            return data
        if section=="network":
            from maix import sys as sdk
            ip=_try(sdk.ip_address) or {}
            return _network(ip,wlan=None if os.path.lexists(BOOT/"wifi.ap") else WLAN)
        if section=="clock":
            from maix import time as sdk_time
            return {"clock":time.strftime("%Y-%m-%d  %H:%M:%S"),"zone":_try(sdk_time.timezone)}
        if section=="boot":
            current=_autostart(ROOT)
            if current is None:return {"boot":"配置不可用"}
            return {"boot":current or "只进入桌面"}
        if section in FIELDS:
            native=_native_prefs(CONFIG)
            data=_try(native.query,section) if native is not None else None
            if data is None:
                from maix import app
                data={k:_try(app.get_sys_config_kv,group,name,"",False) or "—"
                      for k,group,name in FIELDS[section]}
            if section=="usb":
                for k,val in data.items():
                    if k!="mode" and str(val).lower() not in ("1","0","on","off","true","false","enable","disable","yes","no"):
                        data[k]="—"
                data["guard"]="idle" if _remote_idle() else "busy"
            self._seen={k:v for k,v in data.items() if k in PREFS and _pref_allowed(k,v)}
            return data
        if section=="summary":return {}
        kind,sep,page=section.partition("/")
        if sep and kind in ("zones","boot") and page.isdigit() and len(page)<=3:
            return self._list(kind,int(page))
        return {"error":"1"}

    def request(self,key,value):
        if key=="version":
            if value!="maixpy":return "version","error"
            try:return self._version_check()
            except Exception:
                self._checking=None
                return "version","error"
        if key=="wifi":
            try:return self._wireless(value)
            except Exception:return "wifi","result error"
        if not isinstance(value,str) or len(value)>160:
            return ("settings_result","error") if key=="settings_set" else ("settings","error=1")
        try:
            if key=="settings":return _flat(self._query(value))
            if key=="settings_set":
                if value.startswith("power:"):
                    if not self._power_armed:return "settings_result","blocked"
                    self._power_armed=False
                    try:return "settings_result",_power(value[6:])
                    except Exception:return "settings_result","error"
                if value.partition(":")[0] in USB_KEYS and not _remote_idle():
                    return "settings_result","blocked"
                return "settings_result","ok" if self._apply(value) else "error"
        except (ImportError,RuntimeError,OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
            pass
        return ("settings_result","error") if key=="settings_set" else ("settings","error=1")
