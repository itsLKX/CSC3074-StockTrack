# StockTrack — CSC3074 Group 30

StockTrack is a Flask inventory management application for the CSC3074 cloud computing project. The application uses DynamoDB for inventory and sessions, and private S3 storage for product images. It is intended to run behind an Application Load Balancer on EC2.

## Repository layout

- `app.py`: Flask routes, login, role checks and inventory operations.
- `store.py`: DynamoDB and S3 access.
- `templates/` and `static/`: HTML interface and CSS.
- `requirements.txt`: Python dependencies.
- `tests/`: application integration and remote/ALB test scripts.

## Setup and testing

Install the Python dependencies in a virtual environment. The application needs the provisioned group AWS resources, the configured table prefix and S3 bucket, and an authorized AWS role or temporary lab session to work. Never commit AWS credentials or demo account passwords.

The in-process integration test is `tests/integration.py`. The remote and ALB scripts in `tests/` need a working deployed endpoint and authorized test credentials. A script being present in Git does not mean its tests have been executed or passed. The infrastructure templates and deployment instructions are to be added separately.

## Import and authorship note

The application and test scripts were imported into this repository on 21 December 2026 from the group's existing ChatGPT-assisted project source. The browser editor imported one file per commit. The commit timestamps record the actual import and do not establish when each file was originally developed or who originally authored it. Individual contributions and actual test results should be documented separately by the team.
