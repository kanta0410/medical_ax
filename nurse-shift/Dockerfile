FROM python:3.12-slim-bookworm

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY nurse_shift ./nurse_shift
COPY README.md LICENSE NOTICE ./

# 非 root。slim に useradd が無くても /etc/passwd へ足す。
# sqlite は NURSE_SHIFT_DB（既定 /tmp）へ書く。管理者トークンはイメージに入れない。
RUN printf '\napp:x:10001:10001::/home/app:/usr/sbin/nologin\n' >> /etc/passwd \
    && printf 'app:x:10001:\n' >> /etc/group \
    && mkdir -p /home/app \
    && chown 10001:10001 /home/app \
    && chmod 755 /home/app

ENV PORT=8080
ENV NURSE_SHIFT_DB=/tmp/nurse-shift.sqlite
ENV HOME=/home/app
EXPOSE 8080

USER app

CMD ["sh", "-c", "exec python -m uvicorn nurse_shift.main:create_app --factory --host 0.0.0.0 --port ${PORT}"]
