//! Loopback runtime. The C++ adapter owns one SQLite connection. No Rust thread
//! shares the connection. Each FFI pointer is borrowed for one synchronous call.
use std::{fs,io,net::TcpListener,ffi::c_char,process::{Child,Command,Stdio},time::{Duration,Instant}};
mod reactor26;
extern "C" {
    fn go_api(path:*const c_char, body:*const c_char,admin:bool)->*const c_char;
    fn go_tick(busy:bool)->i64;
    fn go_take_wake()->bool;
    fn go_running(id:i64)->bool;
    fn go_worker_lane(id:i64)->i32;
    fn go_reap(id:i64);
    fn go_stopping()->bool;
}
const ROOT:&str=match option_env!("MINICPM_RUNTIME_ROOT") {
    Some(value)=>value,
    None=>"/opt/pineacam/minicpm-go",
};
type Result<T>=io::Result<T>;
fn invalid()->io::Error{io::ErrorKind::InvalidData.into()}

fn run(port:u16)->Result<()>{
    let key=fs::read_to_string("admin.token")?;
    let voice=fs::read_to_string("voice.token")?;
    let (key,voice)=(key.trim(),voice.trim());
    if key.len()<32||voice.len()<32||key==voice{return Err(invalid())}
    let listener=TcpListener::bind(("127.0.0.1",port))?;
    listener.set_nonblocking(true)?;
    let mut child:Option<(i64,Child,Instant)>=None;
    let mut next=Instant::now();
    let mut io=reactor26::Reactor::new();
    let mut failure=None;
    while !unsafe{go_stopping()}{
        if let Err(e)=io.pump(&listener,key,voice,next){
            failure=Some(e);
            break;
        }
        if !unsafe{go_take_wake()} && Instant::now()<next{continue}
        next=Instant::now()+Duration::from_millis(350);
        if let Some((id,p,started))=&mut child{
            if started.elapsed().as_secs()>100||!unsafe{go_running(*id)}{let _=p.kill();}
            if p.try_wait()?.is_some(){
                unsafe{go_reap(*id)};
                child=None;
            }else if started.elapsed()<Duration::from_millis(260){
                next=Instant::now()+Duration::from_millis(50);
            }
        }
        let id=unsafe{go_tick(child.is_some())};
        if id>0{
            let mut command=match unsafe{go_worker_lane(id)} {
                1=>Command::new(format!("{ROOT}/go-terminal")),
                2=>Command::new(format!("{ROOT}/go-agent")),
                0=>{
                    let mut compat=Command::new("/usr/local/bin/python3");
                    compat.args(["-I","-B",&format!("{ROOT}/worker.py")]);
                    compat
                },
                _=>{unsafe{go_reap(id)};continue;}
            };
            match command.arg(id.to_string())
                .env_clear().env("PATH","/usr/bin:/bin").env("MALLOC_ARENA_MAX","1").stdin(Stdio::null()).spawn(){
                Ok(p)=>{
                    child=Some((id,p,Instant::now()));
                    next=Instant::now()+Duration::from_millis(50);
                },
                Err(_)=>unsafe{go_reap(id)},
            }
        }
    }
    if let Some((_,mut p,_))=child{let _=p.kill();let _=p.wait();}
    match failure{Some(e)=>Err(e),None=>Ok(())}
}
#[no_mangle]
pub extern "C" fn go_run(port:u16)->i32{
    match run(port){Ok(())=>0,Err(e)=>{eprintln!("MiniCPM Go: {e}");1}}
}
