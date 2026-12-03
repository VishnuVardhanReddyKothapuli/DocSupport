variable "aws_region" {
  description = "AWS region for all resources"
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Project prefix for resource naming"
  type        = string
  default     = "docsupport"
}

variable "environment" {
  description = "Deployment environment (staging or production)"
  type        = string
  default     = "production"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "db_instance_class" {
  description = "RDS PostgreSQL instance class"
  type        = string
  default     = "db.t4g.micro"
}

variable "db_name" {
  description = "Initial PostgreSQL database name"
  type        = string
  default     = "docsupport"
}

variable "db_username" {
  description = "Master PostgreSQL username"
  type        = string
  default     = "docsupport_admin"
}

variable "redis_node_type" {
  description = "ElastiCache Redis node type"
  type        = string
  default     = "cache.t4g.micro"
}

variable "api_cpu" {
  description = "Fargate CPU units for API task (1024 = 1 vCPU)"
  type        = number
  default     = 1024
}

variable "api_memory" {
  description = "Fargate memory (MiB) for API task (min 2048 for BGE-base embeddings)"
  type        = number
  default     = 2048
}

variable "worker_cpu" {
  description = "Fargate CPU units for Celery worker task"
  type        = number
  default     = 1024
}

variable "worker_memory" {
  description = "Fargate memory (MiB) for Celery worker task"
  type        = number
  default     = 2048
}

variable "acm_certificate_arn" {
  description = "Optional ACM certificate ARN in aws_region for ALB HTTPS listener"
  type        = string
  default     = ""
}

variable "cors_origins" {
  description = "Comma-separated allowed CORS origins (e.g. https://app.example.com)"
  type        = string
  default     = "https://example.cloudfront.net"
}

variable "github_repo" {
  description = "GitHub repository in owner/repo format for OIDC deploy role"
  type        = string
  default     = "YOUR_GITHUB_ORG/DocSupport"
}
