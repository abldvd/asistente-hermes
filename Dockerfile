# Por qué: base y versiones fijadas (digest, commit y checksums) para que la imagen sea reproducible
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ARG HERMES_COMMIT=a6d60eda2aa6d0bf59189a79647ca8e35600a141
ARG HERMES_INSTALL_SHA256=8d965a522cc93defb2690c3928591fb0a2a8b85e8ed727efe385cf868a89068a
ARG KUBECTL_VERSION=v1.37.3
ARG TARGETARCH=amd64

RUN apt-get update \
    && apt-get install -y --no-install-recommends git curl ca-certificates xz-utils procps libatomic1 \
    && rm -rf /var/lib/apt/lists/*

RUN set -eux; \
    curl -fsSL -o /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${TARGETARCH}/kubectl"; \
    echo "$(curl -fsSL "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${TARGETARCH}/kubectl.sha256")  /usr/local/bin/kubectl" | sha256sum -c -; \
    chmod 0755 /usr/local/bin/kubectl

RUN useradd --uid 1000 --create-home --shell /bin/bash hermes \
    && install -d -o hermes -g hermes /opt/hermes

COPY requirements.txt /opt/asistente/requirements.txt
RUN pip install --no-cache-dir -r /opt/asistente/requirements.txt

USER hermes
WORKDIR /home/hermes

RUN set -eux; \
    curl -fsSL -o /tmp/install.sh "https://raw.githubusercontent.com/NousResearch/hermes-agent/${HERMES_COMMIT}/scripts/install.sh"; \
    echo "${HERMES_INSTALL_SHA256}  /tmp/install.sh" | sha256sum -c -; \
    HERMES_HOME=/home/hermes/.hermes bash /tmp/install.sh --commit "${HERMES_COMMIT}" --non-interactive --skip-browser --skip-computer-use --dir /opt/hermes/agent; \
    rm -rf /tmp/install.sh /home/hermes/.hermes/cache/uv /home/hermes/.hermes/cache/pnpm /home/hermes/.cache /home/hermes/.hermes/backups /opt/hermes/agent/tests; \
    mkdir -p /opt/hermes/seed; \
    mv /home/hermes/.hermes/tools /home/hermes/.hermes/installs /opt/hermes/seed/; \
    echo "${HERMES_COMMIT}" > /opt/hermes/seed/VERSION; \
    rm -rf /home/hermes/.hermes; \
    mkdir /home/hermes/.hermes

# Por qué: el código de Hermes va en /opt/hermes/agent; sus intérpretes y entornos se instalan bajo HERMES_HOME (rutas absolutas), se guardan en /opt/hermes/seed y el entrypoint los siembra en el volumen; el instalador deja el ejecutable en ~/.local/bin
ENV PATH="/home/hermes/.local/bin:${PATH}" \
    HERMES_HOME=/home/hermes/.hermes \
    ASISTENTE_DIR=/opt/asistente \
    PYTHONPATH=/opt/asistente \
    TZ=Atlantic/Canary

COPY --chown=hermes:hermes asistente /opt/asistente/asistente
COPY --chown=hermes:hermes config /opt/asistente/config
COPY --chown=hermes:hermes scripts /opt/asistente/scripts
RUN python3 /opt/asistente/scripts/integrar_tema_openrouter.py /opt/hermes/agent/plugins/platforms/telegram/adapter.py
COPY --chown=hermes:hermes skills /opt/asistente/skills
COPY --chown=hermes:hermes pytest.ini /opt/asistente/pytest.ini

# Por qué: Hermes quita PYTHONPATH al lanzar los crons; con el .pth el Python del sistema encuentra el paquete igualmente.
USER root
RUN echo /opt/asistente > "$(python3 -c 'import site; print(site.getsitepackages()[0])')/asistente.pth"
USER hermes

WORKDIR /opt/asistente
ENTRYPOINT ["/opt/asistente/scripts/entrypoint.sh"]
CMD ["hermes", "gateway", "run"]
