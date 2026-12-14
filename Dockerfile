FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# GROQ_API_KEY / GEMINI_API_KEY are passed in at `docker run` time with
# -e, never baked into the image.
CMD ["uvicorn", "webhook_server:app", "--host", "0.0.0.0", "--port", "8000"]
