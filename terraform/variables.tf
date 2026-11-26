variable "aws_region" {
  description = "리소스를 만들 리전"
  type        = string
  default     = "us-east-1"
}

variable "bucket_name" {
  description = "SQLite DB 파일을 보관할 비공개 S3 버킷 이름 (전 세계에서 유일해야 함)"
  type        = string
}

variable "finlife_api_key" {
  description = "금감원 인증키. TF_VAR_finlife_api_key 환경변수로 전달 (파일에 쓰지 않는다)"
  type        = string
  sensitive   = true
}

variable "admin_token" {
  description = "POST /admin/collect 보호용 토큰. TF_VAR_admin_token 환경변수로 전달"
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.admin_token) >= 16
    error_message = "admin_token은 16자 이상이어야 합니다."
  }
}

variable "python_bin" {
  description = "Lambda 패키지 빌드(scripts/build_lambda.sh)에 쓸 파이썬. pip가 있어야 한다"
  type        = string
  default     = ".venv/bin/python"
}
