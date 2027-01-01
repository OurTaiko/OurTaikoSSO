# Deployment

`compose.stack.yml` is a portable **SSO + PostgreSQL** stack. The shared database
Compose belongs to this repository. Production switched to `compose.production.yml`
on 2026-09-24; see [current production topology, backups and validation](https://github.com/OurTaiko/OurTaikoLogs/blob/main/OurTaikoSSO/docs/PRODUCTION.md).
`compose.postgres.legacy.yml` preserves the pre-migration layout for reference only.
The instructions below describe the previous 1Panel host-network deployment.

## Previous 1Panel host-network deployment

Build the pinned dependency image with `docker build -t ourtaiko-sso:release .`.
Import `deploy/compose.yml` into **1Panel → Containers → Compose**. The service
uses host networking and binds only `127.0.0.1:8090`; expose HTTPS through a
1Panel reverse-proxy website. Configure the proxy to overwrite Host,
X-Forwarded-Proto and X-Real-IP. No development server is used.

Create `/etc/ourtaiko-sso/sso.env` (root-owned, 0600), and
`/var/lib/ourtaiko-sso` (owner 10001:10001, 0700). Required environment:

```dotenv
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=<random persistent secret of at least 50 characters>
DJANGO_ALLOWED_HOSTS=<public hostname>
SSO_BASE_URL=https://<public hostname or hostname:port>
DATABASE_URL=postgres://ourtaiko_sso:<password>@127.0.0.1:5432/ourtaiko_sso
OIDC_PRIVATE_KEY_FILE=/app/.data/oidc-private.pem
TRUST_PROXY_HEADERS=true
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
# Alibaba Cloud DirectMail: the login name is the sender address itself, and each sender address
# has its own SMTP password set in the DirectMail console. Port 465 with SSL (25 and 80 also work
# with STARTTLS: EMAIL_PORT=80, EMAIL_USE_SSL=false, EMAIL_USE_TLS=true).
EMAIL_HOST=smtpdm.aliyun.com
EMAIL_PORT=465
EMAIL_USE_SSL=true
EMAIL_HOST_USER=<sender address, e.g. no-reply@mail.example.com>
EMAIL_HOST_PASSWORD=<that address's SMTP password>
DEFAULT_FROM_EMAIL=OurTaiko <no-reply@mail.example.com>
# Optional: a sender address per kind of mail (VERIFY = registration links, LOGIN_CODE = sign-in
# codes, RESET = password resets). Unset kinds use the shared account above.
EMAIL_VERIFY_FROM=OurTaiko <verify@mail.example.com>
EMAIL_VERIFY_PASSWORD=<verify@... SMTP password>
EMAIL_LOGIN_CODE_FROM=OurTaiko <login@mail.example.com>
EMAIL_LOGIN_CODE_PASSWORD=<login@... SMTP password>
EMAIL_RESET_FROM=OurTaiko <security@mail.example.com>
EMAIL_RESET_PASSWORD=<security@... SMTP password>
EMAIL_NOTICE_FROM=OurTaiko <notice@mail.example.com>
EMAIL_NOTICE_PASSWORD=<notice@... SMTP password>
S3_BUCKET=<bucket>
AWS_REGION=<region, or "auto" for R2>
S3_ENDPOINT_URL=<only for S3-compatible providers>
S3_PREFIX=sso
AWS_ACCESS_KEY_ID=<key limited to s3:GetObject/PutObject/DeleteObject on sso/*>
AWS_SECRET_ACCESS_KEY=<secret>
```

Avatars are stored as WebP under `S3_PREFIX` (default `sso/`) and served through
the SSO, so the bucket does not need public read access. Production refuses to
start without `S3_BUCKET`. Uploads may be up to 5 MB: the reverse proxy for the
SSO site needs `client_max_body_size 6m;` (nginx/OpenResty default is 1 MB).

Generate a persistent RSA 2048-bit or larger private key in the mounted data
folder, owner 10001:10001, mode 0600. Use a separate PostgreSQL database and
non-superuser role. Run migrations in a one-off container with the same
environment/mount/network settings before starting Gunicorn, unless a migration
says to release the code first. Register applications in the administration pages.

Do not import local development accounts or keys to production. `seed_dev` is not
used in production.

Back up the database, application files, environment files and the OIDC key.

### 反向代理后的账号限流

网关须用连接来源覆盖客户端发来的 `X-Real-IP`。确认 SSO 收到的直连网关地址后，在 SSO 环境文件中设置 `TRUSTED_PROXY_CIDRS`，只列实际网关的 /32 或 /128 地址。保留空值时按直连地址计数。无效或含多个地址的头会回退到直连地址。此设置适用于设备授权、登录、注册和邮件相关的按地址限流。
