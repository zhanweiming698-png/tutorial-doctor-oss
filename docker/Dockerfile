FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
COPY runner.py restricted.py /opt/tutorial-doctor/
LABEL org.tutorial-doctor.protocol="restricted-v3"
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/python", "-E", "-s", "-B", "/opt/tutorial-doctor/runner.py"]
