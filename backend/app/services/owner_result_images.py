"""Private S3 GET for confirmed owner images using a dedicated bucket reader."""

import asyncio
from dataclasses import dataclass
import hashlib
import re

from dotenv import dotenv_values

from app.core.config import ConfigurationError
from app.security.store_access import OwnerUnavailable
from app.services.r2_reader import R2ObjectReader
from app.services.thumbnails import ImageUnavailable


ASSET_TYPES = {
    'sns_final': ('sns', 'image/png', 'png'),
    'app_thumbnail': ('sns', 'image/jpeg', 'jpg'),
    'landing_image': ('landing', 'image/png', 'png'),
}
OBJECT_UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'


@dataclass(frozen=True, repr=False)
class OwnerResultAsset:
    name: str
    object_key: str
    content_type: str
    byte_length: int
    sha256: str

    @classmethod
    def from_row(cls, row, store_id, job_id):
        name = row['asset_name']
        if name not in ASSET_TYPES:
            raise OwnerUnavailable()
        channel, mime, extension = ASSET_TYPES[name]
        prefix = f'stores/{store_id}/ad-jobs/{job_id}/revisions/'
        path = re.escape(prefix) + rf'[1-9][0-9]{{0,9}}/{channel}/[1-5]/{OBJECT_UUID}\.{extension}'
        if (row['content_type'] != mime or re.fullmatch(path, row['object_key']) is None
                or not 0 < row['byte_length'] <= 32 * 1024 * 1024
                or re.fullmatch('[0-9a-f]{64}', row['sha256']) is None):
            raise OwnerUnavailable()
        return cls(name, row['object_key'], mime, row['byte_length'], row['sha256'])


@dataclass(frozen=True, repr=False)
class _BucketReadCredentials:
    object_key: str
    access_key_id: str
    secret_access_key: str
    session_token: None = None
    expires_at: None = None


class OwnerResultImages:
    def __init__(self, reader, access_key_id, secret_access_key):
        if (not re.fullmatch('[A-Za-z0-9]{16,128}', access_key_id or '')
                or not re.fullmatch('[!-~]{16,256}', secret_access_key or '')):
            raise ConfigurationError('Dedicated R2 image reader credentials are required.')
        self.reader = reader
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.in_flight = asyncio.Semaphore(2)

    async def get(self, asset):
        credentials = _BucketReadCredentials(asset.object_key, self.access_key_id, self.secret_access_key)
        try:
            async with self.in_flight:
                body = await self.reader.read(asset, credentials, remaining_seconds=5)
        except ImageUnavailable:
            raise OwnerUnavailable() from None
        magic = b'\x89PNG\r\n\x1a\n' if asset.content_type == 'image/png' else b'\xff\xd8\xff'
        if (len(body) != asset.byte_length or not body.startswith(magic)
                or hashlib.sha256(body).hexdigest() != asset.sha256):
            raise OwnerUnavailable()
        return body


def configure_owner_result_images(path):
    values = dotenv_values(path, encoding='utf-8', interpolate=False)
    expected = {'R2_ENDPOINT', 'R2_BUCKET', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY'}
    if set(values) != expected or not all(values.values()) or values['R2_BUCKET'] == 'quokka-dev-store-thumbnails':
        raise ConfigurationError('A dedicated private result bucket and reader settings are required.')
    try:
        reader = R2ObjectReader(values['R2_ENDPOINT'], values['R2_BUCKET'])
    except ValueError:
        raise ConfigurationError('The R2 result bucket endpoint is invalid.') from None
    return OwnerResultImages(reader, values['R2_ACCESS_KEY_ID'], values['R2_SECRET_ACCESS_KEY'])
