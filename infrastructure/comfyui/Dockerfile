FROM pytorch/pytorch:2.13.0-cuda13.0-cudnn9-runtime

ARG COMFYUI_COMMIT=5ea159fa614bca9fb38a25a099189d6d0b4f3597

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    git ca-certificates libgl1 libglib2.0-0 python3.12-venv && \
    rm -rf /var/lib/apt/lists/*

RUN git init /opt/ComfyUI && \
    git -C /opt/ComfyUI remote add origin https://github.com/Comfy-Org/ComfyUI.git && \
    git -C /opt/ComfyUI fetch --depth 1 origin "${COMFYUI_COMMIT}" && \
    git -C /opt/ComfyUI checkout --detach FETCH_HEAD && \
    test "$(git -C /opt/ComfyUI rev-parse HEAD)" = "${COMFYUI_COMMIT}"

WORKDIR /opt/ComfyUI

RUN python -m venv --system-site-packages /opt/venv && \
    /opt/venv/bin/python -m pip install \
    --no-cache-dir -r requirements.txt

CMD ["/opt/venv/bin/python", "main.py", "--listen", "0.0.0.0", "--port", "8188"]
