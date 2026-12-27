"""OpenID Connect providers the instance owner configures, and the
authorization code flow with PKCE against them.

Configuration is environment, not app_config: each provider carries a client
secret, and secrets stay in the host's environment
(docs/agents/config-registry.md); keeping a provider's other fields beside
its secret keeps one provider in one place. `JOBTRACKER_OIDC_PROVIDERS` lists
provider ids; for an id `acme`, `JOBTRACKER_OIDC_ACME_` prefixes:

- `ISSUER`, `CLIENT_ID`, `CLIENT_SECRET` (or `CLIENT_SECRET_FILE`): required. The issuer's discovery
  document (`/.well-known/openid-configuration`) supplies the endpoints.
- `NAME`: the button's label, default the id.
- `SCOPES`: default `openid email profile`.
- `GROUPS_CLAIM`: a claim holding the person's groups. When set and present
  in the ID token, it gives an account the sign-in creates its groups; from
  then on an administrator edits them, unless the `groups_follow_identity_provider`
  setting is on, when the claim replaces them at every sign-in. A group
  named like one of the instance's admin groups (`JOBTRACKER_ADMIN_GROUPS`)
  is dropped from the claim and logged, because on a provider where people
  make their own groups anyone could make that one.
- `ADMIN_GROUP`: a value of the groups claim that makes the person an
  administrator, and the only way a provider's groups do. With groups
  following the provider, a sign-in without it takes administration away.
- `USER_GROUP`: a value of the groups claim a person needs to sign in at all.
  Holding it also admits a new person while signups are closed.
- `PROXY_SUBJECTS`: `true` when this provider issues the same `sub` the
  trusted proxy forwards as `X-User-Sub` (the same identity provider and
  subject mode). A person the proxy created is then found by that subject.

An identity is the issuer and the `sub` claim. An email address never links
an identity to an existing account.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from core.env import comma_list, env_list

logger = logging.getLogger(__name__)

# The algorithms an ID token may be signed with, and only those of them the
# provider's discovery document advertises. RS256 is the one every provider
# must support (OpenID Connect Core 15.1); the others are the asymmetric ones
# discovery documents commonly list, checked against the published keys.
_KEYED_ALGORITHMS = (
    "RS256",
    "RS384",
    "RS512",
    "PS256",
    "PS384",
    "PS512",
    "ES256",
    "ES384",
    "EdDSA",
)
# Core 10.1 lets a provider sign with HMAC keyed by the client secret, which
# is what a provider with no signing key of its own does (Authentik's
# default). Checked against the secret, never against a published key, so a
# public key can never stand in as an HMAC secret. "none" is never accepted.
_SECRET_ALGORITHMS = ("HS256", "HS384", "HS512")

# A discovery document and its keys change when the provider rotates keys,
# which providers announce days ahead; an hour keeps a restart unnecessary.
_DISCOVERY_SECONDS = 3600
_HTTP_TIMEOUT_SECONDS = 15


class ProviderError(Exception):
    """The provider answered something a sign-in cannot be built on."""


class ProviderMisconfigured(ProviderError):
    """The provider is set up so that no ID token it issues can be verified,
    such as signing with a key it does not publish. Trying again does not
    help; its administrator must change it."""


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    issuer: str
    client_id: str
    client_secret: str
    scopes: str
    groups_claim: str
    admin_group: str
    user_group: str
    proxy_subjects: bool


def _env(provider_id: str, field: str, default: str = "") -> str:
    return os.environ.get(f"JOBTRACKER_OIDC_{provider_id.upper()}_{field}", default).strip()


def _secret(provider_id: str) -> str:
    """The client secret, or the content of the file `CLIENT_SECRET_FILE`
    names (a mounted secret), as core.secret_env reads the fixed secrets."""
    value = _env(provider_id, "CLIENT_SECRET")
    path = _env(provider_id, "CLIENT_SECRET_FILE")
    if value or not path:
        return value
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def _load() -> dict[str, Provider]:
    found: dict[str, Provider] = {}
    for provider_id in (listed.lower() for listed in env_list("JOBTRACKER_OIDC_PROVIDERS")):
        issuer = _env(provider_id, "ISSUER").rstrip("/")
        client_id = _env(provider_id, "CLIENT_ID")
        try:
            client_secret = _secret(provider_id)
        except OSError:
            logger.exception("OIDC provider %s: CLIENT_SECRET_FILE unreadable", provider_id)
            continue
        if not (issuer and client_id and client_secret):
            # Loud, not fatal: the other providers and passwords still work.
            logger.error(
                "OIDC provider %s is listed without ISSUER, CLIENT_ID and CLIENT_SECRET; "
                "it is not offered",
                provider_id,
            )
            continue
        found[provider_id] = Provider(
            id=provider_id,
            name=_env(provider_id, "NAME") or provider_id,
            issuer=issuer,
            client_id=client_id,
            client_secret=client_secret,
            scopes=" ".join(_env(provider_id, "SCOPES").replace(",", " ").split())
            or "openid email profile",
            groups_claim=_env(provider_id, "GROUPS_CLAIM"),
            admin_group=_env(provider_id, "ADMIN_GROUP"),
            user_group=_env(provider_id, "USER_GROUP"),
            proxy_subjects=_env(provider_id, "PROXY_SUBJECTS").lower() == "true",
        )
    return found


PROVIDERS = _load()


@dataclass
class _Discovered:
    document: dict[str, Any]
    keys: jwt.PyJWKClient
    at: float


_discovered: dict[str, _Discovered] = {}

# Every request to a provider names this client. An identity provider behind
# a bot filter can refuse the default `Python-urllib` agent with a 403, and
# PyJWKClient fetches the signing keys with urllib, so without it a sign-in
# reaches the provider and then fails verifying the token it returned.
USER_AGENT = "job-scripts-oidc/1"
_HEADERS = {"User-Agent": USER_AGENT}


def _discover(provider: Provider) -> _Discovered:
    cached = _discovered.get(provider.id)
    if cached and time.monotonic() - cached.at < _DISCOVERY_SECONDS:
        return cached
    url = f"{provider.issuer}/.well-known/openid-configuration"
    try:
        response = httpx.get(url, headers=_HEADERS, timeout=_HTTP_TIMEOUT_SECONDS)
        response.raise_for_status()
        document = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(f"discovery document unreadable ({url})") from exc
    if not isinstance(document, dict):
        raise ProviderError(f"discovery document is not a JSON object ({url})")
    for field in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(document.get(field), str) or not document[field]:
            raise ProviderError(f"discovery document has no {field}")
    # OpenID Connect Discovery 4.3: the document's issuer must be exactly the
    # one configured, or a token it vouches for could name another issuer.
    if document["issuer"].rstrip("/") != provider.issuer:
        raise ProviderError("discovery document names a different issuer")
    found = _Discovered(
        document=document,
        keys=jwt.PyJWKClient(document["jwks_uri"], lifespan=_DISCOVERY_SECONDS, headers=_HEADERS),
        at=time.monotonic(),
    )
    _discovered[provider.id] = found
    return found


@dataclass(frozen=True)
class Flow:
    """What the browser carries between leaving for the provider and coming
    back, sealed in a cookie (api.routers.auth_routes.oidc)."""

    provider: str
    state: str
    nonce: str
    verifier: str
    return_to: str
    link_user_id: int | None
    # A built-in invitation's token, carried to the account it creates.
    invite: str | None = None
    # The browser session that asked for the link; None through the proxy,
    # which has no session of this API's.
    link_session_id: int | None = None


def new_flow(
    provider: Provider,
    *,
    return_to: str,
    link_user_id: int | None,
    invite: str | None = None,
    link_session_id: int | None = None,
) -> Flow:
    return Flow(
        provider=provider.id,
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        # RFC 7636 4.1: 43 to 128 characters; 64 random bytes encode to 86.
        verifier=secrets.token_urlsafe(64),
        return_to=return_to,
        link_user_id=link_user_id,
        invite=invite,
        link_session_id=link_session_id,
    )


def authorization_url(provider: Provider, flow: Flow, redirect_uri: str) -> str:
    endpoint = _discover(provider).document["authorization_endpoint"]
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(flow.verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    query = httpx.QueryParams(
        {
            "response_type": "code",
            "client_id": provider.client_id,
            "redirect_uri": redirect_uri,
            "scope": provider.scopes,
            "state": flow.state,
            "nonce": flow.nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{endpoint}{'&' if '?' in endpoint else '?'}{query}"


@dataclass(frozen=True)
class Claims:
    issuer: str
    subject: str
    email: str
    email_verified: bool
    name: str
    groups: list[str] | None


def redeem(provider: Provider, flow: Flow, code: str, redirect_uri: str) -> Claims:
    """Exchange the code for tokens and return the ID token's verified claims."""
    discovered = _discover(provider)
    methods = discovered.document.get("token_endpoint_auth_methods_supported") or [
        "client_secret_basic"
    ]
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": flow.verifier,
    }
    auth: tuple[str, str] | None = None
    if "client_secret_basic" in methods:
        auth = (provider.client_id, provider.client_secret)
    else:
        data |= {"client_id": provider.client_id, "client_secret": provider.client_secret}
    try:
        response = httpx.post(
            discovered.document["token_endpoint"],
            data=data,
            auth=auth,
            headers={**_HEADERS, "Accept": "application/json"},
            timeout=_HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        raise ProviderError("token endpoint unreachable") from exc
    if response.status_code >= 300:
        raise ProviderError(f"token endpoint refused the code ({response.status_code})")
    try:
        body = response.json()
    except ValueError as exc:
        raise ProviderError("token endpoint answered something other than JSON") from exc
    id_token = body.get("id_token") if isinstance(body, dict) else None
    if not id_token:
        raise ProviderError("token response has no id_token")
    return verify_id_token(provider, discovered, id_token, nonce=flow.nonce)


def _advertised_algorithms(discovered: _Discovered) -> list[str]:
    """`id_token_signing_alg_values_supported`, which Discovery 3 requires and
    which must include RS256; a document without it is read as RS256 only."""
    listed = discovered.document.get("id_token_signing_alg_values_supported")
    if isinstance(listed, list):
        return [a for a in listed if isinstance(a, str)]
    return ["RS256"]


def verify_id_token(
    provider: Provider, discovered: _Discovered, id_token: str, *, nonce: str
) -> Claims:
    try:
        algorithm = jwt.get_unverified_header(id_token).get("alg")
    except jwt.PyJWTError as exc:
        raise ProviderError(f"id_token unreadable: {exc}") from exc
    if algorithm not in _KEYED_ALGORITHMS + _SECRET_ALGORITHMS:
        raise ProviderError(f"id_token signed with {algorithm!r}, which is never accepted")
    if algorithm not in _advertised_algorithms(discovered):
        raise ProviderMisconfigured(
            f"id_token signed with {algorithm}, which the discovery document's "
            "id_token_signing_alg_values_supported does not list"
        )
    key: Any
    if algorithm in _SECRET_ALGORITHMS:
        key = provider.client_secret
    else:
        try:
            key = discovered.keys.get_signing_key_from_jwt(id_token).key
        except jwt.PyJWKClientConnectionError as exc:
            raise ProviderError(f"signing keys unreachable: {exc}") from exc
        except jwt.PyJWKClientError as exc:
            raise ProviderMisconfigured(
                f"id_token signed with {algorithm}, and no key for it is published at "
                f"{discovered.document['jwks_uri']} ({exc}). Give the provider a signing "
                "key, or have it sign with the client secret (HS256) and advertise that"
            ) from exc
    try:
        claims = jwt.decode(
            id_token,
            key=key,
            algorithms=[algorithm],
            audience=provider.client_id,
            issuer=discovered.document["issuer"],
            options={"require": ["iss", "sub", "aud", "exp", "iat"]},
            leeway=60,
        )
    except jwt.PyJWTError as exc:
        raise ProviderError(f"id_token rejected: {exc}") from exc
    # Compared as bytes: compare_digest refuses a str that is not ASCII, and
    # the claim is whatever the token carries.
    presented = str(claims.get("nonce", "")).encode("utf-8")
    if not secrets.compare_digest(presented, nonce.encode("utf-8")):
        raise ProviderError("id_token nonce does not match this sign-in")
    groups_value = claims.get(provider.groups_claim) if provider.groups_claim else None
    groups = (
        [str(g) for g in groups_value]
        if isinstance(groups_value, list)
        else comma_list(groups_value)
        if isinstance(groups_value, str)
        else None
    )
    return Claims(
        issuer=provider.issuer,
        subject=str(claims["sub"]),
        email=str(claims.get("email") or "").strip().lower(),
        email_verified=claims.get("email_verified") is True,
        name=str(claims.get("name") or claims.get("preferred_username") or ""),
        groups=groups,
    )
