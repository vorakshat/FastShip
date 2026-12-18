from datetime import datetime, timezone
from uuid import UUID

from redis.asyncio import Redis

from app.config import database_settings

OTP_TTL_SECONDS = 60 * 60 * 72  # 72 hours

_token_blacklist = Redis(
    host=database_settings.REDIS_HOST,
    port=database_settings.REDIS_PORT,
    db=0,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
)

_shipment_verification_codes = Redis(
    host=database_settings.REDIS_HOST,
    port=database_settings.REDIS_PORT,
    db=1,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
)

async def add_jti_to_blacklist(jti: str, exp: int | None = None) -> None:
    if exp is not None:
        ttl = max(int(exp - datetime.now(timezone.utc).timestamp()), 1)
        await _token_blacklist.set(jti, "blacklisted", ex=ttl)
    else:
        await _token_blacklist.set(jti, "blacklisted", ex=60 * 60 * 24)

async def is_jti_blacklisted(jti: str) -> bool:
    return bool(await _token_blacklist.exists(jti))

async def add_shipment_verification_code(id: UUID, code: int) -> None:
    await _shipment_verification_codes.set(str(id), str(code), ex=OTP_TTL_SECONDS)

async def get_shipment_verification_code(id: UUID) -> str | None:
    return await _shipment_verification_codes.get(str(id))

async def delete_shipment_verification_code(id: UUID) -> None:
    await _shipment_verification_codes.delete(str(id))