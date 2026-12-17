"""Explicit single-binding v6z6 assembly from approved, already-open resources.

Resource/authority providers are mandatory. This factory neither opens a
shared database nor manufactures current store data or Image approval.
"""
from app.services.ad_execution import ExecutionError
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_producer import assemble_verified_worker
from app.services.service_http import ServiceHTTP
from app.services.v6z6_image_http import NativeHTTPRoute
from app.services.v6z6_native_bridge import NativeImageBridge
from app.services.v6z6_validation import ImageLimits, V6SourceResolver


async def assemble_native_worker(repository, llm_http, llm_credentials, image_http,
                                 image_route, image_credentials, source_reader,
                                 current_input_reader, business_projection,
                                 saved_brief_reader, storage, *, limits, remaining,
                                 intake_manifest, intake_sha256, image_approved):
    if (type(repository) is not V6ExecutionRepository or repository.target_binding is None
            or type(llm_http) is not ServiceHTTP or type(image_http) is not ServiceHTTP
            or type(image_route) is not NativeHTTPRoute
            or image_route.binding != repository.target_binding
            or type(limits) is not ImageLimits or image_approved is not True):
        raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
    guard = V6SourceResolver(image_route.binding, source_reader, current_input_reader, limits)
    native = NativeImageBridge(image_http, image_route, image_credentials, guard,
        current_input_reader, business_projection, saved_brief_reader, limits)
    return await assemble_verified_worker(repository, llm_http, llm_credentials,
        source_reader, current_input_reader, native.callbacks(image_approved=image_approved),
        storage, limits=limits, remaining=remaining,
        image_intake_manifest=intake_manifest, image_intake_sha256=intake_sha256)
