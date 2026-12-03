FROM python:3.10-slim

# Run as an unprivileged user (Hugging Face Spaces also require user 1000).
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    AUDITLOOP_HOSTED=1

WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

COPY --chown=user web_framework_expanded ./web_framework_expanded

# One process: runs are held in memory and paused at the reviewer gates, so
# every request for a run must reach the same process. Threads serve the page
# polling while the agents work in background threads.
# The port comes from $PORT (Render sets it); 7860 otherwise.
EXPOSE 7860
CMD ["sh", "-c", "exec waitress-serve --listen=0.0.0.0:${PORT:-7860} --threads=8 web_framework_expanded.app:app"]
