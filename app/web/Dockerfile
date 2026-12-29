# 피시방용 웹 화면(poe web)이 도는 자리. 코드와 자료는 여기 없고 켤 때 붙인다(run.py). 이 파일이 바뀔 때만 다시 만든다.
FROM ubuntu:24.04
# libcurl3t64-gnutls는 PoB 로그인 도구(lua-curl)가, nodejs는 바알 사원 계산기가 부른다
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      python3 python3-numpy python3-scipy python3-pil g++ zstd fonts-dejavu-core ca-certificates iproute2 libcurl3t64-gnutls nodejs \
 && rm -rf /var/lib/apt/lists/*
# 붙일 자리의 빈 폴더. 읽기 전용으로 띄우므로 미리 있어야 한다
RUN mkdir -p /app/app /app/data /app/talk /app/login /app/pob/run /app/pob/v /app/pob/repo/.git /app/lua-tools \
      /app/helper/helper-autosave/limit /app/helper/helper-settings \
 && touch /app/pob/repo/.git/HEAD /app/pob/tree_ids.json
WORKDIR /app
