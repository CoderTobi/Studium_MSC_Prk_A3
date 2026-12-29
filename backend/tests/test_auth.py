import datetime
import json
import time
import urllib.request
import urllib.response
from email.message import Message
from io import BytesIO

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from fakes import FakeClock, make_jwt

from shopping_list.auth import (
    DEBUG_UID,
    FirebaseTokenAuthenticator,
    PublicKeyCache,
    UnverifiedTokenAuthenticator,
    build_authenticator,
    fetch_firebase_certs,
    is_valid_uid,
    resolve_project_id,
)
from shopping_list.config import ConfigError, Settings
from shopping_list.errors import ApiError, ErrorCode

PROJECT = "test-project"


def assert_unauthenticated(authenticator, authorization):
    with pytest.raises(ApiError) as caught:
        authenticator.authenticate(authorization)
    assert caught.value.code == ErrorCode.UNAUTHENTICATED


# --- uid ---


@pytest.mark.parametrize("uid", ["a", "alice", "Zk3bQ9XwYfUj1LmN0pRsTuVwXy12"])
def test_valid_uid(uid):
    assert is_valid_uid(uid)


@pytest.mark.parametrize(
    "uid",
    ["", None, 123, ["alice"], "victim/items/x", "/", ".", "..", "__reserved__", "a" * 2000],
)
def test_uid_that_is_unsafe_as_document_id(uid):
    assert not is_valid_uid(uid)


# --- Debug mode ---


@pytest.mark.parametrize("claim", ["sub", "user_id"])
def test_debug_mode_reads_the_uid_from_the_token(claim):
    authenticator = UnverifiedTokenAuthenticator()

    assert authenticator.authenticate(f"Bearer {make_jwt({claim: 'alice'})}") == "alice"
    assert authenticator.authenticate(f"Bearer {make_jwt({claim: 'bob'})}") == "bob"


def test_debug_mode_without_token():
    assert UnverifiedTokenAuthenticator().authenticate(None) == DEBUG_UID
    assert is_valid_uid(DEBUG_UID)


@pytest.mark.parametrize(
    "authorization",
    [
        "Bearer",
        "Bearer ",
        "Bearer garbage",
        "Bearer a.b.c",
        "Basic YWxpY2U6c2VjcmV0",
        f"Bearer {make_jwt({})}",
        f"Bearer {make_jwt(['alice'])}",
        f"Bearer {make_jwt({'sub': 42})}",
        f"Bearer {make_jwt({'sub': 'victim/items/x'})}",
    ],
)
def test_debug_mode_rejects_unusable_tokens(authorization):
    assert_unauthenticated(UnverifiedTokenAuthenticator(), authorization)


# --- Public keys ---


class Fetcher:
    """Replaces the download of Google's public keys."""

    def __init__(self, certs, max_age=3600):
        self.certs = certs
        self.max_age = max_age
        self.calls = 0
        self.error = None

    def __call__(self):
        self.calls += 1
        if self.error:
            raise self.error
        return dict(self.certs), self.max_age


def test_keys_are_cached():
    fetcher = Fetcher({"key1": "cert1", "key2": "cert2"})
    cache = PublicKeyCache(fetcher, FakeClock())

    assert cache.get("key1") == "cert1"
    assert cache.get("key2") == "cert2"
    assert fetcher.calls == 1


def test_keys_are_fetched_again_after_the_max_age():
    clock, fetcher = FakeClock(), Fetcher({"key1": "old"}, max_age=3600)
    cache = PublicKeyCache(fetcher, clock)
    cache.get("key1")
    fetcher.certs = {"key1": "new"}

    clock.advance(3599)
    assert cache.get("key1") == "old"
    clock.advance(2)
    assert cache.get("key1") == "new"


def test_unknown_key_triggers_a_refresh():
    clock, fetcher = FakeClock(), Fetcher({"key1": "cert1"})
    cache = PublicKeyCache(fetcher, clock)
    cache.get("key1")
    fetcher.certs = {"key1": "cert1", "rotated": "cert2"}
    clock.advance(1800)

    assert cache.get("rotated") == "cert2"
    assert fetcher.calls == 2


def test_unknown_keys_cannot_flood_google():
    clock, fetcher = FakeClock(), Fetcher({"key1": "cert1"})
    cache = PublicKeyCache(fetcher, clock)
    cache.get("key1")
    clock.advance(1800)

    assert [cache.get(f"unknown{i}") for i in range(10)] == [None] * 10
    assert fetcher.calls == 2


def test_cached_keys_survive_a_failed_refresh():
    clock, fetcher = FakeClock(), Fetcher({"key1": "cert1"}, max_age=3600)
    cache = PublicKeyCache(fetcher, clock)
    cache.get("key1")
    fetcher.error = OSError("network down")
    clock.advance(4000)

    assert cache.get("key1") == "cert1"
    assert fetcher.calls == 2


def test_no_keys_at_all_is_an_internal_error():
    fetcher = Fetcher({})
    fetcher.error = OSError("network down")

    with pytest.raises(ApiError) as caught:
        PublicKeyCache(fetcher, FakeClock()).get("key1")

    assert caught.value.code == ErrorCode.INTERNAL_ERROR


def fake_download(monkeypatch, body, cache_control="public, max-age=1234", status=200):
    """Answers every HTTP request of ``urllib`` without using the network."""

    def open_url(self, request, data=None, timeout=None):
        headers = Message()
        headers["Content-Type"] = "application/json"
        if cache_control:
            headers["Cache-Control"] = cache_control
        url = request if isinstance(request, str) else request.full_url
        return urllib.response.addinfourl(BytesIO(body), headers, url, status)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", open_url)


def test_certs_download(monkeypatch):
    fake_download(monkeypatch, json.dumps({"key1": "cert1"}).encode())

    assert fetch_firebase_certs() == ({"key1": "cert1"}, 1234)


def test_certs_download_without_cache_control(monkeypatch):
    fake_download(monkeypatch, json.dumps({"key1": "cert1"}).encode(), cache_control=None)

    certs, max_age = fetch_firebase_certs()

    assert certs == {"key1": "cert1"}
    assert max_age > 0


@pytest.mark.parametrize("body", [b"<html>", b"[]", b'"text"', b'{"key1": 1}'])
def test_certs_download_with_wrong_format(monkeypatch, body):
    fake_download(monkeypatch, body)

    with pytest.raises(Exception):  # noqa: B017 - the type is not specified
        fetch_firebase_certs()


# --- Firebase tokens ---


@pytest.fixture(scope="module")
def private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def certificate(private_key):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = datetime.datetime.now(datetime.UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private_key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(private_key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
        .decode()
    )


@pytest.fixture
def firebase(certificate):
    return FirebaseTokenAuthenticator(PROJECT, PublicKeyCache(Fetcher({"key1": certificate})))


@pytest.fixture
def make_token(private_key):
    """Creates a signed ID token; ``None`` removes a claim or header field."""

    def make(header=None, key=private_key, **claims):
        now = int(time.time())
        all_claims = {
            "iss": f"https://securetoken.google.com/{PROJECT}",
            "aud": PROJECT,
            "sub": "alice",
            "user_id": "alice",
            "iat": now - 60,
            "auth_time": now - 60,
            "exp": now + 3600,
        } | claims
        all_header = {"alg": "RS256", "typ": "JWT", "kid": "key1"} | (header or {})
        return make_jwt(
            {k: v for k, v in all_claims.items() if v is not None},
            {k: v for k, v in all_header.items() if v is not None},
            lambda data: key.sign(data, padding.PKCS1v15(), hashes.SHA256()),
        )

    return make


def test_valid_token(firebase, make_token):
    assert firebase.authenticate(f"Bearer {make_token()}") == "alice"
    assert firebase.authenticate(f"Bearer {make_token(sub='bob')}") == "bob"


@pytest.mark.parametrize(
    "authorization", [None, "", "Bearer", "Bearer ", "Bearer x", "Bearer a.b.c"]
)
def test_missing_or_malformed_token(firebase, authorization):
    assert_unauthenticated(firebase, authorization)


def test_wrong_scheme(firebase, make_token):
    assert_unauthenticated(firebase, f"Basic {make_token()}")
    assert_unauthenticated(firebase, make_token())


DAY = 24 * 3600


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "other-project"},
        {"aud": None},
        {"iss": "https://securetoken.google.com/other-project"},
        {"iss": f"https://evil.example/{PROJECT}"},
        {"iss": None},
        {"sub": ""},
        {"sub": None},
        {"sub": 42},
        {"sub": "victim/items/x"},
        {"exp": None},
        {"iat": None},
        {"auth_time": None},
        {"exp": "tomorrow"},
        {"auth_time": "yesterday"},
    ],
    ids=str,
)
def test_invalid_claims(firebase, make_token, claims):
    assert_unauthenticated(firebase, f"Bearer {make_token(**claims)}")


def test_expired_token(firebase, make_token):
    now = int(time.time())
    token = make_token(iat=now - 2 * DAY, auth_time=now - 2 * DAY, exp=now - DAY)

    assert_unauthenticated(firebase, f"Bearer {token}")


@pytest.mark.parametrize("claim", ["iat", "auth_time"])
def test_token_from_the_future(firebase, make_token, claim):
    now = int(time.time())
    token = make_token(**{claim: now + DAY, "exp": now + 2 * DAY})

    assert_unauthenticated(firebase, f"Bearer {token}")


def test_signature_of_another_key(firebase, make_token):
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    assert_unauthenticated(firebase, f"Bearer {make_token(key=other_key)}")


def test_manipulated_payload(firebase, make_token):
    header, _, signature = make_token().split(".")
    _, payload, _ = make_token(sub="victim").split(".")

    assert_unauthenticated(firebase, f"Bearer {header}.{payload}.{signature}")


def test_unsigned_token(firebase, make_token):
    header, payload, _ = make_token(header={"alg": "none"}).split(".")

    assert_unauthenticated(firebase, f"Bearer {header}.{payload}.")


@pytest.mark.parametrize(
    "header",
    [{"alg": "HS256"}, {"alg": None}, {"kid": "unknown"}, {"kid": None}, {"kid": 1}],
    ids=str,
)
def test_invalid_header(firebase, make_token, header):
    assert_unauthenticated(firebase, f"Bearer {make_token(header=header)}")


def test_rejection_does_not_tell_the_reason(firebase, make_token):
    messages = set()
    for authorization in (None, "Bearer x", f"Bearer {make_token(aud='other-project')}"):
        with pytest.raises(ApiError) as caught:
            firebase.authenticate(authorization)
        messages.add(str(caught.value))

    assert len(messages) == 1


def test_unavailable_keys_are_not_reported_as_invalid_token(make_token):
    fetcher = Fetcher({})
    fetcher.error = OSError("network down")
    authenticator = FirebaseTokenAuthenticator(PROJECT, PublicKeyCache(fetcher))

    with pytest.raises(ApiError) as caught:
        authenticator.authenticate(f"Bearer {make_token()}")

    assert caught.value.code == ErrorCode.INTERNAL_ERROR


# --- Selection ---


@pytest.fixture
def no_google_credentials(monkeypatch, tmp_path):
    for name in ("GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT", "GCLOUD_PROJECT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(tmp_path / "gcloud"))
    monkeypatch.setenv("NO_GCE_CHECK", "true")


def test_authentication_is_verified_by_default():
    authenticator = build_authenticator(Settings(google_cloud_project=PROJECT))

    assert isinstance(authenticator, FirebaseTokenAuthenticator)


def test_verification_can_be_disabled(no_google_credentials):
    authenticator = build_authenticator(Settings(auth_disabled=True))

    assert isinstance(authenticator, UnverifiedTokenAuthenticator)


def test_project_id_from_the_settings(no_google_credentials):
    assert resolve_project_id(Settings(google_cloud_project=PROJECT)) == PROJECT


def test_project_id_from_the_key_file(no_google_credentials, monkeypatch, tmp_path, private_key):
    pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    key_file = tmp_path / "key.json"
    key_file.write_text(
        json.dumps(
            {
                "type": "service_account",
                "project_id": "project-of-the-key",
                "private_key_id": "1",
                "private_key": pem.decode(),
                "client_email": "test@project-of-the-key.iam.gserviceaccount.com",
                "client_id": "1",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        )
    )
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(key_file))

    assert resolve_project_id(Settings()) == "project-of-the-key"


def test_missing_project_id_is_a_configuration_error(no_google_credentials):
    with pytest.raises(ConfigError):
        resolve_project_id(Settings())
