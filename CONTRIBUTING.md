# Contributing to SCREED

## Working agreements
- Keep changes traceable to a requirement or issue.
- Read relevant product and engineering documents before changing architecture.
- Do not add n8n, Zapier or Make as runtime dependencies; SCREED owns its scheduled automation.
- Keep the website, Mini App and bot on the same backend and canonical job data.
- Use PostgreSQL migrations for every schema change.
- Keep Neon-specific connection settings at the infrastructure boundary.
- Never commit secrets, credentials, user data or production exports.
- Use approved APIs/feeds and permitted crawling only. Respect source terms, rate limits, robots directives and attribution.

## Change process
1. Identify the requirement and acceptance criteria.
2. Implement the smallest coherent change.
3. Add or update tests for changed behavior.
4. Run relevant checks locally.
5. Update documentation when behavior, schema, configuration or operations change.
6. Submit a pull request with purpose, implementation notes, migration impact, test evidence and known risks.

## Definition of done
A change needs acceptance criteria, appropriate tests, safe configuration, documented migration/environment impact, error handling and recovery behavior, no committed secrets, and recorded test evidence.
