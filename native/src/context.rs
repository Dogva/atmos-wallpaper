use anyhow::{ensure, Result};
use std::ffi::{c_void, CString};
pub fn check() -> Result<()> {
    ensure!(gl::GetIntegerv::is_loaded(), "OpenGL context unavailable");
    unsafe {
        let (mut a, mut b) = (0, 0);
        gl::GetIntegerv(gl::MAJOR_VERSION, &mut a);
        gl::GetIntegerv(gl::MINOR_VERSION, &mut b);
        ensure!((a, b) >= (3, 3), "OpenGL 3.3 or newer required");
    }
    Ok(())
}
#[cfg(not(windows))]
pub fn init() -> Result<()> {
    type P = *mut c_void;
    #[link(name = "libEGL.so.1", kind = "dylib", modifiers = "+verbatim")]
    extern "C" {
        fn eglGetPlatformDisplay(platform: u32, native: P, attrs: P) -> P;
        fn eglInitialize(d: P, a: P, b: P) -> i32;
        fn eglBindAPI(api: u32) -> i32;
        fn eglChooseConfig(d: P, attr: *const i32, cfg: *mut P, n: i32, count: *mut i32) -> i32;
        fn eglCreateContext(d: P, cfg: P, shared: P, attr: P) -> P;
        fn eglMakeCurrent(d: P, draw: P, read: P, c: P) -> i32;
        fn eglGetProcAddress(s: *const i8) -> *const c_void;
    }
    unsafe {
        let nil = std::ptr::null_mut();
        let d = eglGetPlatformDisplay(0x31dd, nil, nil);
        ensure!(
            eglInitialize(d, nil, nil) != 0 && eglBindAPI(0x30a2) != 0,
            "EGL unavailable"
        );
        let mut cfg = nil;
        let mut count = 0;
        eglChooseConfig(
            d,
            [0x3033, 1, 0x3040, 8, 0x3038].as_ptr(),
            &mut cfg,
            1,
            &mut count,
        );
        let ctx = eglCreateContext(d, cfg, nil, nil);
        ensure!(
            !ctx.is_null() && eglMakeCurrent(d, nil, nil, ctx) != 0,
            "EGL context creation failed"
        );
        gl::load_with(|s| eglGetProcAddress(CString::new(s).unwrap().as_ptr()));
    }
    check()
}
#[cfg(windows)]
pub use win::*;
#[cfg(windows)]
mod win {
    use super::*;
    use std::ptr::null_mut;
    use windows_sys::{
        core::w,
        Win32::{
            Graphics::{Gdi::*, OpenGL::*},
            System::LibraryLoader::*,
            UI::WindowsAndMessaging::*,
        },
    };
    pub fn load() {
        unsafe {
            let lib = LoadLibraryW(w!("opengl32.dll"));
            gl::load_with(|s| {
                let s = CString::new(s).unwrap();
                let p = s.as_ptr().cast();
                wglGetProcAddress(p)
                    .filter(|f| (*f as usize).wrapping_add(1) > 4)
                    .or_else(|| GetProcAddress(lib, p))
                    .map_or(std::ptr::null(), |x| x as *const c_void)
            });
        }
    }
    pub fn format(dc: HDC) -> Result<()> {
        unsafe {
            let desc = PIXELFORMATDESCRIPTOR {
                nSize: std::mem::size_of::<PIXELFORMATDESCRIPTOR>() as _,
                nVersion: 1,
                dwFlags: PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER,
                cColorBits: 32,
                cDepthBits: 24,
                ..std::mem::zeroed()
            };
            let fmt = ChoosePixelFormat(dc, &desc);
            ensure!(
                fmt != 0 && SetPixelFormat(dc, fmt, &desc) != 0,
                "Cannot set pixel format"
            );
        }
        Ok(())
    }
    pub fn init() -> Result<()> {
        unsafe {
            let win = CreateWindowExW(
                0,
                w!("STATIC"),
                w!("Atmos GPU"),
                WS_POPUP,
                0,
                0,
                1,
                1,
                null_mut(),
                null_mut(),
                null_mut(),
                null_mut(),
            );
            // GetDC(NULL) would target the entire screen.
            ensure!(!win.is_null(), "Cannot create the offscreen window");
            let dc = GetDC(win);
            ensure!(!dc.is_null(), "Cannot get the offscreen device context");
            format(dc)?;
            let ctx = wglCreateContext(dc);
            ensure!(
                !ctx.is_null() && wglMakeCurrent(dc, ctx) != 0,
                "Cannot create OpenGL context"
            );
            load();
        }
        check()
    }
}
