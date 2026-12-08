FROM python:3.11-slim

WORKDIR /app

# Install system dependencies if required by any python packages (like networkx)
RUN apt-get update && apt-get install -y \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy the requirements file and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the application code
COPY . .

# Expose the default Streamlit port
EXPOSE 8501

# Command to run the dashboard. Shell form (not exec-array) so $PORT expands -
# most PaaS hosts (Render, Railway, etc.) assign a dynamic port at runtime via
# this env var rather than always using 8501.
CMD streamlit run dashboard.py --server.address=0.0.0.0 --server.port=${PORT:-8501}
