"""Create the existing MAVI brand symbol as installable app icons."""

from io import BytesIO
from PIL import Image, ImageDraw


def icon(size):
    supersample = 3
    resolution = size * supersample
    image = Image.new("RGB", (resolution, resolution), "#0a1828")
    draw = ImageDraw.Draw(image)
    inset = resolution * 0.12
    draw.rounded_rectangle(
        (inset, inset, resolution - inset, resolution - inset),
        radius=resolution * 0.18,
        fill="#122f40",
        outline="#376176",
        width=max(1, int(resolution * 0.006)),
    )
    scale = resolution * 0.56 / 42
    offset = resolution * 0.22

    def polygon(points, color):
        draw.polygon(
            [(offset + x * scale, offset + y * scale) for x, y in points], fill=color
        )

    polygon(
        [
            (4, 33),
            (4, 10),
            (10, 7),
            (21, 19),
            (32, 7),
            (38, 10),
            (38, 33),
            (31, 36),
            (31, 19),
            (21, 30),
            (11, 19),
            (11, 36),
        ],
        "#7c99ff",
    )
    polygon([(4, 10), (10, 7), (21, 19), (32, 7), (38, 10), (21, 30)], "#65efd2")
    polygon([(4, 10), (4, 33), (11, 36), (11, 18)], "#b0fff0")
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()
