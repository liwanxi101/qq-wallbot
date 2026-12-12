"""PIL.Image 桩。"""


class Image:
    size = (1, 1)
    height = 1
    width = 1

    def convert(self, *args, **kwargs):
        return self

    def getchannel(self, *args, **kwargs):
        return self

    def getextrema(self):
        return (255, 255)

    def putalpha(self, *args, **kwargs):
        return None

    def save(self, *args, **kwargs):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def open(*args, **kwargs):  # noqa: A001 - 与 Pillow 同名
    raise OSError("PIL 桩不支持解码图片")


def new(*args, **kwargs):
    return Image()
