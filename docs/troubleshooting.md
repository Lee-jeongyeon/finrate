# Troubleshooting

| 문제 | 원인 | 해결 | 배운 점 |
|---|---|---|---|
| 예금 월복리 테스트 실패 (기대 355,773 vs 실제 355,669) | 기대값을 계산기 없이 직접 적어 넣음 | `fractions.Fraction` 정확 연산으로 독립 검증 → 코드가 맞고 기대값이 틀렸음을 확인 후 테스트 수정 | 테스트 기대값은 구현과 다른 방식으로 따로 계산해야 신뢰할 수 있다 |
| 금감원 API가 `err_cd 010 미등록 인증키` 반환 | 확정하지 못함. 같은 키로 재시도하자 정상 응답(키 활성화 지연 가능성) | 인증키 오류(`err_cd != 000`)는 재시도하지 않고 즉시 로그 후 포기하도록 클라이언트 설계. 키 자체는 `.env`로만 관리 | 외부 API는 "일시 오류(재시도)"와 "영구 오류(재시도 무의미)"를 구분해야 한다 |
| S3 정적 웹사이트로는 서버 로직(`/health`, `/admin/collect`, 입력 검증)을 실행할 수 없음 | S3 웹 호스팅은 정적 파일만 제공 | S3는 비공개 데이터 버킷(DB 파일 보관)으로 바꾸고, FastAPI를 Mangum으로 Lambda + API Gateway에 올림 | 요구사항(동적 기능)을 먼저 확인하고 인프라를 고른다. 이미 만든 Terraform도 apply 전이라 비용 없이 교체 가능했다 |
| Lambda는 실행 환경이 사라지면 SQLite 파일도 사라짐 | Lambda 파일시스템(/tmp)은 임시 저장소 | DB 원본은 S3에 두고 `/tmp`와 동기화(수집: 최신본 받기→수집→업로드, 웹: ttl 60초마다 ETag 비교) | 상태를 가진 데이터는 실행 환경 밖에 둔다. 동기화 실패 시 읽기는 기존 파일로 계속하고, 쓰기는 중단(최신 데이터를 덮어쓰지 않으려고) |
| S3 `head_object`가 없는 키에 403을 반환할 수 있음 | 버킷에 `s3:ListBucket` 권한이 없으면 404 대신 403 | IAM 정책에 해당 버킷 `ListBucket` 추가 | "없음"과 "권한 없음"을 구분할 수 있게 최소 권한을 설계한다 |
| 배포 환경에 Docker가 없어 컨테이너 이미지를 빌드·검증할 수 없음 | 샌드박스 제약 | Lambda를 zip 배포로 전환하고 빌드도 Terraform(`terraform_data` + `archive_file`)에 넣어 `apply` 한 번으로 끝나게 함. Dockerfile은 제거. `pip --platform manylinux2014_aarch64 --python-version 3.12`로 Lambda용 wheel을 받고, `uv`의 Python 3.12로 패키지를 직접 호출해 검증 | 로컬 환경과 배포 환경이 달라도 대상 플랫폼 wheel을 받아 시험할 수 있다 |
| `terraform apply`가 S3·API Gateway·EventBridge·로그 그룹 생성에서 `explicit deny`로 실패 | 계정 정책(`DenyAllOutsideAllowedRegions`)이 `us-east-1` 외 리전을 거부하는데, 내가 리전을 서울(`ap-northeast-2`)로 지정함. `.env`의 `AWS_DEFAULT_REGION=us-east-1` 단서를 놓침 | `iam get-policy`로 정책을 읽기 전용으로 확인해 원인을 파악하고, 우회하지 않고 허용된 리전 `us-east-1`로 재배포 | 오류 메시지의 "explicit deny"는 권한 부족이 아니라 정책 조건일 수 있다. 정책을 읽고 허용 범위 안에서 해결한다. 배포 전에 자격증명 환경(리전)을 먼저 확인한다 |
