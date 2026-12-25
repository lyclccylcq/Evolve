"""有界的单张照片输入。只处理内联 JPEG，不保存原片。"""
import base64
import binascii
import io
import json
import re
import warnings

from anyio import CapacityLimiter, to_thread
from fastapi import HTTPException, Request
from PIL import Image, ImageOps

from . import services as svc

MAX_REQUEST_BYTES = 1024 * 1024
MAX_IMAGE_BYTES = 640 * 1024
MAX_IMAGE_SIDE = 1600
MAX_MESSAGE_CHARS = 4000

# Limit raw bodies as well as decoded RGB buffers. Waiting requests yield to
# ordinary routes. Neither permit is held during a model call or a queue wait.
_uploads = CapacityLimiter(8)
# One RGB conversion at a time on the small host. Pillow validation also
# enters a process-wide warnings context on supported Python versions.
_decoders = CapacityLimiter(1)


async def prepare(request: Request) -> tuple[str, str]:
    async with _uploads:
        body = await read_body(request)
        return await to_thread.run_sync(validate, body, limiter=_decoders)


def check_thread(thread: str) -> None:
    if thread == "coach":
        return
    match = re.fullmatch(r"session-([1-9][0-9]{0,17})", thread)
    if not match:
        raise HTTPException(404, "找不到这段对话")
    svc.get_session(int(match[1]))


async def read_body(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(400, "请发送照片和问题")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, "照片太大，请压缩后重试")
        raw.extend(chunk)
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(400, "照片请求格式错误") from None
    if not isinstance(body, dict) or set(body) - {"message", "image_base64"}:
        raise HTTPException(400, "照片请求格式错误")
    return body


def validate(body: dict) -> tuple[str, str]:
    message = body.get("message", "")
    encoded = body.get("image_base64")
    if not isinstance(message, str) or len(message) > MAX_MESSAGE_CHARS:
        raise HTTPException(400, "问题最多 4000 字")
    if not isinstance(encoded, str) or not encoded:
        raise HTTPException(400, "请附上一张照片")
    if len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
        raise HTTPException(413, "照片太大，请压缩后重试")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(400, "照片格式错误，请重新拍摄") from None
    if not raw:
        raise HTTPException(400, "照片格式错误，请重新拍摄")
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "照片太大，请压缩后重试")

    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("error", module=r"^(?:PIL\.|app\.chat_photo$)")
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                if image.format != "JPEG":
                    raise HTTPException(400, "请发送 JPEG 照片")
                if not (1 <= image.width <= MAX_IMAGE_SIDE and 1 <= image.height <= MAX_IMAGE_SIDE):
                    raise HTTPException(413, "照片分辨率太大，请压缩后重试")
                image.load()
                oriented = ImageOps.exif_transpose(image)
                # 用全新像素容器重编码，原图的 EXIF、位置、注释和色彩配置均不带给模型。
                clean = Image.new("RGB", oriented.size)
                clean.paste(oriented.convert("RGB"))
                output = io.BytesIO()
                clean.save(output, format="JPEG", quality=85, optimize=True)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "照片损坏，请重新拍摄") from None
    jpeg = output.getvalue()
    if len(jpeg) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "照片太大，请压缩后重试")
    return message.strip(), base64.b64encode(jpeg).decode("ascii")
