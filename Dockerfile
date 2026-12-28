FROM python:3.13-slim

# Print logs straight away, and don't write .pyc files into the image.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /code

# Install dependencies before copying the code, so that editing the code
# doesn't reinstall them on the next build.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Don't run the server as root. The user owns /code so that pytest can write its cache.
RUN useradd --create-home appuser && chown appuser /code
USER appuser

# COPY keeps each file's permissions but makes root the owner. Without --chown, appuser
# could not read a file that only its owner may read on the host.
# The tests are included so they can be run without installing Python locally.
COPY --chown=appuser app ./app
COPY --chown=appuser tests ./tests

EXPOSE 8000

# 0.0.0.0 makes the server reachable from outside the container.
# One worker only: each process would have its own in-memory database.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
