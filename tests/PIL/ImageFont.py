"""PIL.ImageFont 桩。"""


class FreeTypeFont:
    pass


class ImageFont:
    pass


def truetype(*args, **kwargs):
    return FreeTypeFont()


def load_default(*args, **kwargs):
    return ImageFont()
