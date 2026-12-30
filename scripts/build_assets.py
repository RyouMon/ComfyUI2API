"""Include the source checkout's frozen templates and offline preview in wheels."""
from pathlib import Path

from setuptools.command.build_py import build_py


class BuildWithAssets(build_py):
    def run(self):
        super().run()
        if self.editable_mode:
            return
        package = Path(self.build_lib) / "comfyui2api"
        for folder, dest, files in [
            ("workflow", "assets/default", ["API模板.json", "原始工作流.json"]),
            ("docs/api-design", "preview/static", ["index.html", "design.html"]),
            ("docs/api-reference/volcengine-ark/vendor", "preview/static/vendor",
             ["LICENSE", "NOTICE", "swagger-ui-bundle.js", "swagger-ui.css"]),
        ]:
            destination = package / dest
            self.mkpath(str(destination))
            for filename in files:
                self.copy_file(str(Path(folder) / filename), str(destination / filename))
