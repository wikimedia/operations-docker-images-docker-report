import pytest
import requests
import requests_mock

from docker_report.registry.operations import RegistryOperations


@pytest.fixture
def operations() -> RegistryOperations:
    r = RegistryOperations("httpbin.org")
    return r


def test_image_digest(operations):
    """Getting the digest of an image/tag couple works."""
    with requests_mock.Mocker() as m:
        m.head(
            "https://httpbin.org/v2/foobar/manifests/latest",
            headers={"Docker-Content-Digest": "ok"},
            request_headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"},
        )
        assert operations._image_digest("foobar", "latest") == "ok"


def test_image_digest_not_found(operations):
    """Getting the digest for a not existent image raises an exception"""
    with requests_mock.Mocker() as m:
        m.head("https://httpbin.org/v2/foobar/manifests/latest", status_code=404)
        with pytest.raises(requests.exceptions.HTTPError):
            operations._image_digest("foobar", "latest")
