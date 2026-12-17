FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PRICE_LOOKUP_ENABLED=0

# Unprivileged user the app switches to after preparing the volume.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY provider_config.py lookup.py member_prices.py orders.py server.py railway_app.py railway_start.py ./
COPY public ./public

# Starts as root only so it can prepare the mounted volume, then drops to 10001.
CMD ["python", "railway_start.py"]
