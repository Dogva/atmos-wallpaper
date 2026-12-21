"""Small offscreen OpenGL context for the 3D renderer. One per rendering thread."""

import ctypes as c
import os
import threading
from contextlib import contextmanager

P, I, U, F = c.c_void_p, c.c_int, c.c_uint, c.c_float
local = threading.local()


def bind(library, name, result, *args):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = args
    return function


class WGL:
    def __init__(self):
        lib = self.lib = c.WinDLL("opengl32.dll")
        self.proc = bind(lib, "wglGetProcAddress", P, c.c_char_p)
        self.current = bind(lib, "wglGetCurrentContext", P)
        self.current_dc = bind(lib, "wglGetCurrentDC", P)
        self.use = bind(lib, "wglMakeCurrent", I, P, P)
        user, gdi = c.windll.user32, c.windll.gdi32
        # Never show the helper window. All pixels are drawn into framebuffers.
        window = bind(user, "CreateWindowExW", P, U, c.c_wchar_p, c.c_wchar_p, U, I, I, I, I, P, P, P, P)
        self.window = window(0, "STATIC", "Atmos offscreen", 0x80000000, 0, 0, 1, 1, None, None, None, None)
        self.dc = bind(user, "GetDC", P, P)(self.window)
        desc = (c.c_ubyte * 40)()
        desc[0], desc[2], desc[4], desc[9], desc[23] = 40, 1, 0x24, 32, 24
        fmt = bind(gdi, "ChoosePixelFormat", I, P, P)(self.dc, desc)
        if (
            not self.window
            or not self.dc
            or not fmt
            or not bind(gdi, "SetPixelFormat", I, P, I, P)(self.dc, fmt, desc)
        ):
            raise ValueError("Could not create the 3D graphics surface.")
        self.ctx = bind(lib, "wglCreateContext", P, P)(self.dc)
        if not self.ctx:
            raise ValueError("The graphics driver could not create an OpenGL context.")

    def enter(self):
        old = self.current_dc(), self.current()
        if not self.use(self.dc, self.ctx):
            raise ValueError("OpenGL context unavailable.")
        return old

    def leave(self, old):
        self.use(*old)


class EGL:
    def __init__(self):
        lib = self.lib = c.CDLL("libEGL.so.1")
        self.proc = bind(lib, "eglGetProcAddress", P, c.c_char_p)
        self.display = bind(lib, "eglGetPlatformDisplay", P, U, P, P)(0x31DD, None, None)
        if not bind(lib, "eglInitialize", I, P, P, P)(self.display, None, None):
            raise ValueError("No offscreen EGL display is available.")
        self.use = bind(lib, "eglMakeCurrent", I, P, P, P, P)
        self.current = bind(lib, "eglGetCurrentContext", P)
        self.current_display = bind(lib, "eglGetCurrentDisplay", P)
        self.current_surface = bind(lib, "eglGetCurrentSurface", P, I)
        self.api = bind(lib, "eglQueryAPI", U)
        self.select = bind(lib, "eglBindAPI", I, U)
        old = self.api()
        self.select(0x30A2)
        config, count = P(), I()
        choose = bind(lib, "eglChooseConfig", I, P, P, P, I, P)
        choose(self.display, (I * 5)(0x3033, 1, 0x3040, 8, 0x3038), c.byref(config), 1, c.byref(count))
        self.ctx = bind(lib, "eglCreateContext", P, P, P, P, P)(self.display, config, None, None)
        self.select(old)
        if not self.ctx:
            raise ValueError("Unable to create an EGL context for 3D scenes.")

    def enter(self):
        old = (
            self.api(),
            self.current_display(),
            self.current_surface(0x3059),
            self.current_surface(0x305A),
            self.current(),
        )
        self.select(0x30A2)
        if not self.use(self.display, None, None, self.ctx):
            raise ValueError("Could not activate the 3D renderer.")
        return old

    def leave(self, old):
        self.use(self.display, None, None, None)
        self.select(old[0])
        if old[4]:
            self.use(*old[1:])


class GL:
    def __init__(self):
        self.context = WGL() if os.name == "nt" else EGL()
        with self.current():
            self.bind("GetString", c.c_char_p, U)
            self.bind("GetIntegerv", None, U, P)
            major, minor = I(), I()
            self.GetIntegerv(0x821B, c.byref(major))
            self.GetIntegerv(0x821C, c.byref(minor))
            if (major.value, minor.value) < (3, 3):
                raise ValueError("3D scenes require OpenGL 3.3 or newer. Check the graphics driver.")

            for group in ("Buffers", "Textures", "VertexArrays", "Framebuffers"):
                self.bind("Gen" + group, None, I, P)
                self.bind("Delete" + group, None, I, P)
            for name, args in {
                "Enable": (U,),
                "Disable": (U,),
                "DrawArrays": (U, I, I),
                "DrawArraysInstanced": (U, I, I, I),
                "VertexAttribDivisor": (U, U),
                "DrawElements": (U, I, U, P),
                "BindVertexArray": (U,),
                "BindBuffer": (U, U),
                "BufferData": (U, c.c_ssize_t, P, U),
                "VertexAttribPointer": (U, I, U, c.c_ubyte, I, P),
                "EnableVertexAttribArray": (U,),
                "VertexAttrib4f": (U, F, F, F, F),
                "Clear": (U,),
                "Viewport": (I, I, I, I),
                "Scissor": (I, I, I, I),
                "BindFramebuffer": (U, U),
                "FramebufferTexture2D": (U, U, U, U, I),
                "ActiveTexture": (U,),
                "BindTexture": (U, U),
                "TexParameteri": (U, U, I),
                "TexImage2D": (U, I, I, I, I, I, U, U, P),
                "TexImage3D": (U, I, I, I, I, I, I, U, U, P),
                "TexSubImage2D": (U, I, I, I, I, I, U, U, P),
                "GenerateMipmap": (U,),
                "ReadPixels": (I, I, I, I, U, U, P),
                "BlendFunc": (U, U),
                "DepthMask": (c.c_ubyte,),
                "ShaderSource": (U, I, P, P),
                "CompileShader": (U,),
                "AttachShader": (U, U),
                "LinkProgram": (U,),
                "UseProgram": (U,),
                "DeleteShader": (U,),
                "DeleteProgram": (U,),
                "GetShaderiv": (U, U, P),
                "GetProgramiv": (U, U, P),
                "GetShaderInfoLog": (U, I, P, P),
                "GetProgramInfoLog": (U, I, P, P),
                "Uniform1i": (I, I),
                "Uniform1f": (I, F),
                "Uniform2f": (I, F, F),
                "Uniform3f": (I, F, F, F),
                "Uniform4f": (I, F, F, F, F),
                "UniformMatrix4fv": (I, I, c.c_ubyte, P),
            }.items():
                self.bind(name, None, *args)
            self.bind("CreateShader", U, U)
            self.bind("CreateProgram", U)
            self.bind("GetUniformLocation", I, U, c.c_char_p)
            self.bind("CheckFramebufferStatus", U, U)
            self.programs = {}

    def program(self, vert, frag):
        from pathlib import Path

        key = vert, frag
        if key not in self.programs:

            def check(obj, kind, status):
                ok = I()
                getattr(self, "Get" + kind + "iv")(obj, status, c.byref(ok))
                if not ok.value:
                    error = c.create_string_buffer(2048)
                    getattr(self, "Get" + kind + "InfoLog")(obj, len(error), None, error)
                    raise ValueError(f"{key} {error.value.decode(errors='replace')}")

            program = self.CreateProgram()
            for file, stage in [(vert, 0x8B31), (frag, 0x8B30)]:
                path = Path(__file__).with_name("shaders") / file
                text = path.read_bytes()
                for include in (
                    "common.glsl",
                    "foliage.glsl",
                    "landscape.glsl",
                    "vapor.glsl",
                    "cape.glsl",
                    "station.glsl",
                    "valley.glsl",
                ):
                    marker = f'//#include "{include}"'.encode()
                    if marker in text:
                        text = text.replace(marker, path.with_name(include).read_bytes())
                source = c.c_char_p(text)
                shader = self.CreateShader(stage)
                self.ShaderSource(shader, 1, c.byref(source), None)
                self.CompileShader(shader)
                check(shader, "Shader", 0x8B81)
                self.AttachShader(program, shader)
                self.DeleteShader(shader)
            self.LinkProgram(program)
            check(program, "Program", 0x8B82)
            self.programs[key] = program, {}
        program, locations = self.programs[key]
        self.UseProgram(program)

        def uniform(name, *values):
            if name not in locations:
                locations[name] = self.GetUniformLocation(program, name.encode())
            location = locations[name]
            if location < 0:
                return
            if len(values) == 16:
                self.UniformMatrix4fv(location, 1, 0, (F * 16)(*values))
            elif len(values) == 1 and type(values[0]) in (int, bool):
                self.Uniform1i(location, values[0])
            else:
                getattr(self, f"Uniform{len(values)}f")(location, *values)

        return uniform

    @contextmanager
    def current(self):
        old = self.context.enter()
        try:
            yield
        finally:
            self.context.leave(old)

    def bind(self, name, result, *args):
        symbol = "gl" + name
        addr = self.context.proc(symbol.encode())
        if addr and addr not in (1, 2, 3, P(-1).value):
            func = c.CFUNCTYPE(result, *args)(addr)
        else:
            func = bind(self.context.lib, symbol, result, *args)
        setattr(self, name, func)


def context():
    if not hasattr(local, "gl"):
        local.gl = GL()
    return local.gl
