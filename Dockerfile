FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .
ENV AFCC_HOST=0.0.0.0 AFCC_PORT=8082
EXPOSE 8082
CMD ["afcc", "serve"]
