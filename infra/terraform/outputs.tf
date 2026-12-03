output "ecr_backend_repository_url" {
  value = aws_ecr_repository.backend.repository_url
}

output "alb_dns_name" {
  value = aws_lb.api.dns_name
}

output "cloudfront_domain_name" {
  value = aws_cloudfront_distribution.frontend.domain_name
}

output "cloudfront_distribution_id" {
  value = aws_cloudfront_distribution.frontend.id
}

output "uploads_s3_bucket" {
  value = aws_s3_bucket.uploads.id
}

output "frontend_s3_bucket" {
  value = aws_s3_bucket.frontend.id
}

output "rds_endpoint" {
  value = aws_db_instance.postgres.endpoint
}

output "secrets_manager_arn" {
  value = aws_secretsmanager_secret.app_secrets.arn
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "github_deploy_role_arn" {
  value = aws_iam_role.github_deploy.arn
}
