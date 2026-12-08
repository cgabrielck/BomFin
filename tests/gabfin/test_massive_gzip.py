import gzip
import io
import pytest
from gabfin.providers.massive.rest import decode_response, MassiveRestError


def test_gzip_decodes_and_rejects_expansion_over_limit():
    assert decode_response(io.BytesIO(gzip.compress(b'{"results":[]}')), 'gzip', max_bytes=100) == {'results':[]}
    with pytest.raises(MassiveRestError):
        decode_response(io.BytesIO(gzip.compress(b' ' * 101)), 'gzip', max_bytes=100)
    with pytest.raises(MassiveRestError):
        decode_response(io.BytesIO(b'broken'), 'gzip', max_bytes=100)
