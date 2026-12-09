export HOST_UID := `id -u`
export HOST_GID := `id -g`

# List the commands
default:
    @just --list

# Build the app, load the warehouse once and serve the chat
start:
    docker compose up --build

# Stop everything; the warehouse keeps its data
stop:
    docker compose down

# Score a day's check questions, with the app running: `just check 3`, or `just check all`
check day="1":
    docker compose exec app python -m checks.run --day {{day}}

# Add loyalty customers to the database in WAREHOUSE_ADMIN_URL
customers:
    docker compose run --rm -e WAREHOUSE_ADMIN_URL app python db/add_customers.py

# Make a local environment, so your editor knows the packages
install:
    uv sync
