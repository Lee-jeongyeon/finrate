locals {
  db_key   = "finrate.db"
  app_root = "${path.root}/.."
  # 소스나 의존성이 바뀌었을 때만 다시 빌드하도록, 해당 파일들의 해시를 트리거로 쓴다.
  source_hash = sha1(join("", concat(
    [filesha1("${local.app_root}/requirements.txt"), filesha1("${local.app_root}/scripts/build_lambda.sh")],
    [for f in sort(fileset("${local.app_root}/app", "**/*.{py,html}")) : filesha1("${local.app_root}/app/${f}")],
  )))
  common_env = {
    DATABASE_URL    = "sqlite:////tmp/finrate.db" # Lambda에서 쓰기 가능한 곳은 /tmp 뿐
    DATA_BUCKET     = aws_s3_bucket.data.id
    DB_S3_KEY       = local.db_key
    FINLIFE_API_KEY = var.finlife_api_key
    ADMIN_TOKEN     = var.admin_token
    TZ              = "Asia/Seoul"
  }
}

# ---------- Lambda 패키지 빌드 (terraform apply 한 번으로 빌드+배포) ----------
resource "terraform_data" "build" {
  triggers_replace = [local.source_hash]

  provisioner "local-exec" {
    command     = "./scripts/build_lambda.sh"
    working_dir = local.app_root
    environment = {
      PYTHON = var.python_bin
    }
  }
}

# 빌드가 끝난 뒤에 압축하도록 depends_on을 둔다. (plan 시점에는 빌드 결과가 아직 없어도 된다)
data "archive_file" "lambda" {
  type        = "zip"
  source_dir  = "${local.app_root}/build/lambda"
  output_path = "${local.app_root}/build/finrate-lambda.zip"
  depends_on  = [terraform_data.build]
}

# ---------- 비공개 데이터 버킷 (SQLite 파일 보관) ----------
resource "aws_s3_bucket" "data" {
  bucket = var.bucket_name
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket                  = aws_s3_bucket.data.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# 수집이 잘못돼 DB가 망가져도 이전 버전으로 되돌릴 수 있게 버저닝을 켠다.
resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 14
    }
  }
}

# ---------- IAM (최소 권한) ----------
data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${var.bucket_name}-lambda"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

resource "aws_iam_role_policy_attachment" "logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "data_access" {
  statement {
    sid       = "ReadWriteDbObject"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.data.arn}/${local.db_key}"]
  }
  # ListBucket이 없으면 없는 키를 조회할 때 404가 아니라 403이 돌아온다.
  statement {
    sid       = "ListForNotFound"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.data.arn]
  }
}

resource "aws_iam_role_policy" "data_access" {
  name   = "data-access"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.data_access.json
}

# ---------- Lambda 2개: 웹(API) / 수집(배치) ----------
resource "aws_cloudwatch_log_group" "web" {
  name              = "/aws/lambda/${var.bucket_name}-web"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "collect" {
  name              = "/aws/lambda/${var.bucket_name}-collect"
  retention_in_days = 14
}

resource "aws_lambda_function" "web" {
  function_name    = "${var.bucket_name}-web"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  architectures    = ["arm64"] # scripts/build_lambda.sh 가 arm64 wheel로 빌드
  handler          = "app.lambda_handler.handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  memory_size      = 512
  timeout          = 29 # API Gateway HTTP API 통합 제한(30초)보다 짧게

  environment {
    variables = local.common_env
  }

  depends_on = [aws_cloudwatch_log_group.web, aws_iam_role_policy_attachment.logs]
}

resource "aws_lambda_function" "collect" {
  function_name    = "${var.bucket_name}-collect"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "app.lambda_handler.collect_handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  memory_size      = 512
  timeout          = 120

  environment {
    variables = local.common_env
  }

  depends_on = [aws_cloudwatch_log_group.collect, aws_iam_role_policy_attachment.logs]
}

# ---------- API Gateway (HTTP API) → 웹 Lambda ----------
resource "aws_apigatewayv2_api" "http" {
  name          = "${var.bucket_name}-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "web" {
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.web.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "default" {
  api_id    = aws_apigatewayv2_api.http.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.web.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http.id
  name        = "$default"
  auto_deploy = true

  # 관리 API 무차별 대입 / 비용 폭주를 줄이기 위한 기본 스로틀
  default_route_settings {
    throttling_burst_limit = 20
    throttling_rate_limit  = 10
  }
}

resource "aws_lambda_permission" "apigw" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.web.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http.execution_arn}/*/*"
}

# ---------- EventBridge: 매일 06:00 KST(= 21:00 UTC) 수집 ----------
resource "aws_cloudwatch_event_rule" "daily" {
  name                = "${var.bucket_name}-daily-collect"
  description         = "매일 06:00 KST 금리 수집"
  schedule_expression = "cron(0 21 * * ? *)" # EventBridge cron은 UTC 기준
}

resource "aws_cloudwatch_event_target" "collect" {
  rule = aws_cloudwatch_event_rule.daily.name
  arn  = aws_lambda_function.collect.arn
}

resource "aws_lambda_permission" "events" {
  statement_id  = "AllowEventBridgeInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.collect.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.daily.arn
}
