# syntax=docker/dockerfile:1
#
# Targets:
#   runtime (default, last stage)  runs the sample workload: `docker run --rm isobar`
#                                  starts the dashboard:      `docker run --rm -p 8765:8765 isobar serve --host 0.0.0.0`
#   test                           runs the test suite:       `docker run --rm isobar-test`
#
# The base image is pinned by digest (python:3.12-slim, Python 3.12.16 at the time of pinning).
# Dependencies are installed from hash-locked files with --require-hashes and --no-deps, so a
# changed or missing package fails the build instead of being replaced silently.

ARG BASE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ${BASE} AS base
ENV PYTHONHASHSEED=0 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src
WORKDIR /app

FROM base AS deps-runtime
COPY requirements.lock ./
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --require-hashes --no-deps -r requirements.lock

FROM deps-runtime AS deps-dev
COPY requirements-dev.lock ./
RUN /opt/venv/bin/pip install --require-hashes --no-deps -r requirements-dev.lock

FROM base AS test
COPY --from=deps-dev /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY pyproject.toml README.md ./
COPY src ./src
COPY data ./data
COPY docs ./docs
COPY tests ./tests
COPY scripts ./scripts
COPY bench ./bench
ENTRYPOINT ["python", "-m", "pytest"]
CMD ["-m", "not slow"]

FROM base AS runtime
COPY --from=deps-runtime /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY src ./src
COPY data ./data
COPY docs ./docs
COPY bench ./bench
COPY README.md ./
RUN useradd --create-home --uid 10001 isobar && mkdir /out && chown isobar /out
USER isobar
EXPOSE 8765
VOLUME ["/out"]
ENTRYPOINT ["python", "-m", "isobar"]
CMD ["demo", "--out-dir", "/out"]
