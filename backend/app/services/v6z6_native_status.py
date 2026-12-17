"""Validate the Image-owned native_return_v1 status before using its receipt.

The Image worker verifies its private response/label files before publishing the
normalized status. Backend has no copy of those private files; this module does
not claim to independently revalidate their bytes.
"""
from copy import deepcopy
from dataclasses import dataclass
import hashlib

from app.services.ad_execution import (Binding, ExecutionError, IMAGE_NAMES,
                                       Observation, RevisionBinding, image_artifacts)
from app.services.image_candidate import image_json_sha256
from app.services.llm_client import _json
from app.services.service_http import json_bytes
from app.services.v6z6_image_http import NativeHTTPRoute, PROFILE


_ASSET_CHANNEL = {name: 'landing' if name.startswith('landing') else 'sns' for name in IMAGE_NAMES}
_NATIVE_FILES = {
    'sns': {'final.png', 'base-art.png', 'artwork.svg', 'information.svg',
            'information-fields.json', 'app-512.jpg'},
    'landing': {'landing.png', 'landing-result.json'},
}
_NATIVE_STATES = {'pending', 'running', 'cancel_requested', 'rendered',
                  'hold', 'failed', 'interrupted', 'cancelled'}


@dataclass(frozen=True, repr=False)
class NativeStatusGuard:
    route: NativeHTTPRoute
    request: dict
    brief_body: bytes
    expected_attempts: dict

    def __post_init__(self):
        try:
            self.route.__post_init__()
            if (type(self.request) is not dict or type(self.brief_body) is not bytes
                    or not 0 < len(self.brief_body) <= 65536
                    or type(self.expected_attempts) is not dict
                    or self.expected_attempts != {'sns': 1, 'landing': 1}
                    or self.request['binding'] != self.route.input_binding):
                raise ValueError()
            body = _json(self.brief_body)
            if type(body) is not dict or type(body.get('brief')) is not dict:
                raise ValueError()
            json_bytes(self.request, 16 * 1024 * 1024)
        except Exception:
            raise ExecutionError('V6_NATIVE_STATUS_CONFIGURATION_REJECTED') from None

    @property
    def intake_owner_sha256(self):
        return image_json_sha256(self.request['job'])

    @property
    def receipt_owner_sha256(self):
        # native_binding.material adds design_brief before the X-050 receipt.
        # The intake provenance remains the digest of the plain job object.
        return image_json_sha256({**self.request['job'],
                                  'design_brief': _json(self.brief_body)['brief']})

    @property
    def prepared_sha256(self):
        return hashlib.sha256(json_bytes(self.request['prepared'], 32768, sort_keys=True)).hexdigest()

    def validate(self, binding, value):
        """Synchronous V6ImageHTTP callback; no mutable cross-request cache."""
        try:
            if (type(binding) is not RevisionBinding or binding != self.route.binding
                    or type(value) is not dict or value.get('retry_safe') is not False
                    or value.get('image_job_id') != str(binding.image_job_id)
                    or type(value.get('image_revision')) is not int
                    or value['image_revision'] != binding.image_revision):
                raise ValueError()
            status = value.get('status')
            receipt = value.get('receipt')
            if receipt is None:
                if (status not in ('accepted', 'running', 'unknown', 'failed', 'hold', 'cancelled',
                                   'interrupted', 'execution_unknown', 'outcome_unknown', 'unverified_delivery')
                        or value.get('content') is not None or value.get('native_sns_sha256') is not None):
                    raise ValueError()
                return True
            if (status not in ('rendered', 'partial') or value.get('rendition') != PROFILE
                    or value.get('runtime_sha256') != self.route.worker_sha256
                    or value.get('simulated_transport') is not False
                    or value.get('binding') != self.route.input_binding
                    or value.get('brief_body_sha256') != hashlib.sha256(self.brief_body).hexdigest()
                    or value.get('prepared_sha256') != self.prepared_sha256
                    or value.get('intake_owner_sha256') != self.intake_owner_sha256
                    or type(receipt) is not dict or type(value.get('content')) is not dict):
                raise ValueError()
            rb = receipt['binding']
            expected = {
                'backend_store_id': str(binding.store_id), 'backend_job_id': str(binding.job_id),
                'input_snapshot_sha256': image_json_sha256(self.request['snapshot']),
                'photo_asset_id': str(binding.source_asset_id), 'source_sha256': binding.source_sha256,
                'image_job_id': str(binding.image_job_id), 'image_revision': binding.image_revision,
                'image_parent_job_id': None,
                'engine_version': binding.engine.version,
                'engine_package_sha256': binding.engine.package_sha256,
                'owner_sha256': self.receipt_owner_sha256,
            }
            if type(rb) is not dict or any(rb.get(key) != item or type(rb.get(key)) is not type(item)
                                                for key, item in expected.items()):
                raise ValueError()
            if (receipt.get('image_status') != status
                    or receipt.get('storage_confirmation') != 'not_observed'):
                raise ValueError()
            channels, assets = receipt['channels'], receipt['assets']
            content = value['content']
            if (type(channels) is not dict or set(channels) != {'sns', 'landing', 'thumbnail'}
                    or type(assets) is not dict or not assets or not set(assets) <= set(IMAGE_NAMES)
                    or type(content.get('channels')) is not dict or content.get('post_ready') is not False
                    or content.get('post_block_reason') != 'BRIEF_REQUIRES_BACKEND_VALIDATION'
                    or content.get('job_id') != str(binding.image_job_id)
                    or type(content.get('revision')) is not int
                    or content['revision'] != binding.image_revision
                    or content.get('status') != status
                    or content.get('product') != self.request['job']['product']
                    or content.get('business') != self.request['job']['business']
                    or content.get('design_brief') != _json(self.brief_body)['brief']):
                raise ValueError()
            rendered = set()
            for channel in ('sns', 'landing'):
                state = channels[channel]
                if (type(state) is not dict or state.get('status') not in _NATIVE_STATES
                        or type(state.get('attempt')) is not int
                        or state['attempt'] != self.expected_attempts[channel]):
                    raise ValueError()
                if state['status'] == 'rendered':
                    rendered.add(channel)
                    copy = content['channels'][channel]
                    keys = ('copy', 'concept') if channel == 'sns' else ('copy', 'concept', 'alt')
                    if (type(copy) is not dict or copy.get('copy_scope') != 'original_engine_label'
                            or any(type(copy.get(key)) is not str or not copy[key].strip() for key in keys)):
                        raise ValueError()
                    # The native Landing label carries structured design JSON.
                    # Preserve that producer-owned object; do not coerce it into
                    # copy text or duplicate the Image design schema here.
                    if channel == 'landing' and (type(copy.get('design')) is not dict
                                                or not copy['design']):
                        raise ValueError()
            if not rendered or (status == 'rendered' and rendered != {'sns', 'landing'}):
                raise ValueError()
            thumb = channels['thumbnail']
            if (type(thumb) is not dict or thumb.get('status') != channels['sns']['status']
                    or type(thumb.get('attempt')) is not int
                    or thumb['attempt'] != self.expected_attempts['sns']):
                raise ValueError()
            by_channel = {'sns': {}, 'landing': {}}
            for name, meta in assets.items():
                channel = _ASSET_CHANNEL[name]
                asset_channel = 'thumbnail' if name == 'app-512.jpg' else channel
                if (channel not in rendered or type(meta) is not dict
                        or meta.get('channel') != asset_channel or type(meta.get('attempt')) is not int
                        or meta['attempt'] != self.expected_attempts[channel]):
                    raise ValueError()
                by_channel[channel][name] = meta
            for channel in rendered:
                if set(by_channel[channel]) != _NATIVE_FILES[channel]:
                    raise ValueError()
                image_artifacts(channel, by_channel[channel])
            if 'sns' in rendered:
                if value.get('native_sns_sha256') != assets['final.png']['sha256']:
                    raise ValueError()
            elif value.get('native_sns_sha256') is not None:
                raise ValueError()
            return True
        except Exception:
            raise ExecutionError('V6_NATIVE_STATUS_REJECTED') from None

    def observation(self, binding, value):
        """Only a verified rendered channel becomes a storable observation."""
        from uuid import uuid5
        if type(binding) is not Binding or binding.revision_binding() != self.route.binding:
            raise ExecutionError('V6_NATIVE_STATUS_REJECTED')
        self.validate(self.route.binding, value)
        receipt = value.get('receipt')
        if receipt is None or receipt['channels'][binding.channel]['status'] != 'rendered':
            return Observation(binding, 'unknown', uuid5(binding.dispatch_id, 'native-status-unconfirmed'))
        if binding.attempt != self.expected_attempts[binding.channel]:
            raise ExecutionError('V6_NATIVE_STATUS_REJECTED')
        files = {name: deepcopy(meta) for name, meta in receipt['assets'].items()
                 if _ASSET_CHANNEL[name] == binding.channel}
        artifacts = image_artifacts(binding.channel, files)
        proof = hashlib.sha256(json_bytes(receipt, 128 * 1024, sort_keys=True)).hexdigest()
        return Observation(binding, 'rendered', uuid5(binding.dispatch_id, proof), artifacts)
