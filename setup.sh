#!/usr/bin/env bash
# 받은 저장소를 쓸 수 있게 만든다: 프로그램 확인, PoB 엔진, 로그인 도구, 화면 라이브러리, 빈 설정, 게임 자료.
#   ./setup.sh
# 다시 돌려도 된다. 있는 것은 건너뛰고, 설정과 유저세팅은 덮지 않는다. 한 단계가 안 되면 나머지를 하고 끝에 무엇이 안 됐는지 말한다.
# PoB의 자리와 판은 app/base/files.py의 POB_FOLDER와 POB_VERSION. 다른 자리에 만들려면 POB_DIR=<폴더> ./setup.sh
set -u
cd "$(dirname "$0")" || exit 1
[ ! -e .copy ] || { echo "코드 사본이다. 엔진은 원래 폴더의 것을 함께 쓰므로 $(cat .copy)에서 돌린다"; exit 1; }

did=() failed=()
step() {      # step <이름> <안 되면 못 쓰는 것> <함수>. 함수 안에서는 하나라도 실패하면 멈춘다
  local start=$SECONDS rc
  echo "── $1"
  (set -e; "$3"); rc=$?      # if 안에 넣으면 bash가 set -e를 무시한다
  if [ $rc = 0 ]; then did+=("$1"); else failed+=("$1. 못 쓰는 것: $2"); fi
  echo "   $((SECONDS - start))초"
}
ask() { python3 -c "import os; from app import base; print($1)"; }

# ---- 프로그램. 없으면 아래가 모두 안 되므로 여기서 멈춘다 ----
lack=()
command -v git >/dev/null || lack+=(git)
command -v g++ >/dev/null || lack+=(g++)
command -v zstd >/dev/null || lack+=(zstd)
command -v python3 >/dev/null || lack+=(python3)
if command -v python3 >/dev/null; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "파이썬 3.12 이상이어야 한다. 있는 것: $(python3 --version)"; exit 1; }
  python3 -c 'import ensurepip, venv' 2>/dev/null || lack+=(python3-venv)
  python3 -c 'import numpy' 2>/dev/null || lack+=(python3-numpy)
  python3 -c 'import scipy' 2>/dev/null || lack+=(python3-scipy)
  python3 -c 'import PIL' 2>/dev/null || lack+=(python3-pil)
fi
if [ ${#lack[@]} -gt 0 ]; then
  echo "없는 것: ${lack[*]}"
  echo "우분투와 데비안: sudo apt install ${lack[*]}"
  exit 1
fi
echo "── 프로그램: $(python3 --version), $(git --version), g++ $(g++ -dumpfullversion)"
note() { echo "   없어도 돈다: $1"; }
command -v ssh >/dev/null && command -v scp >/dev/null || note "ssh, scp(openssh-client). 게임 PC에 닿는 명령과 데몬만 안 된다"
command -v systemctl >/dev/null || note "systemd. poe daemon start 대신 poe daemon run으로 띄우고, 무거운 셈의 CPU 한도가 안 걸린다"
command -v jq >/dev/null || note "jq. poe check 값만 안 된다"
[ -f /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf ] || note "fonts-dejavu-core. poe temple이 번호를 그린 그림을 못 만든다"
[ -f /usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc ] || [ -f /usr/share/fonts/truetype/nanum/NanumGothicBold.ttf ] || note "fonts-noto-cjk. 대탐험 그림의 한글이 깨진다"

# ---- PoB 엔진 ----
export POB_DIR; POB_DIR="$(ask 'os.path.abspath(base.pob())')" || exit 1
VERSION="$(ask 'base.POB_VERSION')"
pob() {
  mkdir -p "$POB_DIR"
  if ! git -C "$POB_DIR/repo" rev-parse -q --verify HEAD >/dev/null 2>&1; then
    rm -rf "${POB_DIR:?}/repo"      # 받다가 끊긴 것
    git clone -q --filter=blob:none --no-checkout https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git "$POB_DIR/repo"
  fi
  case "$(cat "$POB_DIR/repo/.git/HEAD")" in "$VERSION"*) ;; *)
    git -C "$POB_DIR/repo" cat-file -e "$VERSION^{commit}" 2>/dev/null || git -C "$POB_DIR/repo" fetch -q origin
    git -C "$POB_DIR/repo" checkout -q --detach "$VERSION" ;;
  esac
  "$POB_DIR/v/bin/python" -c 'import lupa.luajit21' 2>/dev/null || { python3 -m venv "$POB_DIR/v"; "$POB_DIR/v/bin/pip" install -q lupa==2.9; }
  local built="$POB_DIR/run/.built"
  if [ "$built" -nt app/engine/build.py ] && [ "$built" -nt "$POB_DIR/repo/.git/HEAD" ]; then echo "   이미 있다"; else
    python3 -m app.engine.build      # PoB 전용 문법을 LuaJIT 문법으로 바꾸고 피해 전환의 순서 버그를 고친다
    touch "$built"
  fi
}
step "PoB 엔진($VERSION)" "캐릭터를 재는 모든 명령" pob

# ---- PoB 로그인이 쓰는 LuaJIT. 시스템에 깔지 않고 꾸러미만 받아 푼다 ----
TOOLS="$(ask 'base.home("pob-engine", "lua-tools")')"
lua_tools() {
  if [ -x "$TOOLS/usr/bin/luajit" ]; then echo "   이미 있다"; return; fi
  command -v apt-get >/dev/null && command -v dpkg-deb >/dev/null || { echo "   apt-get과 dpkg-deb가 있어야 받는다"; return 1; }
  mkdir -p "$TOOLS"
  (cd "$TOOLS" && apt-get download -q luajit libluajit-5.1-2 libluajit-5.1-common lua-curl lua-socket)
  local f
  for f in "$TOOLS"/*.deb; do dpkg-deb -x "$f" "$TOOLS"; done
  [ -x "$TOOLS/usr/bin/luajit" ]
}
step "PoB 로그인 도구" "poe account login과 그것이 있어야 하는 것(poe refresh, PoB로 매물 찾기)" lua_tools

# ---- 게임 PC의 트리 표시가 쓰는 라이브러리 ----
libraries() { python3 -c 'from app.pc import device; print("  ", device.fetch_libraries())'; }
step "화면 라이브러리" "poe pc install" libraries

# ---- 설정. 있으면 손대지 않는다 ----
settings() {
  local to; to="$(ask 'base.settings()')"
  mkdir -p "$to"
  blank app/base/config-blank.json "$to/config.json"
  if [ -e "$to/setting-내빌드.json" ] || [ -e app/setting/setting-내빌드.json ]; then echo "   유저세팅 내빌드가 이미 있다"; else blank app/setting/blank.json "$to/setting-내빌드.json"; fi
}
blank() { if [ -e "$2" ]; then echo "   이미 있다: $2"; else cp "$1" "$2"; echo "   만들었다: $2"; fi; }
step "설정" "거의 모든 명령" settings

# ---- 게임 자료 ----
tables() {
  if ./poe status gamedata | grep -q '^괜찮음'; then echo "   이미 있다. 새로 받으려면 ./poe data refresh 전부"; return; fi
  ./poe data refresh 전부
}
step "게임 자료" "한국어 이름, 옵션, 매물, 제작, 트리. 다시 받기는 ./poe data refresh 전부" tables

# ---- 확인 ----
engine() { python3 -W ignore::RuntimeWarning -m app.engine.check; }
step "엔진 확인" "캐릭터를 재는 모든 명령. 까닭은 바로 위의 줄" engine

echo
for x in ${did[@]+"${did[@]}"}; do echo "됨      $x"; done
for x in ${failed[@]+"${failed[@]}"}; do echo "안 됨   $x"; done
if [ ${#failed[@]} -gt 0 ]; then echo "까닭은 위에 있다. 고친 뒤 ./setup.sh를 다시 돌리면 안 된 것만 한다"; exit 1; fi
cat <<'EOF'

다음에 할 것
  docs/구축.md의 3           내 캐릭터 이름을 적고, PoB에 로그인하고(./poe account login), ./poe refresh와 ./poe compare
  ./poe status               무엇이 비어 있고 무엇을 하면 되는지
  내 캐릭터, 게임 PC, 계정은 helper/helper-settings/config.json에 적는다(칸의 뜻은 그 파일의 _뜻)
EOF
