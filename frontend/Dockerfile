# syntax=docker/dockerfile:1.7
# ProcureAI 2.0 frontend image.
#   docker build -t procureai-frontend -f frontend/Dockerfile .
# Multi-stage: node:20-alpine builds the SPA, nginx:1.27-alpine serves it.
# VITE_API_BASE_URL is baked at build time (compose overrides via build.args).

FROM node:20-alpine AS builder
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY frontend/ ./
# Build arg so compose can set "/api" (reverse-proxied) or a full origin.
ARG VITE_API_BASE_URL=/api
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM nginx:1.27-alpine
# nginx:alpine includes wget for the healthcheck — no extra install needed.
COPY --from=builder /app/dist /usr/share/nginx/html
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -qO- http://127.0.0.1/ >/dev/null 2>&1 || exit 1
