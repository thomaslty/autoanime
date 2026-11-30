"""GET /api/images/{site}/{path}: a cover or poster from the app's own disk, fetched from its site the first time."""
from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.api.shapes import ApiError
from app.services import images

router = APIRouter(prefix="/api/images")


@router.get("/{site}/{path:path}")
async def get_image(site: str, path: str):
    dest = await images.fetch(site, path)
    if dest is None:
        raise ApiError("not_found", 404)
    return FileResponse(dest, media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"})
