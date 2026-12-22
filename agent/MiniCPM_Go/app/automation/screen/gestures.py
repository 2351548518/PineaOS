"""Touch-only, one contact. No hooks into the launcher, clipboard, or other keys."""
try:
    import fcntl
except ImportError:
    fcntl=None
import os
import struct
import time

DEVICE="/dev/input/event1"
EVIOCGRAB=0x40044590
EV=struct.Struct("@llHHi")
CONTACT=330


def verify(fd):
    for axis,maximum in ((53,480),(54,640)):
        value=struct.unpack("6i",fcntl.ioctl(fd,0x80184540+axis,bytes(24)))
        if value[1:3]!=(0,maximum):raise ValueError("触屏坐标不兼容")
    if fcntl.ioctl(fd,0x80804506,bytes(128)).split(b"\0")[0]!=b"hyn_ts":
        raise ValueError("触屏型号不符")


def pressed(fd):
    keys=fcntl.ioctl(fd,0x80604518,bytes(96))
    return bool(keys[CONTACT//8] & (1<<(CONTACT%8)))


def frame(fd,items):
    data=b"".join(EV.pack(0,0,*event) for event in (*items,(0,0,0)))
    if os.write(fd,data)!=len(data):raise OSError("incomplete gesture")


def coordinate(x,y):
    if not (0<=x<640 and 0<=y<480):raise ValueError("坐标超出屏幕")
    return 479-y,x


def dispatch(fd,points,duration,allowed=lambda:True,observe=lambda:None):
    if pressed(fd):raise ValueError("屏幕正被触摸")
    if not 1<=len(points)<=40 or not .05<=duration<=1.3:raise ValueError("手势长度无效")
    sent=False
    try:
        for i,(a,b) in enumerate(points):
            if not (0<=a<=480 and 0<=b<=640) or not allowed():
                raise ValueError("目标已退出，停止后续操作")
            events=[(3,47,0)]
            if not i:
                events.extend([(1,CONTACT,1),(3,57,1),(3,48,7),(3,58,45)])
                # evdev suppresses unchanged ABS axes across client launches.
                # Force both final values into the same SYN_REPORT. No second
                # contact, no intermediate sync, and no separate motion frame.
                events.extend([(3,53,a+1 if a<479 else a-1),(3,54,b-1 if b else 1)])
            events.extend([(3,53,a),(3,54,b)])
            sent=True
            frame(fd,events)
            time.sleep(duration/len(points))
            observe()
    finally:
        if sent:frame(fd,[(3,47,0),(3,57,-1),(1,CONTACT,0)])


# Closed policy. A new installation never becomes controllable just because
# it has an icon in the launcher. Notices describe the target, not the helper.
PROFILES={
    "benchmark":("跑分测试","本机","仅允许切换一次模式，可按预设返回"),
    "imu_ahrs":("姿态解算","惯性传感器","读取运动与方向，已屏蔽校准区域"),
    "detector":("目标检测","相机","实时检测镜头内的物体"),
    "hand_landmarks":("手势识别","相机","跟踪手部位置和关键点"),
    "face_tracking":("人脸追踪","相机","跟踪人脸位置，请先征得在场者同意"),
    "classifier":("图像分类","相机","分析镜头画面并显示分类结果"),
    "find_blobs":("色块检测","相机","分析画面颜色，手势可能调整阈值"),
    "line_tracking":("巡线","相机","检测线条，手势可能改变跟踪区域"),
    "ocr":("本地文字识别","相机","识别镜头内文字，请避开隐私和密钥"),
    "mono_depth_estimation":("单目深度","相机","估算画面内物体的相对距离"),
    "yolo11_seg":("图像分割","相机","识别并分割画面内的目标区域"),
    "yolo_obb":("旋转目标检测","相机","分析画面内物体的位置和朝向"),
    "human_pose":("人体姿态","相机","分析画面中的人体关键点"),
    "human_pose_classifier":("姿态分类","相机","识别画面中的人体动作类别"),
    "gesture_classifier":("手势分类","相机","识别镜头内的手势类别"),
    "tracker_counter":("目标跟踪计数","相机","跟踪目标并计数，手势可能改变计数线"),
    "face_landmarks":("人脸关键点","相机","分析面部特征，请先征得在场者同意"),
    "face_emotion":("面部表情","相机","分析面部表情，请先征得在场者同意"),
}
TARGETS={key:row[0] for key,row in PROFILES.items()}
PRESETS={
    "mode":("跑分切换模式","benchmark",[[58,448],[24,24]]),
    "swipe":("跑分横滑翻页","benchmark",[[478,230,149,230],[24,24]]),
    "axis":("姿态切换方向","imu_ahrs",[[320,455],[45,455]]),
}


def operator_target(target):
    if not isinstance(target,str):return False
    if target in TARGETS:return True
    from operator_scope import current
    return current(target) is not None


def benchmark_mode(row):
    return (type(row)==list and len(row)==2 and all(type(c)==int for c in row)
            and 42<=row[0]<=198 and 413<=row[1]<=448)


def benchmark_plan(actions):
    if not (1<=len(actions)<=2 and (benchmark_mode(actions[0])
            or actions[0]==PRESETS["swipe"][2][0])
            and (len(actions)==1 or actions[1]==[24,24])):
        raise ValueError("跑分只允许切换一次模式，或使用切换后返回的预设")


def validate_operator(target,row):
    if target=="benchmark" and not benchmark_mode(row):
        raise ValueError("跑分选择页仅允许点按切换模式")
    if target in TARGETS:return validate(target,[row])
    if not operator_target(target):raise ValueError("目标未获授权")
    if type(row)!=list or len(row) not in (2,4) or not all(type(c)==int for c in row):
        raise ValueError("手势格式错误")
    coordinate(*row[:2])
    coordinate(*row[-2:])
    return True


def validate(target,actions):
    if type(target)!=str or target not in TARGETS or type(actions)!=list or not 1<=len(actions)<=10:
        raise ValueError("目标或步数无效")
    for row in actions:
        if type(row)!=list or len(row) not in (2,4) or not all(type(c)==int for c in row):
            raise ValueError("手势格式错误")
        coordinate(*row[:2])
        coordinate(*row[-2:])
        if target in ("benchmark","imu_ahrs"):
            # Check the entire segment, including corners between two samples.
            x,y=row[:2]
            u,v=row[-2:]
            n=max(abs(u-x),abs(v-y),1)
            left,top=(393,341) if target=="benchmark" else (525,411)
            if any(b>=left and 479-a>=top for a,b in path_for(row)):
                raise ValueError("禁用自动跑分和校准按钮")
            for i in range(n+1):
                if round(x+(u-x)*i/n)>=left and round(y+(v-y)*i/n)>=top:
                    raise ValueError("禁用自动跑分和校准按钮")
    if target=="benchmark":benchmark_plan(actions)
    return True


def path_for(row):
    if len(row)==2:return [coordinate(*row)]
    x,y,u,v=row
    return [coordinate(round(x+(u-x)*i/14),round(y+(v-y)*i/14)) for i in range(15)]
