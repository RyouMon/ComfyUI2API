import io

from PIL import Image

from comfyui2api.media.thumbnails import chat_preview, media_digest, output_thumbnail


def test_should_preserve_framing_and_alpha_when_scaling_chat_images(tmp_path):
    path = tmp_path / "wide.png"
    source = Image.new("RGBA", (2048, 1024), (0, 0, 0, 0))
    source.paste("red", (0, 0, 256, 1024))
    source.save(path)
    original = path.read_bytes()
    digest = media_digest(path)
    for variant, size in (("attachment", (384, 192)), ("result", (1024, 512))):
        data = chat_preview(path, variant)
        assert chat_preview(path, variant) is data
        with Image.open(io.BytesIO(data)) as preview:
            assert preview.format == "WEBP" and preview.size == size
            assert preview.getpixel((1, 1))[0] > 230
            assert preview.getpixel((size[0] - 1, 1))[-1] == 0
    assert path.read_bytes() == original
    Image.new("RGB", (20, 30), "green").save(path)
    assert media_digest(path) != digest
    with Image.open(io.BytesIO(chat_preview(path, "result"))) as preview:
        assert preview.size == (20, 30)


def test_should_flatten_transparency_when_previewing_portrait_png(tmp_path):
    file = tmp_path / "preview.png"
    Image.new("RGBA", (4, 7), (0, 0, 0, 0)).save(file)
    before = file.read_bytes()
    with Image.open(io.BytesIO(output_thumbnail(file, "image"))) as image:
        assert image.format == "JPEG" and image.size == (160, 160)
        assert image.getpixel((80, 80)) == (255, 255, 255)
    assert file.read_bytes() == before
