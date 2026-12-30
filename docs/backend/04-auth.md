# 04. Auth, identity and address book

[Guide index](../README.md)

## Components

| Source | Role |
| --- | --- |
| [models.py](../../app/auth/models.py) | User, UserProfile, UserAddress, UserRefreshToken SQL tables |
| [entities.py](../../app/auth/entities.py) | UserEntity, AddressEntity, RefreshTokenEntity |
| [schemas.py](../../app/auth/schemas.py) | Register/address input, sanitized UserOut and AddressOut |
| [security.py](../../app/auth/security.py) | Bcrypt, signed JWT helpers, access/refresh token type |
| [repository.py](../../app/auth/repository.py) | AbstractAuthRepository, SQLAlchemyAuthRepository, mappings and token/address storage |
| [service.py](../../app/auth/service.py) | AuthService register, authenticate, issue tokens, refresh/revoke, address operations |
| [router.py](../../app/auth/router.py) | HTTP endpoints, cookie handling |
| [dependencies.py](../../app/core/dependencies.py) | OAuth2PasswordBearer, get_current_user, require_admin |

```mermaid
flowchart LR
    HTTP[Auth routes] --> Service[AuthService]
    HTTP --> Cookie[HttpOnly refresh cookie]
    Service --> Sec[security.py]
    Service --> Repo[AbstractAuthRepository]
    Repo --> SQLRepo[SQLAlchemyAuthRepository]
    SQLRepo --> DB[(SQL users, addresses, tokens)]
    Protected[Protected route] --> Current[get_current_user]
    Current --> Service
    Admin[Admin route] --> Check[require_admin]
    Check --> Current
```

## Registration and login

Registration calls `register_user(UserCreate)`: reject duplicate email, hash password with bcrypt (salted, one-way), save through repository, map to UserEntity, serialize UserOut without hashed_password. Database unique constraint backs the application check.

```mermaid
sequenceDiagram
    actor U as Client
    participant R as auth/router.py
    participant S as AuthService
    participant A as SQLAlchemyAuthRepository
    participant K as security.py
    participant DB as SQL
    U->>R: POST /auth/login (form username=email, password)
    R->>S: login(email, password, user-agent)
    S->>A: get_user_by_email
    A->>DB: SELECT user
    A-->>S: UserEntity
    S->>K: verify_password; create signed tokens
    Note over S: Reject bad credentials or inactive account
    S->>S: SHA-256 refresh token
    S->>A: save_refresh_token(user.id, hash, expiry, device)
    A->>DB: INSERT and commit
    S-->>R: access_token, refresh_token
    R-->>U: Bearer access token JSON + HttpOnly refresh cookie
```

Effective access TTL = 10 minutes; refresh TTL = 7 days. JWT `sub` is email, type distinguishes access vs refresh, jti is a UUID, exp sets expiry. JWTs are signed, not encrypted. Access token verification checks signature/type/subject/expiry. The refresh endpoint uses the SHA-256 hash to locate a non-revoked, unexpired DB session and issues a new access token after checking user activity. It does not rotate the refresh token. In addition to the valid DB hash check, explicit JWT refresh validation/rotation could be added in a production hardening pass.

## Protected routes and sessions

```mermaid
sequenceDiagram
    actor U as Client
    participant D as dependencies.py
    participant S as AuthService
    participant K as security.py
    participant A as Auth repository
    U->>D: Authorization: Bearer access token
    D->>S: get_current_user(token)
    S->>K: verify_access_token
    K-->>S: claims or None
    S->>A: get_user_by_email(sub)
    A-->>S: UserEntity
    Note over D,S: Invalid token -> 401; inactive user -> 403; require_admin checks is_admin
    D-->>U: Authorized route can use user.id / email
```

Logout current device hashes the cookie token, marks its SQL row revoked and clears cookie. All-device logout requires an authenticated user and revokes all their refresh rows. Existing access tokens expire naturally; refresh revocation is not an immediate access-token denylist. Cookie is HttpOnly, SameSite=lax, scoped to /api/v1/auth, secure configurable. Never log live tokens or real passwords.

## Addresses

POST /auth/addresses derives user_id from authentication, converts AddressCreate to AddressEntity and saves it. If default is requested, repository clears other defaults for that user before inserting. GET returns only that user's address list. Checkout looks up address using both id and user_id through the order repository.

## Rebuild/test

1. Implement models and migrations, then entity/DTO mappings.
2. Write hash/token helpers and auth repository.
3. Implement AuthService rules and inject from composition root.
4. Add route and authorization checks. Test invalid, expired, duplicate and inactive users.
5. Run `python -m pytest tests/test_auth.py -q`.

Current gaps: duplicate definitions of create_access_token and a repository method should be consolidated; keep effective 10-minute contract consistent. Real deployment also needs strong secrets, HTTPS, rate limits, carefully configured cookie/CSRF protections, privacy-conscious logs and concurrency checks for default address. No public admin self-registration or profile-management endpoint is provided.
