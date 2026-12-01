# Database Migrations Layout

- **Application Database (`querylens_app`)**: Managed exclusively with Alembic in `backend/alembic/`. Run `make migrate` or `alembic -c backend/alembic.ini upgrade head`.
- **Controlled Target Demo Database (`querylens_demo`)**: Initialized via `database/schema/01_init_demo.sql` and seeded via `database/seeds/`. Target schema changes are kept separate from the application control-plane migration history to ensure complete isolation between platform state and analyzed workloads.
