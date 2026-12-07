# Public demo of PDF Audio Tutor for a Hugging Face Docker Space (2 CPUs, 16 GB, no GPU).
# It builds the app from the public repository, so the running code is always published code.
# The copy in the Space names a full commit id instead of main. To update the demo, push to GitHub and change it there.
ARG APP_REPO=https://github.com/Ishan-stha/pdf-audio-tutor.git
ARG APP_COMMIT=main

FROM node:24-slim AS source
ARG APP_REPO
ARG APP_COMMIT
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init -q && git fetch -q --depth 1 "$APP_REPO" "$APP_COMMIT" && git checkout -q FETCH_HEAD
RUN cd frontend && npm ci && npm run build && rm -rf node_modules

FROM python:3.12-slim
# OpenCV (used by docTR) needs these
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /home/user/app

COPY --from=source --chown=user /src/backend/requirements*.txt backend/
# The CPU build of PyTorch: the default one brings gigabytes of GPU libraries
RUN pip install --user torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --user python-doctr==1.2.0 -r backend/requirements-ocr.txt -r backend/requirements-tts.txt

COPY --from=source --chown=user /src .
WORKDIR /home/user/app/backend
ENV PDF_AUDIO_HOSTED=1 \
    PDF_AUDIO_DATA=/home/user/data \
    PDF_AUDIO_OCR_PRESET=fast \
    PDF_AUDIO_EXPORT_MAX_PAGES=10 \
    PDF_AUDIO_TTS_WORKERS=6
# Voices, OCR models and the sample lesson's audio go into the image, so the demo starts quickly
RUN python -m app.warm

EXPOSE 7860
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]
