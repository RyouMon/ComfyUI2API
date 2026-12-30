import io

from PIL import Image

from comfyui2api.media.thumbnails import output_thumbnail


def test_should_flatten_transparency_when_previewing_portrait_png(tmp_path):
    file = tmp_path / "preview.png"
    Image.new("RGBA", (4, 7), (0, 0, 0, 0)).save(file)
    before = file.read_bytes()
    with Image.open(io.BytesIO(output_thumbnail(file, "image"))) as image:
        assert image.format == "JPEG" and image.size == (160, 160)
        assert image.getpixel((80, 80)) == (255, 255, 255)
    assert file.read_bytes() == before
