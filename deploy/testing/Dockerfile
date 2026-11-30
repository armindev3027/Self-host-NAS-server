FROM python:3.12-alpine
RUN apk add --no-cache bash rsync util-linux coreutils
COPY requirements.lock /opt/requirements.lock
RUN python -m pip install --no-cache-dir -r /opt/requirements.lock
RUN apk add --no-cache restic openssl
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace/backend
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
