"""Consume Image-owned decoders; never define an Image HTTP/receipt contract."""
import asyncio
from copy import deepcopy
from dataclasses import dataclass
from importlib.metadata import version

from app.services.ad_execution import Artifact, Binding, ExecutionError, RevisionBinding, prepare_input, snapshot_hash
from app.services.execution_producer import PreparedExecution
from app.services.llm_ad_stages import SNSPostImage
from app.services.service_http import budget, json_bytes


class CurrentInputChanged(ExecutionError):
    """A completed current-source read proved a difference, not an I/O failure."""
    def __init__(self):
        super().__init__('V6_CURRENT_INPUT_CHANGED')


class SNSReceiptRejected(ExecutionError):
    """Pure receipt/bytes validation proved rejection before any Post send."""
    def __init__(self):
        super().__init__('POST_IMAGE_NOT_ELIGIBLE')


def approved_featured_description(submission):
    """Bind the existing optional description to the trusted Image facts.

    Older prepared inputs without description keep their original bytes. When
    opted in, the full text must match the approved source; it is never shortened,
    normalized or reconstructed from a generated Brief.
    """
    if submission is None:
        return None
    try:
        if type(submission) is not dict:
            raise ValueError()
        prepared = submission.get('prepared')
        if prepared is None:
            return None
        featured = prepared['today']['featured']
        if type(featured) is not dict:
            raise ValueError()
        if 'description' not in featured:
            return None
        facts = submission['job']['facts']
        if type(facts) is not str or featured['description'] != facts:
            raise ValueError()
        return facts
    except (KeyError, TypeError, ValueError):
        raise ExecutionError('SOURCE_BINDING_REJECTED') from None


def approved_store_intro(submission):
    """Preserve optional approved store intro without altering older submissions."""
    if submission is None:
        return None
    try:
        if type(submission) is not dict:
            raise ValueError()
        prepared = submission.get('prepared')
        if prepared is None:
            return None
        store = prepared['store']
        if type(store) is not dict:
            raise ValueError()
        if 'intro' not in store:
            return None
        intro = store['intro']
        if type(intro) is not str or not intro.strip() or len(intro) > 50:
            raise ValueError()
        return intro
    except (KeyError, TypeError, ValueError):
        raise ExecutionError('SOURCE_BINDING_REJECTED') from None


def prepare_v6_input(snapshot, submission=None):
    return prepare_input(
        snapshot,
        featured_description=approved_featured_description(submission),
        store_intro=approved_store_intro(submission),
    )


@dataclass(frozen=True, repr=False)
class ReceiptBoundSNS:
    """A request-owned Post image and producer verifier created after receipt."""
    image: SNSPostImage
    verify_image: object

    def __post_init__(self):
        if type(self.image) is not SNSPostImage or not callable(self.verify_image):
            raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE')

    def __iter__(self):
        # Preserve existing explicit image, verifier unpacking without a global
        # mutable receipt registry or verifier shared between worker operations.
        yield self.image
        yield self.verify_image


@dataclass(frozen=True, repr=False)
class ImageLimits:
    max_width: int
    max_height: int
    max_pixels: int

    def __post_init__(self):
        if any(type(v) is not int or v <= 0 for v in (
                self.max_width, self.max_height, self.max_pixels)) or self.max_pixels > 50_000_000:
            raise ExecutionError('INVALID_IMAGE_CONFIGURATION')


def _image_packages():
    try:
        if (version('quokka-image-validation'), version('quokka-image-post-validation'),
                version('Pillow')) != ('0.1.0rc1', '0.1.0rc1', '11.1.0'):
            raise ValueError()
        from quokka_image_validation import verify_bytes
        from quokka_image_post_validation import confirmed_sns_verifier
        return verify_bytes, confirmed_sns_verifier
    except (ImportError, ValueError):
        raise ExecutionError('IMAGE_CONTRACT_REQUIRED') from None


class V6SourceResolver:
    """Wrap trusted, currently authorized reads without expanding executor grants.

    resolve returns PreparedExecution; current_input returns the current selected
    store/menu/business projection in the existing LLM request format. Both must
    read approved sources, not echo a caller's frozen JSON. No DB role, endpoint,
    or fallback for the current-input read is invented in this module.
    """
    def __init__(self, binding, resolve, current_input, limits):
        if (type(binding) is not RevisionBinding or not callable(resolve)
                or not callable(current_input) or type(limits) is not ImageLimits):
            raise ExecutionError('SOURCE_BINDING_REJECTED')
        binding.__post_init__()
        limits.__post_init__()
        self.binding, self.resolve, self.current_input, self.limits = binding, resolve, current_input, limits

    async def __call__(self, binding, *, purpose, remaining):
        if binding != self.binding or purpose not in ('read', 'generate'):
            raise ExecutionError('SOURCE_BINDING_REJECTED')
        try:
            seconds = budget(remaining)
            end = asyncio.get_running_loop().time() + seconds
            async with asyncio.timeout(seconds):
                source = deepcopy(await self.resolve(binding, purpose=purpose, remaining=seconds))
                if (type(source) is not PreparedExecution or type(source.can_generate) is not bool
                        or (purpose == 'generate' and not source.can_generate)):
                    raise ValueError()
                record, photo = source.record, source.photo_asset
                snapshot = record['input_snapshot']
                if (record['id'] != str(binding.job_id) or record['store_id'] != str(binding.store_id)
                        or snapshot['store']['id'] != str(binding.store_id)
                        or snapshot_hash(snapshot) != binding.snapshot_sha256
                        or photo['id'] != str(binding.source_asset_id)
                        or photo['store_id'] != str(binding.store_id) or photo['sha256'] != binding.source_sha256
                        or photo['content_type'] not in ('image/jpeg', 'image/png')
                        or type(photo['byte_length']) is not int or not 0 < photo['byte_length'] <= 10*1024*1024
                        or type(source.photo_bytes) is not bytes or len(source.photo_bytes) != photo['byte_length']
                        or type(photo['width']) is not int or not 0 < photo['width'] <= self.limits.max_width
                        or type(photo['height']) is not int or not 0 < photo['height'] <= self.limits.max_height
                        or photo['width'] * photo['height'] > self.limits.max_pixels):
                    raise ValueError()
                frozen = prepare_v6_input(snapshot, source.submission)
                if purpose == 'generate':
                    current = await self.current_input(binding, purpose=purpose,
                        remaining=max(0, end-asyncio.get_running_loop().time()))
                    # Encoding preserves int/bool distinctions. No normalization,
                    # truncation, synthetic business data or stale-input fallback.
                    if json_bytes(current, 32768, sort_keys=True) != json_bytes(frozen, 32768, sort_keys=True):
                        raise CurrentInputChanged()
                # A trusted resolver must separately authorize reads. Disallowing
                # new generation does not erase evidence or prohibit recovery of
                # the same immutable input under an approved read-only window.
                verify_bytes, _ = _image_packages()
                from PIL import ImageFile
                if ImageFile.LOAD_TRUNCATED_IMAGES:
                    raise ValueError()
                verify_bytes(photo, source.photo_bytes, content_type=photo['content_type'],
                             content_length=photo['byte_length'])
                if asyncio.get_running_loop().time() >= end:
                    raise TimeoutError()
                return source
        except asyncio.CancelledError:
            raise
        except CurrentInputChanged:
            raise
        except Exception:
            raise ExecutionError('SOURCE_BINDING_REJECTED') from None


def receipt_bound_sns(binding, artifact, body, engine, receipt, *, owner_sha256, limits):
    """Return an owned SNS input and its actual producer verifier for one Post.

    The caller must supply a freshly authorized current binding and an already
    integrity-checked Image delivery receipt, not raw status JSON. Receipt
    verification does not authorize a job, prove current approval, or verify the
    engine copy's origin; the approved Image handoff must establish those first.
    No shared/global verifier cache can retain another job's receipt.
    """
    # Package/configuration availability is not proof of an invalid input.
    _, factory = _image_packages()
    try:
        if (type(binding) is not Binding or type(artifact) is not Artifact
                or type(body) is not bytes or type(limits) is not ImageLimits
                or type(engine) is not dict or set(engine) != {'sns_copy', 'sns_concept'}
                or any(type(v) is not str or not v.strip() for v in engine.values())):
            raise ValueError()
        limits.__post_init__()
        binding.__post_init__()
        artifact.__post_init__()
        json_bytes(engine, 16384)
        verify = factory(deepcopy(binding), deepcopy(receipt), owner_sha256=owner_sha256,
            max_width=limits.max_width, max_height=limits.max_height, max_pixels=limits.max_pixels)
        if verify(binding, artifact, body) is not True:
            raise ValueError()
        # Recheck the producer callback on the exact Post input, including an
        # independently owned artifact. Its exceptions never expose payloads.
        def verify_image(actual_binding, actual_artifact, actual_body):
            try:
                if verify(actual_binding, actual_artifact, actual_body) is not True:
                    raise ValueError()
                return True
            except (ValueError, KeyError, TypeError, AttributeError):
                raise SNSReceiptRejected() from None
            except Exception:
                raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE') from None
        return ReceiptBoundSNS(SNSPostImage(deepcopy(binding), deepcopy(artifact), body, deepcopy(engine)), verify_image)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SNSReceiptRejected() from None
    except Exception:
        raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE') from None
