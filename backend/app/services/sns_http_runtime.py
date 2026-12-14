"""Explicit server-side connection for the internal LLM SNS endpoints."""

import argparse
import asyncio
from dataclasses import dataclass, field
import json
from pathlib import Path
import ssl

from app.core.config import ConfigurationError, _read_environment
from app.services.r2_reader import _private_request
from app.services.sns_http import (
    SNSHTTPAdapter, service_token, sns_http_client, sns_json_response, sns_origin,
)
from app.services.sns_publication import PublicationError, require


@dataclass(frozen=True)
class SNSHTTPConnection:
    origin: str
    ssl_context: ssl.SSLContext = field(repr=False)
    _token: str = field(repr=False)

    async def token_provider(self):
        return self._token

    def adapter(self, *, prepare_source, validate_prepare_request, decode_prepare_response,
                reserve_prepare_call=None):
        return SNSHTTPAdapter(
            self.origin,
            token_provider=self.token_provider,
            ssl_context=self.ssl_context,
            prepare_source=prepare_source,
            validate_prepare_request=validate_prepare_request,
            decode_prepare_response=decode_prepare_response,
            reserve_prepare_call=reserve_prepare_call,
        )


def load_sns_http_connection(env_file=None, environ=None):
    values = _read_environment(env_file, environ)
    origin = sns_origin(values.get('SNS_LLM_ORIGIN'))
    token = service_token(values.get('LLM_SERVICE_TOKEN'))
    ca_file = values.get('SNS_LLM_CA_FILE')
    require(isinstance(ca_file, str) and bool(ca_file.strip()) and Path(ca_file).is_absolute(),
            'INVALID_PUBLICATION_CONFIGURATION')
    try:
        ssl_context = ssl.create_default_context(cafile=ca_file)
    except (OSError, ValueError):
        raise PublicationError('INVALID_PUBLICATION_CONFIGURATION') from None
    return SNSHTTPConnection(origin, ssl_context, token)


async def check_sns_llm_connection(connection, *, transport=None):
    """Check the development proxy with Meta credentials intentionally unset."""
    marker = _private_request.set(True)
    try:
        async with sns_http_client(10, connection.ssl_context, transport) as client:
            async def get(path, status, *, token=None):
                headers = {'Accept': 'application/json', 'Accept-Encoding': 'identity'}
                if token is not None:
                    headers['Authorization'] = 'Bearer ' + token
                async with asyncio.timeout(10):
                    async with client.stream('GET', connection.origin + path, headers=headers) as response:
                        require(response.status_code == status, 'SNS_LLM_CHECK_FAILED')
                        return await sns_json_response(response, 65536)

            health = await get('/health', 200)
            require(health.get('status') == 'ok', 'SNS_LLM_CHECK_FAILED')
            unauthorized = await get('/instagram/limit', 401)
            error = unauthorized.get('error')
            require(isinstance(error, dict) and error.get('code') == 'UNAUTHORIZED',
                    'SNS_LLM_CHECK_FAILED')
            unavailable = await get('/instagram/limit', 503, token=await connection.token_provider())
            error = unavailable.get('error')
            require(isinstance(error, dict) and error.get('code') == 'SERVICE_UNAVAILABLE',
                    'SNS_LLM_CHECK_FAILED')
    finally:
        _private_request.reset(marker)

    return {'health': 200, 'limit_without_token': 401, 'limit_with_token': 503}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Check the development LLM SNS proxy with Meta credentials unset.')
    parser.add_argument('--env-file', type=Path, help='Optional private file; process variables take precedence')
    args = parser.parse_args(argv)
    try:
        connection = load_sns_http_connection(args.env_file)
        result = asyncio.run(check_sns_llm_connection(connection))
    except ConfigurationError:
        code = 'INVALID_PUBLICATION_CONFIGURATION'
    except PublicationError as error:
        code = error.code
    except KeyboardInterrupt:
        return 130
    except Exception:
        code = 'SNS_LLM_CHECK_FAILED'
    else:
        print(json.dumps({'status': 'passed', **result}))
        return 0
    print(json.dumps({'status': 'failed', 'code': code}))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
