FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py files.py workflow.py compose.py ./
COPY static ./static
ENV WORKFLOW_HOST=0.0.0.0 WORKFLOW_DATA_DIR=/data PORT=8765
EXPOSE 8765
VOLUME ["/data"]
CMD ["python", "app.py"]
