# A sandbox profile's image: the libraries a worker's programs may import (here, plotting).
FROM python:3.12-slim
RUN pip install --no-cache-dir "matplotlib==3.10.*"
