FROM node:24-slim AS website
WORKDIR /site
COPY frontend/package*.json ./
RUN npm ci
COPY frontend .
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .
COPY twiggy twiggy
COPY data data
COPY --from=website /site/dist frontend/dist
RUN useradd --no-create-home twiggy
USER twiggy
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
