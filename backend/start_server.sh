#!/bin/bash
# PathLens Backend Server Startup Script

cd "$(dirname "$0")"

echo "Starting PathLens Backend API..."
echo "========================================"
echo "API will be available at: http://localhost:8001"
echo "API Documentation: http://localhost:8001/docs"
echo "========================================"
echo ""

# Start the server with auto-reload using uv
uv run uvicorn main:app --host 0.0.0.0 --port 8001 --reload
