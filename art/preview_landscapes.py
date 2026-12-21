"""Build the three starter landscapes as one offline WebGL 2 preview."""

import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHADERS = ROOT / "atmos_app/shaders"
ART = ROOT / "assets/wallpapers"


def shader(name):
    # Use the exact desktop fragment sources in the browser, with ES precision.
    source = (SHADERS / name).read_text()
    source = re.sub(r'//#include "(\w+\.glsl)"', lambda m: (SHADERS / m[1]).read_text(), source)
    return source.replace(
        "#version 330 core", "#version 300 es\nprecision highp float;\nprecision highp int;"
    )


def build():
    library = json.loads((ROOT / "assets/scenes.json").read_text())
    configs = []
    for key, filename in [("ember-cape", "cape"), ("last-train", "station"), ("far-side", "valley")]:
        scene = library[key]
        layer = next(l for l in scene["layers"] if l["type"] == "landscape")
        fragment = shader(filename + ".frag")
        fields = dict.fromkeys(re.findall(r"\bshow_(\w+)", fragment), True)
        configs.append(
            {
                "name": scene["name"],
                "weather": scene["weather"],
                "speed": layer.get("speed", 1),
                "effects": {name: layer.get(name, True) for name in fields},
                "source": fragment,
                "image": base64.b64encode((ART / layer["image"]).read_bytes()).decode(),
            }
        )
    template = Path(__file__).with_name("landscapes.html.in").read_text()
    out = ROOT / "dist/previews/landscapes.html"
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(template.replace("/*SCENES*/[]", json.dumps(configs)))
    print(out)


if __name__ == "__main__":
    build()
