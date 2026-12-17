#!/usr/bin/env bash
# 이름 검사: 저장소에 들어가면 안 되는 이름(사람 · 회사 · 다른 프로젝트)이 있는지 본다. 맥에서만 돈다.
#
# 목록: ~/.config/commerce-ops/names.txt (환경변수 NAME_DENYLIST 로 바꿀 수 있음). 저장소 · CI 에 두지 않는다.
#       한 줄에 하나, `#` 로 시작하는 줄은 주석, 대소문자 무시, 부분 일치.
# 출력: 걸린 곳(파일:줄)과 마지막 줄 `names: N건` 만. 걸린 단어와 줄 내용은 어디에도 출력하지 않는다.
#       경로 자체에 이름이 들어 있으면 경로도 `(이름이 걸린 경로)` 로 가린다.
# 사용: scripts/check_names.sh            작업 폴더(git 이 추적 · 추적 예정인 파일)
#       scripts/check_names.sh --staged   스테이징된 추가 줄(pre-commit)
#       scripts/check_names.sh --history  git log -p --all 전체(지운 줄 포함) + 커밋 메시지 · 작성자. 참고용(공개 조건 아님, 2026-12-17)
# 종료 코드: 0 = 0건 또는 SKIP, 1 = 걸림, 2 = 사용법 오류.
set -uo pipefail

mode=worktree
case "${1:-}" in
  "") ;;
  --staged) mode=staged ;;
  --history) mode=history ;;
  *)
    echo "사용: scripts/check_names.sh [--staged|--history]" >&2
    exit 2
    ;;
esac

# 걸린 단어가 공개 CI 로그에 찍히지 않도록 CI 에서는 돌리지 않는다.
if [ -n "${CI:-}" ]; then
  echo "SKIP names — CI에서는 돌리지 않음"
  exit 0
fi

list="${NAME_DENYLIST:-$HOME/.config/commerce-ops/names.txt}"
if [ ! -f "$list" ]; then
  echo "SKIP names — 목록 없음"
  exit 0
fi

perm="$(stat -c %a "$list" 2>/dev/null || stat -f %Lp "$list" 2>/dev/null || true)" # GNU 먼저(GNU 의 -f 는 뜻이 다름)
if [ -n "$perm" ] && [ $((8#$perm & 8#077)) -ne 0 ]; then
  echo "names: 경고 — 목록 파일 권한이 $perm 입니다. chmod 600 으로 줄이세요." >&2
fi

top="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "names: git 저장소 안에서 실행하세요." >&2
  exit 2
}
cd "$top" || exit 2

umask 077
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
pat="$tmp/patterns"
# 주석 · 빈 줄을 빼고 앞뒤 공백 · CR 을 지운다.
tr -d '\r' <"$list" | grep -v -E '^[[:space:]]*(#|$)' | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//' >"$pat" || true
if [ ! -s "$pat" ]; then
  echo "SKIP names — 목록 비어 있음"
  exit 0
fi

hits=0

if [ "$mode" = worktree ]; then
  out="$tmp/out"
  : >"$out"
  while IFS= read -r -d '' f; do
    [ -f "$f" ] || continue # 지웠지만 아직 커밋 안 한 파일
    shown="$f"
    if printf '%s\n' "$f" | grep -q -i -F -f "$pat"; then
      shown="(이름이 걸린 경로)"
      echo "  $shown" >>"$out"
    fi
    # 줄 번호만 남긴다(줄 내용은 cut 으로 버림). -I: 바이너리 파일은 건너뜀.
    grep -I -i -F -n -f "$pat" -- "$f" 2>/dev/null | cut -d: -f1 | sed "s|^|  $(printf '%s' "$shown" | sed 's/[&|\\]/\\&/g'):|" >>"$out"
  done < <(git ls-files -z --cached --others --exclude-standard)
  cat "$out"
  hits="$(wc -l <"$out" | tr -d ' ')"
else
  if [ "$mode" = staged ]; then
    diff_cmd=(git -c core.quotepath=false diff --cached --no-color --no-ext-diff -U0 --src-prefix=a/ --dst-prefix=b/)
  else
    diff_cmd=(git -c core.quotepath=false log -p --all --no-color --no-ext-diff -U0 --src-prefix=a/ --dst-prefix=b/
      --format='%x01commit %H%n%x01author %an <%ae> %cn <%ce>%n%B%n%x01end')
  fi
  # diff 를 줄 단위로 읽어 추가(+) · 삭제(-) 줄과 커밋 메시지 · 작성자를 검사한다. 출력은 위치만.
  hits="$("${diff_cmd[@]}" | awk -v patfile="$pat" -v mode="$mode" -v out="$tmp/out" -v M="$(printf '\001')" '
    BEGIN {
      n = 0
      while ((getline p < patfile) > 0) { if (p != "") pats[++n] = tolower(p) }
      close(patfile)
      hits = 0; sha = ""; state = "diff"
    }
    function hit(s,   lc, i) {
      lc = tolower(s)
      for (i = 1; i <= n; i++) if (index(lc, pats[i]) > 0) return 1
      return 0
    }
    function show(path) { return hit(path) ? "(이름이 걸린 경로)" : path }
    function report(where) { print "  " (sha == "" ? "" : sha ":") where > out; hits++ }
    function setpath(p) {
      if (p != "" && hit(p) && !((sha SUBSEP p) in pathseen)) { pathseen[sha SUBSEP p] = 1; report("(이름이 걸린 경로)") }
    }
    # 커밋 머리(표식 글자 \001 로 시작 — diff 내용 줄은 +/-/공백으로 시작하므로 겹치지 않음)
    index($0, M "commit ") == 1 { sha = substr($0, 9, 7); state = "meta"; oldrem = 0; newrem = 0; next }
    index($0, M "author ") == 1 { if (hit(substr($0, 9))) report("(작성자)"); state = "msg"; msgseen = 0; next }
    $0 == M "end" { state = "diff"; next }
    state == "msg" { if (!msgseen && hit($0)) { report("(커밋 메시지)"); msgseen = 1 }; next }
    # 헝크 안(남은 줄 수 > 0)의 +/- 줄은 내용, 밖의 ---/+++/@@ 는 머리줄
    (oldrem > 0 || newrem > 0) && /^\+/ { if (hit(substr($0, 2))) report(show(newp != "" ? newp : oldp) ":" newln); newln++; newrem--; next }
    (oldrem > 0 || newrem > 0) && /^-/ { if (mode == "history" && hit(substr($0, 2))) report(show(oldp != "" ? oldp : newp) ":" oldln); oldln++; oldrem--; next }
    /^diff --git / { oldp = ""; newp = ""; oldrem = 0; newrem = 0; next }
    /^--- / { oldp = ($0 == "--- /dev/null") ? "" : substr($0, 7); next }
    /^\+\+\+ / { newp = ($0 == "+++ /dev/null") ? "" : substr($0, 7); setpath(newp != "" ? newp : oldp); next }
    /^@@ / {
      no = split(substr($2, 2), o, ","); nw = split(substr($3, 2), w, ",")
      oldln = o[1] + 0; oldrem = (no > 1) ? o[2] + 0 : 1
      newln = w[1] + 0; newrem = (nw > 1) ? w[2] + 0 : 1
      next
    }
    END { print hits }
  ')"
  [ -f "$tmp/out" ] && cat "$tmp/out"
fi

echo "names: ${hits}건"
[ "$hits" -eq 0 ]
