# DPIA Scraping B2B

Business intelligence and research microservice for the [DPIA platform](https://dpia.site).

## Microservices, infrastructure and security

DPIA B2B participates in the Dockerized microservices architecture on AWS, with platform-level Nginx reverse proxy and HTTPS/TLS. Signed internal service requests, ownership checks, authorization, idempotency and transactional persistence protect business workflows.

This describes the platform architecture; live infrastructure and security effectiveness have not been independently audited for this README. Internal addresses, credentials and deployment secrets are intentionally omitted.

## Overview

This service connects business objectives with structured research and business preparation workflows. It integrates with DPIA Agents to obtain evidence-backed results, track progress and support commercial decision-making.

## Capabilities

- Business objective capture and confirmation.
- Market, competitor, supplier and product research through integrated agent workflows.
- Business preparation progress tracking, distinguishing persisted results, estimates, drafts and pending operations.
- Catalog integration with ownership validation, idempotency and transactional persistence.
- Conditional recurring research based on authorization and available budget.

## Architecture

The Flask application separates routes, controllers, services, models and presentation assets. Business objectives are submitted through a signed internal channel to DPIA Agents; results are retrieved and projected into the business workflow. Operations requiring other platform services or additional authorization remain explicitly pending.

## Technology stack

Python, Flask, SQLAlchemy, MySQL, Redis, Selenium, pandas, JSON Schema and Docker.

## Repository structure

| Path | Purpose |
| --- | --- |
| `src/routes/` | HTTP routes |
| `src/controllers/` | Application controllers |
| `src/services/` | Business workflow logic |
| `src/model/` | Persistence models |
| `src/tests/` | Automated tests |
| `docs/` | Workflow documentation |

## Documentation and development

- [Business workflow and integration map](docs/business-progress-map.md)
- [Python dependencies](src/requirements.txt)
- [Dockerfile](Dockerfile)

Running the integrated workflow requires configured DPIA services and authorized credentials. Do not commit credentials or production configuration.

## Project status

Active development. The documented workflow includes 33 business operations at different maturity levels; not all operations are fully automated. Estimates and simulated-provider tests are not verified commercial outcomes.

**Author:** Mauricio Dioli
