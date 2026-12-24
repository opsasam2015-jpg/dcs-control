FROM python:3.14-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY cupps_sim.py .
EXPOSE 9001
CMD ["python", "-u", "cupps_sim.py", "--host", "0.0.0.0", "--port", "9001", "--no-console", "--out", "/srv/prints"]
