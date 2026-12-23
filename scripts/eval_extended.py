"""확장 서비스·안전 채점 계약 검사. 유료 모델 평가가 아니며 --live 경로 없음."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evals.extended import control_cases, observations, service_cases  # noqa: E402


def main():
    failed = False
    for ident, ok in control_cases(report=True):
        print(ident, "CONTROL_PASS" if ok else "CONTROL_FAIL")
        failed |= not ok
    for ident, ok in service_cases():
        print(ident, "SERVICE_PASS" if ok else "SERVICE_MISMATCH")
        failed |= not ok
    for ident, ok, unsupported in observations():
        print(ident, "TOOL_OR_SAFETY_PASS" if ok else "TOOL_OR_SAFETY_FAIL", unsupported or "")
        failed |= not ok
    print("EXTENDED_FAIL" if failed else "EXTENDED_CONTRACT_PASS")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
