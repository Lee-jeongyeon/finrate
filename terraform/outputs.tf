output "api_url" {
  description = "서비스 주소 (HTTPS)"
  value       = aws_apigatewayv2_api.http.api_endpoint
}

output "health_url" {
  value = "${aws_apigatewayv2_api.http.api_endpoint}/health"
}

output "data_bucket" {
  value = aws_s3_bucket.data.id
}

output "collect_function" {
  description = "수동 수집 테스트용: aws lambda invoke --function-name <값> out.json"
  value       = aws_lambda_function.collect.function_name
}
