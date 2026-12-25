FROM python:3.13-slim
WORKDIR /srv
RUN useradd --create-home app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY db db
COPY contracts/abi contracts/abi
COPY contracts/deployments contracts/deployments
COPY ml/src ml/src
COPY ml/fonts ml/fonts
COPY ml/models ml/models
COPY backend/app backend/app
USER app
WORKDIR /srv/backend
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
