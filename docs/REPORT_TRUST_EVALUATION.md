# B2C 신고 적절성 평가 / B2G 관리자 판단 보조 시스템

## 1. 현행 시스템 분석 (2026-12-01 main 기반)

| 위치 | 현재 역할 | 유지 정책 |
|---|---|---|
| `app/frontend/src/components/ReportForm.tsx` | 지도 좌표·유형·목격시각·설명 제출 | 기존 필수 입력 유지, 증거는 선택 |
| `app/backend/report_schemas.py` | 신고 스키마 검증 및 API 응답 | 신규 선택 필드만 추가 |
| `app/backend/report_repository.py` | `reports`에 pending 저장, verified만 좌표 3자리/설명 삭제해 공개 | 공개 정책 유지 |
| `app/backend/main.py` | POST /api/reports, GET /api/admin/reports, PATCH /api/admin/reports/{id} | 인증·수동 결정 유지 |
| `app/frontend/src/components/AdminDashboard.tsx` | Basic Auth 관리자 로그인·제보 승인·반려 | 권고는 참고 표시만 |
| `app/backend/sql/001_initial_schema.sql` | PostGIS reports 및 routing-risk 관련 테이블 | 위험도 모델 스키마 불변 |

**확인된 제약:** 현재 제보에는 검증된 신고자 ID, 실제 GPS 정확도, 당시 신고자 위치가 없습니다.
기존 레코드는 실측한 것처럼 채우지 않으며, 단독·신규·오래된 제보도 허위라고 단정하지 않습니다.
브라우저 가명 식별자는 사용자가 옵션으로 동의해야 생성/전송되며 서로 다른 토큰은 **검증된 독립 인물**이 아닙니다.

## 2. 개발 계획 및 실제 수정 파일

1. `sql/003_report_trust.sql`, `init_db.py`: 신고 증거, 평가 스냅샷, 관리자 검토 레이블 스키마와 인덱스 추가
2. `report_trust_config.py`, `report_trust.py`, `report_st_dbscan.py`, `report_behavior.py`: 5요소 가중 스코어와 ST-DBSCAN/Isolation Forest 분리 구현
3. `report_trust_repository.py`, `report_repository.py`, `main.py`, `report_schemas.py`: 기존 익명 신고 흐름에 선택 증거 수집·평가 및 검토 레이블 보존 연결
4. `frontend/src/components/ReportForm.tsx`, `frontend/src/types/report.ts`: 선택 동의한 GPS, 브라우저 가명 정보만 제출
5. `frontend/src/components/AdminDashboard.tsx`: 종합점수·세부점수·판단 근거·권고등급 표시
6. `test_report_trust.py`, `simulate_report_trust.py`, `.github/workflows/integration-checks.yml`: 시뮬레이션 및 회귀 검증

## 3. DB 변경

기존 `public.reports`에 위험도를 저장하지 않고 완전히 별도 테이블을 둡니다.

| 테이블 | 내용 |
|---|---|
| `report_evidence` | `report_id` PK/FK, GPS 오차(m), 신고자의 선택 제공 위치 (PostGIS), 가명 토큰의 SHA-256 해시 |
| `report_assessments` | 점수/권고/5요소 및 근거 JSONB/모델 버전/계산 시각/`production` 출처 |
| `report_review_labels` | 관리자 승인/반려, 검토자, 메모, 당시 평가 스냅샷, 시각, `human_review` 출처 |

`reports.location::geography`에 GIST 인덱스를 두어 `ST_DWithin(...,30)`의 미터 기준 공간검색을 최적화합니다.

**배포 전 필수 마이그레이션:**

```powershell
python app/backend/init_db.py
```

실제 운영 DB에 적용하기 전에 백업과 트랜잭션/권한 검토가 필요합니다.
이 브랜치를 생성하는 것만으로 운영 데이터베이스가 변경되지는 않습니다.
마이그레이션 전 신규 백엔드 배포 시 증거 저장·관리자 평가 조회가 실패할 수 있으므로 **DB 적용 후 API 배포** 순서로 진행하세요.

## 4. 평가 정책

각 항목 0~100점. 총점은 아래의 가중합을 소수 둘째 자리까지 계산합니다.

| 항목 | 가중치 | 계산·한계 |
|---|---:|---|
| 위치 정보 신뢰성 | 25% | 좌표 유효성·사용자가 동의한 GPS 정확도·신고 지점 거리; 미제공 시 중립적 제한 점수 |
| 시공간 교차 검증 | 30% | PostGIS 30m + ±10분 후보 추출, 두 조건을 동시에 만족하는 ST-DBSCAN. 실제 독립 인물 검증이 아니라 **가명 브라우저 간 일치 신호** |
| 사용자 신고 이력 | 15% | 관리자 승인/반려 누적 결과와 Beta(2,2) 사전분포. 반려는 거짓말의 확정 판결이 아님 |
| 이상치 탐지 정상도 | 20% | 가명 토큰 기반 24시간 신고량, 10분/30m 반복, 이전 신고로부터 추정 이동 속도; 30건 이상의 **실제 사용 동의 데이터**가 있는 경우 Isolation Forest; 그렇지 않으면 중립 50점 |
| 신고 시간 적절성 | 10% | 목격-등록 간격; 과거 신고가 오래되었다는 이유만으로 허위라고 판단하지 않음 |

분류: **80 이상** 승인 권장, **50 이상 80 미만** 추가 검토, **50 미만** 집중 검토.
권고는 관리자 **수동 승인·반려를 대체하지 않습니다**. 또한 점수는 신고가 사실일 확률이나 신고자의 도덕성 지수가 아닙니다.

데이터 없는 항목은 임의로 채우지 않고 각 사유와 중립 처리를 표시합니다.
잘못된 위치 좌표는 관리자 확인을 위한 경고 대상으로만 처리합니다.

### 설정

아래 환경변수를 변경하여 버전별로 재평가할 수 있습니다.

```dotenv
REPORT_TRUST_WEIGHTS={"location":0.25,"spatiotemporal":0.30,"history":0.15,"anomaly":0.20,"timeliness":0.10}
REPORT_TRUST_APPROVE_THRESHOLD=80
REPORT_TRUST_REVIEW_THRESHOLD=50
REPORT_TRUST_RADIUS_M=30
REPORT_TRUST_WINDOW_SECONDS=600
REPORT_TRUST_MIN_ST_POINTS=2
REPORT_TRUST_MIN_ANOMALY_SAMPLES=30
REPORT_TRUST_VERSION=trust-v1
```

5개 가중치 합계는 1이어야 하며 부적절한 설정은 서버 시작 시 예외를 발생시킵니다.
**변경 뒤 발생하는 재평가는 새 설정을 사용합니다**. 운영 시 평가 스냅샷과 평가 버전을 함께 확인해야 합니다.

## 5. 시뮬레이션과 실제 검증 분리

- **시뮬레이션:** `python app/backend/simulate_report_trust.py`는 메모리의 가상 좌표·시간·가명만 생성하고 `source=simulation_only`를 출력합니다. PostGIS에 접속하거나 운영 제보를 추가하지 않습니다. `python -m unittest discover -s app/backend -p "test_report_trust.py" -v`로 단독/오래된 신고 중립성, 30m/10분 양쪽 조건, 베이지안, 정책 경계값을 확인합니다.
- **실제 검증:** 운영용 PostGIS에서 003 마이그레이션 후 명시적 GPS 동의 신고와 가명 신고 이력이 충분히 누적된 상태로 관리자 API, 정확한 권고 표시, 실제 제보 승인·반려/레이블 연결, 이상치 모델 피팅, 초당 조회 부하를 별도 통합 테스트해야 합니다. **현재 별도의 실측 현장 검증 결과를 주장하지 않습니다.**
- `report_assessments.provenance`의 `production`은 **서비스 데이터 출처**이지 참값/현장 검증 완료의 증명이 아닙니다.
- `report_review_labels`는 **관리자 의사결정 레이블**로만 활용하고, 별도의 현장 확인·객관적 증명 없이는 진짜/가짜 정답으로 간주하면 안 됩니다.

## 6. 독립성·개인정보·운영 주의사항

- 신고자의 검증된 계정이 없으므로 자작 브라우저 토큰을 여러 개 생성하면 독립 신고처럼 보일 가능성이 남아 있습니다. **실제 독립 사용자 교차검증이 필요하면 인증·장치 남용 방지·동의정책을 추가 설계**해야 합니다.
- GPS·가명 기록은 관리 목적에 맞게 최소 보관, 접근제어/보존기간/삭제 정책이 필요합니다.
- `report_evidence` 및 관리자 평가 데이터는 B2G 관리자 API에서만 사용하며 공개 신고 API에는 노출하지 않습니다.
- 데이터 출처를 혼합하거나 시뮬레이션을 실측으로 소개하지 않습니다.
- 기존 위험지도 모델, 보행 링크 비용, 공개 신고 마스킹은 변경하지 않습니다.
