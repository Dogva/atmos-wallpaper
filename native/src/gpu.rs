// Context-local ownership. All GL calls and destruction happen on the render thread.
use anyhow::{bail, ensure, Result};
use gl::*;
use glam::Mat4;
use std::{
    collections::HashMap,
    ffi::{c_void, CString},
    ptr,
};
pub const TEX: u32 = TEXTURE_2D;
#[derive(Default)]
pub struct Gpu {
    textures: Vec<u32>,
    buffers: Vec<u32>,
    arrays: Vec<u32>,
    targets: Vec<u32>,
    programs: HashMap<(*const str, *const str), Shader>,
    pub empty: u32,
}
impl Drop for Gpu {
    fn drop(&mut self) {
        unsafe {
            for p in self.programs.values() {
                DeleteProgram(p.id)
            }
            DeleteFramebuffers(self.targets.len() as _, self.targets.as_ptr());
            DeleteTextures(self.textures.len() as _, self.textures.as_ptr());
            DeleteVertexArrays(self.arrays.len() as _, self.arrays.as_ptr());
            DeleteBuffers(self.buffers.len() as _, self.buffers.as_ptr());
        }
    }
}
#[derive(Clone, Copy)]
pub struct Target {
    pub fbo: u32,
    pub tex: u32,
    pub w: i32,
    pub h: i32,
}
impl Target {
    pub fn begin(self, empty: u32) {
        unsafe {
            BindFramebuffer(FRAMEBUFFER, self.fbo);
            Viewport(0, 0, self.w, self.h);
            Disable(DEPTH_TEST);
            Disable(BLEND);
            Disable(SCISSOR_TEST);
            Disable(CULL_FACE);
            Disable(FRAMEBUFFER_SRGB);
            DepthMask(TRUE);
            ClearColor(0., 0., 0., 0.);
            Clear(COLOR_BUFFER_BIT | DEPTH_BUFFER_BIT);
            BindVertexArray(empty);
        }
    }
    pub fn read(self) -> Vec<u8> {
        let mut pixels = vec![0u8; (self.w * self.h * 4) as usize];
        unsafe {
            BindFramebuffer(FRAMEBUFFER, self.fbo);
            ReadPixels(
                0,
                0,
                self.w,
                self.h,
                RGBA,
                UNSIGNED_BYTE,
                pixels.as_mut_ptr().cast(),
            );
        }
        pixels
    }
    #[cfg(any(windows, test))]
    pub fn blit(self, dest: u32, screen: (i32, i32), layout: &crate::framing::Placement) {
        let [x, y, sw, sh] = layout.source;
        let [dx, dy, dw, dh] = layout.destination;
        // Offscreen textures and top-down desktop bitmaps share row order.
        unsafe {
            BindFramebuffer(READ_FRAMEBUFFER, self.fbo);
            BindFramebuffer(DRAW_FRAMEBUFFER, dest);
            Disable(SCISSOR_TEST);
            if (dw, dh) != screen {
                ClearColor(0., 0., 0., 1.);
                Clear(COLOR_BUFFER_BIT);
            }
            BlitFramebuffer(
                x,
                y,
                x + sw,
                y + sh,
                dx,
                dy,
                dx + dw,
                dy + dh,
                COLOR_BUFFER_BIT,
                LINEAR,
            );
        }
    }
}
pub fn bind(i: usize, tex: u32) {
    unsafe {
        ActiveTexture(TEXTURE0 + i as u32);
        BindTexture(TEX, tex);
    }
}
pub fn screen() {
    unsafe { DrawArrays(TRIANGLES, 0, 3) }
}
pub fn filter(ty: u32, param: u32, value: u32) {
    unsafe { TexParameteri(ty, param, value as _) }
}
pub fn clamp() {
    for axis in [TEXTURE_WRAP_S, TEXTURE_WRAP_T] {
        filter(TEX, axis, CLAMP_TO_EDGE)
    }
}
pub fn mip() {
    unsafe { GenerateMipmap(TEX) }
    filter(TEX, TEXTURE_MIN_FILTER, LINEAR_MIPMAP_LINEAR)
}
impl Gpu {
    pub fn new() -> Self {
        let mut g = Self::default();
        g.empty = g.vao();
        g
    }
    pub fn vao(&mut self) -> u32 {
        let mut id = 0;
        unsafe { GenVertexArrays(1, &mut id) }
        self.arrays.push(id);
        id
    }
    pub fn buffer(&mut self) -> u32 {
        let mut id = 0;
        unsafe { GenBuffers(1, &mut id) }
        self.buffers.push(id);
        id
    }
    pub fn tex(&mut self) -> u32 {
        let mut id = 0;
        unsafe { GenTextures(1, &mut id) }
        self.textures.push(id);
        id
    }
    pub fn texture(&mut self, w: i32, h: i32, internal: u32, pixels: Option<&[u8]>) -> u32 {
        let id = self.tex();
        bind(0, id);
        if let Some(p) = pixels {
            assert_eq!(p.len(), w as usize * h as usize * 4)
        }
        let fmt = match internal {
            R32F => RED,
            DEPTH_COMPONENT24 => DEPTH_COMPONENT,
            _ => RGBA,
        };
        unsafe {
            TexImage2D(
                TEX,
                0,
                internal as _,
                w,
                h,
                0,
                fmt,
                UNSIGNED_BYTE,
                pixels.map_or(ptr::null(), |p| p.as_ptr().cast()),
            )
        }
        filter(TEX, TEXTURE_MAG_FILTER, LINEAR);
        if pixels.is_some() {
            mip()
        } else {
            filter(TEX, TEXTURE_MIN_FILTER, LINEAR);
            clamp()
        }
        id
    }
    pub fn target(&mut self, w: i32, h: i32, depth: bool, hdr: bool) -> Result<Target> {
        let mut fbo = 0;
        unsafe {
            GenFramebuffers(1, &mut fbo);
            BindFramebuffer(FRAMEBUFFER, fbo)
        }
        self.targets.push(fbo);
        let tex = self.texture(w, h, if hdr || depth { RGBA16F } else { RGBA8 }, None);
        unsafe {
            FramebufferTexture2D(FRAMEBUFFER, COLOR_ATTACHMENT0, TEX, tex, 0);
            if depth {
                let z = self.texture(w, h, DEPTH_COMPONENT24, None);
                FramebufferTexture2D(FRAMEBUFFER, DEPTH_ATTACHMENT, TEX, z, 0)
            }
            ensure!(
                CheckFramebufferStatus(FRAMEBUFFER) == FRAMEBUFFER_COMPLETE,
                "OpenGL framebuffer unavailable"
            );
        }
        Ok(Target { tex, fbo, w, h })
    }
    pub fn program(&mut self, vert: &'static str, frag: &'static str) -> Result<&Shader> {
        use std::collections::hash_map::Entry;
        // Shader sources are static. Index by address and length instead of
        // hashing several kilobytes of GLSL on every draw.
        let p = match self.programs.entry((vert, frag)) {
            Entry::Occupied(e) => e.into_mut(),
            Entry::Vacant(e) => e.insert(Shader::build(vert, frag)?),
        };
        unsafe { UseProgram(p.id) }
        Ok(p)
    }
}
pub struct Shader {
    id: u32,
    locations: HashMap<String, i32>,
}
impl Shader {
    fn build(v: &str, f: &str) -> Result<Self> {
        unsafe {
            let id = CreateProgram();
            for (src, kind) in [(v, VERTEX_SHADER), (f, FRAGMENT_SHADER)] {
                let mut text = std::borrow::Cow::Borrowed(src);
                for (marker, body) in [
                    (
                        "//#include \"common.glsl\"",
                        include_str!("../../atmos_app/shaders/bluehour/common.glsl"),
                    ),
                    (
                        "//#include \"foliage.glsl\"",
                        include_str!("../../atmos_app/shaders/bluehour/foliage.glsl"),
                    ),
                    (
                        "//#include \"landscape.glsl\"",
                        include_str!("../../atmos_app/shaders/landscape.glsl"),
                    ),
                    (
                        "//#include \"vapor.glsl\"",
                        include_str!("../../atmos_app/shaders/vapor.glsl"),
                    ),
                    (
                        "//#include \"cape.glsl\"",
                        include_str!("../../atmos_app/shaders/cape.glsl"),
                    ),
                    (
                        "//#include \"station.glsl\"",
                        include_str!("../../atmos_app/shaders/station.glsl"),
                    ),
                    (
                        "//#include \"valley.glsl\"",
                        include_str!("../../atmos_app/shaders/valley.glsl"),
                    ),
                ] {
                    if text.contains(marker) {
                        text = text.replace(marker, body).into();
                    }
                }
                let shader = CreateShader(kind);
                ShaderSource(shader, 1, &text.as_ptr().cast(), &(text.len() as i32));
                CompileShader(shader);
                let mut ok = 0;
                GetShaderiv(shader, COMPILE_STATUS, &mut ok);
                if ok == 0 {
                    let mut log = [0u8; 2048];
                    GetShaderInfoLog(shader, 2048, ptr::null_mut(), log.as_mut_ptr().cast());
                    DeleteShader(shader);
                    DeleteProgram(id);
                    bail!("GLSL: {}", String::from_utf8_lossy(&log).trim_matches('\0'));
                }
                AttachShader(id, shader);
                DeleteShader(shader);
            }
            LinkProgram(id);
            let mut ok = 0;
            GetProgramiv(id, LINK_STATUS, &mut ok);
            if ok == 0 {
                let mut log = [0u8; 2048];
                GetProgramInfoLog(id, 2048, ptr::null_mut(), log.as_mut_ptr().cast());
                DeleteProgram(id);
                bail!(
                    "GLSL link: {}",
                    String::from_utf8_lossy(&log).trim_matches('\0')
                )
            }
            let mut count = 0;
            GetProgramiv(id, ACTIVE_UNIFORMS, &mut count);
            let mut locations = HashMap::new();
            for i in 0..count {
                let (mut n, mut size, mut ty) = (0, 0, 0);
                let mut name = [0u8; 128];
                GetActiveUniform(
                    id,
                    i as _,
                    128,
                    &mut n,
                    &mut size,
                    &mut ty,
                    name.as_mut_ptr().cast(),
                );
                let name = String::from_utf8_lossy(&name[..n as usize]);
                for j in 0..size {
                    let k = name.replace("[0]", &format!("[{j}]"));
                    let loc = GetUniformLocation(id, CString::new(k.as_str())?.as_ptr());
                    locations.insert(k, loc);
                }
            }
            Ok(Self { id, locations })
        }
    }
    pub fn i(&self, k: &str, x: i32) {
        if let Some(&l) = self.locations.get(k) {
            unsafe { Uniform1i(l, x) }
        }
    }
    pub fn b(&self, k: &str, x: bool) {
        self.i(k, x as _)
    }
    pub fn f(&self, k: &str, x: f32) {
        if let Some(&l) = self.locations.get(k) {
            unsafe { Uniform1f(l, x) }
        }
    }
    pub fn v(&self, k: &str, x: &[f32]) {
        if let Some(&l) = self.locations.get(k) {
            unsafe {
                match x.len() {
                    2 => Uniform2fv(l, 1, x.as_ptr()),
                    3 => Uniform3fv(l, 1, x.as_ptr()),
                    4 => Uniform4fv(l, 1, x.as_ptr()),
                    _ => unreachable!(),
                }
            }
        }
    }
    pub fn mat(&self, k: &str, x: Mat4) {
        if let Some(&l) = self.locations.get(k) {
            unsafe { UniformMatrix4fv(l, 1, FALSE, x.to_cols_array().as_ptr()) }
        }
    }
}
pub fn upload(target: u32, bytes: &[u8]) {
    unsafe {
        BufferData(
            target,
            bytes.len() as _,
            bytes.as_ptr() as *const c_void,
            STATIC_DRAW,
        )
    }
}
#[macro_export]
macro_rules! program {
    ($g:expr,$v:literal,$f:literal) => {
        $g.program(
            include_str!(concat!("../../atmos_app/shaders/", $v)),
            include_str!(concat!("../../atmos_app/shaders/", $f)),
        )?
    };
}
