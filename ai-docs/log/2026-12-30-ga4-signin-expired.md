## [2026-12-30] verify-failed | GA4 sign-in expires after 7 days while the OAuth app is in Testing

- The 2026-12-30 capture printed `ga4 read failed: gcloud gave no token ... invalid_grant: Token has been expired or revoked`. The sign-in dated from 2026-12-19. Repos, packages and mods were captured normally; the Sites table showed only days saved by earlier captures.
- Likely cause: the Desktop OAuth client's consent screen is in Testing. Google issues such projects refresh tokens that expire in 7 days unless only name, email and profile scopes are requested (https://developers.google.com/identity/protocols/oauth2, read 2026-12-30).
- Lasting fix, not done yet: set the consent screen's publishing status to In production, then sign in again with `--client-id-file` and the scopes in the README. Signing in again without publishing lasts another 7 days.
