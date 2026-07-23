# Security

## Never commit secrets

The application expects:

- `VIACROP_PROJECT_DIR`
- `GOOGLE_STREET_VIEW_API_KEY`

Do not commit `.env`, API keys, service-account files, output datasets, or local paths.

## Exposed-key response

If a key is accidentally committed:

1. revoke or rotate it immediately;
2. restrict the replacement key by API and application;
3. remove the secret from Git history;
4. review billing and access logs.

## Reporting

Use the repository's private security-reporting feature when available.
