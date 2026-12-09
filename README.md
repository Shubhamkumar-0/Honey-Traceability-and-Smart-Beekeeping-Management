# Honey Chain

Honey Chain is an academic honey supply-chain traceability and smart
beekeeping management application. Django stores operational details, while
an Ethereum Sepolia smart contract can store a tamper-evident commitment to
selected batch fields. A blockchain digest does not independently prove a
batch's physical origin, quality, or authenticity. This project does not
integrate IoT sensors.

## Features

- Public account registration for beekeepers, processors, and distributors;
  administrator accounts are managed separately.
- Beekeepers can assign their batches to registered processors and distributors
  from the batch page; participants see only batches assigned to them.
- Beekeepers can remove participant access and permanently delete their own
  batches after typing the batch ID; any committed blockchain transaction
  remains immutable.
- Batch registration with generated identifiers, harvest and quality details,
  QR-code generation, and downloadable QR images.
- Assigned supply-chain events with role-specific event permissions and
  batch visibility.
- Public batch verification pages showing batch details, history, and
  blockchain status.
- Role-scoped dashboard counts, recent activity, batch status, and a chart;
  separate workspace pages for traceability history, QR codes, and blockchain
  submissions, with processing and distribution work queues for assigned
  batches and per-batch activity filters.
- Administrator dashboard totals and Django admin tools for user, batch,
  assignment, traceability, QR, and blockchain-record management.
- Django admin, SQLite development storage, and PostgreSQL-compatible settings.
- A local-only mock blockchain adapter for development and tests; it creates
  no transactions. Sepolia registration uses actual Web3 transactions.

## Project structure

```text
accounts/          Custom user, roles, profiles, and authentication
batches/           Honey batches, assignments, events, QR records, and services
blockchain_app/    Blockchain records, canonical hashing, and Web3 adapters
dashboard/         Authenticated, role-scoped dashboard
verification/      Public QR and batch verification pages
publicsite/        Home, about, contact, and informational pages
config/            Django settings, forms, and project URLs
contracts/         Solidity batch registry
templates/         Shared and app-specific HTML templates
static/            CSS and other static assets
manage.py
requirements.txt
.env.example
```

## Data relationships

- A `User` may have one `BeekeeperProfile`; a beekeeper owns many
  `HoneyBatch` records.
- `BatchAssignment` connects processor or distributor users to batches and
  records who created the assignment.
- A batch has many `TraceabilityEvent` records, each with a responsible user,
  event type, time, location, and description.
- A batch has one QR-code record and one blockchain commitment record.
- Personal and operational details remain in the relational database.
  Canonicalized, selected batch fields are hashed; only a batch reference and
  digest are submitted to the contract.

## Local setup

Commands below use Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and replace `DJANGO_SECRET_KEY` with a private random value.
The example configuration uses SQLite and the local mock adapter. Keep
`DJANGO_DEBUG=true` only for local development.

```powershell
python manage.py check
python manage.py migrate
python manage.py createsuperuser
python manage.py test
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. The public home page and batch verification
pages do not require authentication. Use `/admin/` for the Django admin.

To use PostgreSQL, set `DB_ENGINE=postgresql` in `.env` and provide
`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT`. Install and
start PostgreSQL separately before running migrations.

## Sepolia blockchain setup

The local mock adapter is not a blockchain and never creates transaction
hashes. To use Sepolia:

1. Create a test wallet and obtain Sepolia test ETH from a faucet. Do not use
   a wallet containing real funds.
2. Deploy `contracts/HoneyBatchRegistry.sol` using Solidity 0.8.20 or newer
   compatible with `^0.8.20`. For example, compile and deploy it through
   Remix with MetaMask connected to Sepolia. The deploying account becomes
   the contract owner and is the only account allowed to register batches.
3. Configure the application with an RPC endpoint, deployed contract address,
   and the private key for that same test account:

   ```dotenv
   DJANGO_DEBUG=true
   BLOCKCHAIN_ADAPTER=sepolia
   SEPOLIA_RPC_URL=https://your-sepolia-rpc-endpoint
   SEPOLIA_CONTRACT_ADDRESS=0xYourDeployedContractAddress
   SEPOLIA_PRIVATE_KEY=your-test-wallet-private-key
   ```

   Keep `.env` private; never commit it or put the key in frontend code.
4. Restart Django and create a batch. The app submits a real transaction and
   stores its transaction hash, block number, and block timestamp. If
   configuration, RPC, or transaction submission fails, the record is marked
   unavailable/failed; the application does not fabricate a successful
   transaction.

For production, set `DJANGO_DEBUG=false`, use a fresh secret key, configure
`DJANGO_ALLOWED_HOSTS`, select `BLOCKCHAIN_ADAPTER=sepolia`, and use
deployment-grade database, HTTPS, static-file, email, and secret-management
configuration. The mock adapter is rejected when Django starts with debug
disabled. The built-in contact form uses Django's console email backend and
should be configured for a real mail service before deployment.

## Hash and verification behavior

The application serializes selected non-personal batch fields as canonical
JSON and calculates a SHA-256 digest. The contract stores a hashed batch
reference, digest, and registration timestamp, and emits a registration event.
Public verification recalculates the digest and compares it with the
stored value. Results distinguish verified, mismatch, pending, unavailable,
and not-registered states; local mock results are explicitly labelled.

This proves only whether the selected stored fields match their commitment.
It cannot establish that the submitted data is true or that the physical
honey matches those records. Supply-chain event details are stored in the
database and are not independently written to the contract.

## Tests

Run the automated suite with:

```powershell
python manage.py test
```

The tests cover registration/login, role restrictions, batch validation and
creation, QR generation, assigned event recording, public verification,
unknown batch handling, deterministic hash/mismatch behavior, scoped workspace
pages, administrator totals, and transaction receipt persistence. Real Sepolia
transactions require a configured test wallet and network, so they are not
submitted as part of the automated test suite.
