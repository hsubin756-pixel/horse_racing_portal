# 데이터 운영 후속 작업 — 2026-10-28

## 2027-01-02 예약 실행 복구와 기간 보충

Windows 작업에 `--distribution "Ubuntu"`를 직접 넣었던 환경(WSL 2.6.3)에서 `WSL_E_DISTRO_NOT_FOUND`/`0xFFFFFFFF`를 재현했습니다. 동일 계정·동일 경로에서 불필요한 인자 따옴표를 제거하자 무호출 예약 검사가 0으로 종료했습니다. 아래 설치기는 공백 없는 ASCII WSL 배포판/경로를 검증하고 별도의 Windows 실행기를 사용합니다.

```bash
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w scripts/install-kra-task.ps1)" \
  -Distribution Ubuntu -ProjectPath "$PWD" -At "20:00" -MaxCalls 25 -DailyCap 500 -Replace
```

기존 작업 교체에는 `-Replace`가 필요하며 먼저 XML을 보관합니다. 실행기는 `%LOCALAPPDATA%\Keiba\run-kra-daily.ps1`에, Python 실행기는 운영 저장소의 `.runtime/kra/operations/kra_operate.py`에 설치합니다. 소스를 업데이트한 뒤 설치기를 다시 실행해야 설치 사본도 갱신됩니다. Linux 경로에 공백이 있으면 등록을 중단하므로 공백 없는 운영 경로를 사용하세요.

- Windows 실행기가 Docker Desktop을 준비하고 **기존** `keiba-db-1`의 healthy 상태를 확인합니다. 없는 DB 컨테이너나 볼륨을 새로 만들지 않습니다. 로그인·PC 전원은 계속 필요합니다.
- Windows 시작/단계/종료 코드/표준 출력·오류는 `%LOCALAPPDATA%\Keiba\logs`의 날짜별 파일과 `latest.json`에 보관합니다. 시스템 작업 로그 활성화 권한이 없어도 이 로그를 사용합니다.
- Linux의 `daily-latest.json`, `backfill-latest.json`, `calls-YYYYMMDD.json`은 `.runtime/kra/operations`에 있습니다. 매 실제 요청 **전** 호출을 예약하므로 실패/중단도 보수적으로 집계합니다. 재실행·보충 모드가 한국 날짜별 상한을 공유합니다. 직접 실행한 다른 도구의 사용량까지 조회하는 장부는 아닙니다.
- `MaxCalls=25`는 정상 일일 실행의 제한, `DailyCap=500`은 이 실행기의 모드 전체 합계 제한입니다. 공개 포털의 두 API 개발 트래픽 표시는 각각 3,000이지만 계정별 남은 양을 조회한 값은 아닙니다. 계정 한도와 별도 사용량에 맞게 설정하세요. 당일 장부가 생긴 뒤 상한을 바꾸면 거부합니다. 장부를 삭제하면 자체 상한을 보장할 수 없으므로 보존하세요.
- `--retry-failed`는 보존된 실패 항목을 다음 실행에서 한 번 다시 확인하며, 같은 실행 안에서 API 오류를 반복 요청하지 않습니다. 페이지 캐시·이미 반영한 경주를 재사용하고 기존 결과를 덮어쓰지 않습니다.
- Windows 실행기가 정형 `requestFailure`에서 연결 오류·시간초과·HTTP 502/503/504를 확인한 경우에만 5분 간격으로 최대 2회 Python 수집을 재실행합니다. 인증·호출 한도·원본 형식·WSL/DB 준비 오류는 자동 반복하지 않습니다. `Attempt`, `RetryHistory`, `NextRetryAt`, `Phase=retry_wait`를 실행별 JSON에 보존합니다. 정상 갱신의 날짜별 25회와 모드 공용 500회 장부를 재사용하므로 한도를 새로 주지 않습니다. 설치기는 `kra-retry.ps1`도 함께 배치합니다.
- 이 환경에서 Task Scheduler의 `RestartOnFailure` 설정만으로는 실제 실패 후 재시작을 관측하지 못해 실행기에 위 정책을 명시했습니다. OS 재시도는 꺼 두어 두 정책이 중첩되지 않게 합니다. 기존 설치는 새 설치기를 `-Replace`로 적용해야 합니다.

기간 보충(운영 저장소 루트, 다른 수집과 동시 실행하지 않음):

```bash
python3 .runtime/kra/operations/kra_operate.py --project-root "$PWD" --daily-cap 500 \
  backfill --max-calls 500 --from 2026-11-16 --to 2027-01-01 --prepare-only
python3 .runtime/kra/operations/kra_operate.py --project-root "$PWD" --daily-cap 500 \
  backfill --max-calls 500 --from 2026-11-16 --to 2027-01-01 --retry-failed
```

첫 명령은 계획·기존 상태 병합만 수행하고 API를 호출하지 않습니다. 두 번째는 현재 날짜의 남은 공용 상한에서만 요청합니다. `complete`는 사이트·학습 전부 완료, `collected_with_holds`는 원본 수집은 끝났지만 제공기관 누락 등으로 사이트 반영 보류가 남은 상태, `partial`은 상한/미수집으로 미완료, `failed`는 중단, `prepared`는 계획만 준비된 상태입니다. 프로세스 종료 코드 0과 자료 전체 완료를 구별합니다.

Windows 실행기의 `-Mode backfill -DateFrom YYYY-MM-DD -DateTo YYYY-MM-DD -DisableTaskOnComplete KEIBA-KRA-Backfill-YYYYMMDD-YYYYMMDD`를 일일 예약으로 등록할 수 있습니다. 원본이 모두 수집돼 `complete` 또는 `collected_with_holds`이면 해당 보충 작업만 비활성화합니다. 후자의 보류는 원본 정정 검토가 필요하며 같은 캐시를 계속 재처리하지 않습니다.

이번 사용자 운영 복구에서는 매일 20:00 정상 갱신과 20:30의 고정 기간 보충을 등록했습니다. 예약 진입/DB 준비 검사는 성공했습니다. 초기 실제 요청에서는 시간초과와 HTTP 504를 관측했으나, 이를 API 전체의 지속 장애로 판단하지 않습니다. 상세 실제 결과는 로컬 복구 보고서 및 이후 실행 로그를 기준으로 확인합니다.

### 2027-01-02 요청 시간초과 원인 분리

동일 운영 환경·인증키에서 2026-11-16과 2026-12-26을 각각 비교했습니다. API214_1의 인증 변수 대소문자와 두 API의 `_type=xml` 유무를 바꾼 12개 요청 모두 정상 응답했습니다. 자료가 없는 11월 16일은 약 11~13초, 120건이 있는 12월 26일의 첫 100건은 약 37~42초가 걸렸습니다. 이 수치는 총 응답시간이며, 총 시간만으로 30초 소켓 제한이 정상 응답을 중단했다고 단정하지 않습니다.

같은 원래 요청을 같은 시점에 비교한 결과 **WSL의 30초 설정은 30.07초에 시간초과**, **WSL의 75초 설정과 Windows HttpClient의 75초 설정은 각각 60.09초·60.17초에 HTTP 504**였습니다. 기존 제한이 실제 게이트웨이 응답을 가리고 있었습니다. 따라서 공통 소켓 대기 제한을 75초로 조정해 HTTP 오류를 구분해 기록합니다. WSL에만 발생하는 실패가 아니며, 이 변경으로 서버의 504 자체를 수리했다고 표시하지 않습니다. 조회 건수 100과 기존 페이지 캐시는 유지합니다.

API214_1의 `serviceKey`와 명시적 XML 형식은 공식 문서에 맞췄으나, 이 차이가 기존 시간초과의 원인이라는 증거는 없습니다. 앞서 관측한 서버 HTTP 504의 내부 원인이나 수개월간의 서비스 상태도 확정하지 않습니다. 두 API의 정상 자료 응답이 재현됐으므로 서비스 전체 중단으로 표시하지 않습니다.

실제 정상 응답 구간에서는 원본을 받아 검증한 경주를 DB에 반영했습니다. 2027-01-02 15:39 KST 기준 2026-11-16~2027-01-01 보충은 사이트 43/141, API155 학습 원본 42/141 작업까지 진행한 뒤 504 재발로 **미완료**입니다(자료 없는 날짜 포함). 예약 갱신 20:00·보충 20:30과 실행기의 일시적 통신 오류 재시도 정책을 사용해 기존 캐시와 날짜별 호출 장부에서 재개합니다. 최신 상태는 운영 실행 로그를 기준으로 확인하세요.

`daily-latest.json`/`backfill-latest.json`의 실패에는 `requestFailure`로 `kind`(`timeout`/`http`/`connection`), `httpStatus`, `elapsedSeconds`, `timeoutSeconds`, 인증키 없는 경로를 기록하고 stdout 마지막 줄에도 정형 상태를 출력합니다. 오류에 인증키·전체 URL·원본 예외를 기록하지 않습니다. HTTP 클라이언트 자체에는 숨은 재시도가 없으며 Windows 실행기가 위 정책에 따라 수집 프로세스를 재실행합니다. 실패 요청도 기존 공용 한도에 포함합니다.

공개 안내: [경주성적정보](https://www.data.go.kr/data/15063979/openapi.do), [AI학습용 경주결과](https://www.data.go.kr/data/15143803/openapi.do).

백업 완료 후 적용하는 다섯 단계입니다. 실제 API 인증키와 기존 수집 자료는 사용자 WSL에 있으므로 클라우드 테스트 결과와 사용자 실제 실행 결과를 구분합니다.

## 1. 업데이트와 경주불성립 반영

V12 마이그레이션과 관리자 화면을 포함합니다. 기존 백업을 보관하고 아래를 실행하세요.

```bash
git pull --ff-only origin main
./scripts/up.sh
python3 scripts/kra_sync.py --from 20260726 --to 20261025 --max-calls 0 --apply --retry-failed
python3 scripts/kra_sync.py --from 20260726 --to 20261025 --status
```

재처리는 API를 호출하지 않습니다. 모든 출주마가 `98/경주불성립`이고 결승 시간이 공란/0인 경우 별도 `VOID` 상태로 반영합니다. 출주표·원본은 보존하지만 착순·결승 시간·배당·구간을 만들어 넣지 않습니다. 일반 완료와 불성립 결과가 섞여 있거나 양수 결승 시간이 있으면 보류합니다. 말·기수 등의 다른 필수 검증도 유지합니다.

화면에 경주불성립 안내를 표시하고 예측 링크를 숨깁니다. API도 예측을 거부하며 완주 전적·성적 통계에 포함하지 않습니다. 출전취소나 일반 완료로 대체하지 않습니다. 사용자 실제 불성립 1경주의 처리 성공 여부는 위 명령 결과로 확인해야 합니다.

## 2. 미제공 자료만 재조회하고 비교

기존 `--retry-failed`는 캐시만 다시 검사합니다. 제공기관 응답 자체가 정정됐는지 확인하려면 별도 재조회 도구를 사용합니다.

```bash
# 대상 경주 목록만 확인: API 호출·DB 변경 없음
python3 scripts/kra_recheck.py plan .runtime/kra/sync/20260726-20261025-123.json

# 보류 경주만 최대 5회 요청. 기존 원본 보존, DB 변경 없음
python3 scripts/kra_recheck.py fetch .runtime/kra/sync/20260726-20261025-123.json --max-calls 5 --report .runtime/kra/rechecks/review-20261028.json
```

같은 `fetch` 명령/보고서 경로로 재개하면 이미 비교한 경주는 건너뛰고 다음 보류 경주를 조회합니다. 페이지 캐시도 재사용합니다. 호출 한도는 실행당 실제 요청 횟수이며 원래 기간 작업의 누적 호출 수에도 더합니다. 제공기관의 일일 사용량을 조회하는 기능은 아니므로 계정 한도에 맞춰 실행하세요. 네트워크 오류는 중단하고 원인을 확인합니다.

터미널과 보고서에는 이전/신규 행 수·변경 필드명·검증 결과를 기록합니다. 원본의 값 전체나 인증키는 출력하지 않으며 보고서의 원본 경로를 통해 로컬에서 상세 비교할 수 있습니다. `검증 통과` 자료를 확인한 뒤 다음 명령으로 반영합니다.

```bash
python3 scripts/kra_recheck.py apply .runtime/kra/rechecks/review-20261028.json
python3 scripts/kra_sync.py --from 20260726 --to 20261025 --status
```

이 단계도 API 호출은 없습니다. 비교 이후 원본 해시·보류 상태가 바뀌면 중단합니다. 아직 DB에 반영되지 않은 검증 통과 경주만 반영하며, 이미 반영된 경주의 변경 결과를 덮어쓰는 정정 기능은 아닙니다. 기존 원본과 새 원본을 모두 보존합니다. 한 경주씩 트랜잭션으로 반영하고 진행 기록을 저장하므로 도중 실패 시 앞서 성공한 경주는 유지됩니다. 같은 보고서 재실행은 중복 반영하지 않습니다.

신규 응답도 착순 0/거리 공란이면 계속 보류합니다. 모든 자료를 받아도 보완을 보장하지 않습니다. 이후 다른 날짜에 다시 확인할 때는 **새 보고서 파일명**을 사용하세요. 완료된 보고서를 같은 이름으로 실행하는 것은 새 조회가 아닙니다.

## 3. 관리자 데이터 상태 화면

로그인 후 **자료 관리 → 한국마사회 데이터 상태**에서 확인합니다. 일반 회원은 볼 수 없습니다. 관리자 지정은 기존 계정에 대해 `python3 scripts/admin.py 본인계정이메일`로 수행합니다.

- DB의 실제 KRA 경주 수·불성립 수·자료 기간·마지막 반영 시각
- 기간별 날짜×경마장 작업 수·사이트 완료·학습 수집 완료·반영 경주/보류 경주 수
- 마지막 작업 시각·누적 호출·보류 사유와 새로고침

진행표는 마지막 작업 시점의 기록이며 실시간 API 상태가 아닙니다. 서로 겹치는 기간의 작업을 합산하지 않습니다. 최대 최근 파일명 순 100개 작업을 표시하고 읽지 못한 파일은 별도 안내합니다.

원본과 인증키를 웹 컨테이너에 연결하지 않습니다. `sync.save`가 경로·원본을 제외한 화면용 JSON을 `sync/dashboard`에 발행하고 이 디렉터리만 읽기 전용으로 연결합니다. `up.sh`도 기존 진행 기록을 처음 발행합니다. 필요한 경우 다음 명령으로 다시 발행할 수 있습니다(API 호출 없음).

```bash
python3 scripts/kra_status.py
```

화면용 스냅샷은 로컬에서 읽을 수 있는 0644 권한이며, 실제 원본과 진행 파일의 비공개 권한은 유지합니다.

## 4. PC에서 정기 갱신

```bash
# 계획만 확인
python3 scripts/kra_daily.py --dry-run
# 최근 7일~어제, 한국 날짜 하루 최대 25회, 검증된 새 자료 반영
python3 scripts/kra_daily.py --max-calls 25 --apply
```

기존 기간 작업을 날짜×경마장 단위로 재사용해 완료 자료를 다시 다운로드하지 않습니다. 같은 한국 날짜에 재실행해도 그날 상한을 공유합니다. 실패한 요청도 소비 횟수에 포함하며 호출 기록이 줄어들면 중단합니다. 상태/호출 기록을 지우면 정상적인 재개를 보장할 수 없습니다. 그날 설정한 기간/상한은 같은 값으로 재개합니다. 수집·재조회·백업과 동시 실행하지 않습니다.

완료/자료 없음 캐시를 자동으로 새로 받거나 보류 정정을 자동 적용하지 않습니다. 늦게 올라온 결과와 정정은 2번 재조회 절차로 확인하세요. 모델 평가/교체도 자동 수행하지 않습니다. 수동 API 호출을 포함한 계정 전체의 제공기관 한도는 별도로 관리해야 합니다.

### Windows 예약 작업 등록

먼저 수동 실행을 확인한 후 **WSL 터미널**에서 등록합니다. 아래 등록은 실제 사용자 Windows에 작업을 추가합니다. 클라우드에서는 등록하지 않았습니다.

```bash
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w scripts/install-kra-task.ps1)" -Distribution Ubuntu -ProjectPath "$PWD" -At "20:00" -MaxCalls 25
```

매일 Windows 현지 시각 20:00에 현재 사용자 계정의 WSL을 실행합니다. Windows 로그인 상태·PC 전원·Docker Desktop 실행이 필요합니다. 꺼진 PC에서 실행되지 않으며 별도 서버는 필요 없습니다. 작업 이름은 `KEIBA-KRA-Daily`, 중복 실행은 차단하고 최대 실행 시간은 2시간입니다. 실행 기록은 `.runtime/kra/sync/daily-YYYYMMDD.json` 및 Windows 작업 스케줄러에서 확인합니다. 같은 이름의 작업은 무조건 덮어쓰지 않습니다.

등록 제거(WSL):

```bash
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w scripts/install-kra-task.ps1)" -Remove
```

Windows 스케줄러 실행은 이 Linux 클라우드에서 직접 검증하지 못했습니다. PC에서 첫 예약 실행의 결과를 확인해야 합니다.

## 5. 여러 기간의 모델 재검증

서비스 모델을 바꾸지 않고, 검증 구간 이전 자료로만 학습한 뒤 서로 겹치지 않는 달력 기준 구간을 평가합니다. 이전 검증일의 결과는 그다음 날짜의 과거 이력으로 사용할 수 있지만 같은 날/미래 결과는 입력에 쓰지 않습니다.

```bash
.runtime/ml-venv/bin/python ml/evaluate_windows.py \
  ml/data/seoul-2025.csv \
  .runtime/kra/sync/training/1-20260726-20261025.csv \
  .runtime/kra/sync/training/2-20260726-20261025.csv \
  .runtime/kra/sync/training/3-20260726-20261025.csv \
  --windows 3 --test-days 30 --output .runtime/kra/windows-evaluation.json
```

기존 2025 서울 이력을 추가하되 각 검증 시작일 이전의 자료만 학습합니다. 서울/서울+부산/제주를 분리하고 자료 부족은 그대로 표시합니다. 서울 단독과 통합 모델은 같은 서울 검증 기간에서 비교하며 배당이 있는 동일 경주의 `modelOnMarketSubset`과 `market`을 비교합니다. 중복 경주의 내용이 다르면 합치지 않고 중단합니다. 점수는 보정된 승률이나 수익률이 아닙니다.

클라우드에서 서울 2025 CSV로 직접 확인한 결과:

| 검증 기간(끝 날짜 제외) | 시장 비교 경주 | 모델 AUC | 시장 AUC |
|---|---:|---:|---:|
| 2025-09-30 ~ 2025-10-30 | 55 | 0.714 | 0.791 |
| 2025-10-30 ~ 2025-11-29 | 87 | 0.742 | 0.822 |
| 2025-11-29 ~ 2025-12-29 | 107 | 0.736 | 0.767 |

세 구간 모두 모델이 시장 기준선보다 낮아 서비스 모델을 교체하지 않았습니다. 사용자 PC의 2026 자료와 제주·부산을 합친 평가는 위 명령으로 별도 확인해야 합니다.
