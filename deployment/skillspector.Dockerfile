FROM python:3.13-slim
COPY *.whl /wheels/
RUN python -m pip --isolated install --disable-pip-version-check --no-cache-dir \
    --no-index --find-links=/wheels skillspector==2.14.0
WORKDIR /tmp
ENTRYPOINT ["skillspector"]
